#!/usr/bin/env python3
"""
Crossandra V3.0 — 1ヶ月点検用 バックテスト再生照合 & デモ監査スクリプト
(Replay Parity, Realized Slippage & Expectation Cone Audit)

目的 (デモ運用ガバナンス原則):
  デモ成績は「勝てる証拠」ではなく、「実装が正しく動いているか」を検査するデータとして扱う。
  1. PITスナップショット (data/pit_snapshots.jsonl) からコード版数・データ鮮度・欠損を監査
  2. PITの目標配分 × 翌日価格変化で純粋リプレイ損益を再現し、ライブ記録 (paper_equity.csv) との乖離(bps)を検査
  3. paper_trades.csv の「狙った価格(target_price) vs 約定価格(exec_price)」から実測スリッページを集計
  4. 保守的期待レンジ (mean_scale=0.5 ブロック/ファットテール・コーン) の下端5%割れ/上端95%超えを点検

外部ライブラリ不要 (Python 標準ライブラリのみ) でローカルでも GitHub Actions でも即実行可能。
Usage:
  python research/replay_parity_audit.py
  python research/replay_parity_audit.py --days 30
"""

from __future__ import annotations

import argparse
import csv
import json
import math
import random
from collections import defaultdict
from pathlib import Path
from typing import Dict, List, Tuple

ROOT_DIR = Path(__file__).resolve().parent.parent
DATA_DIR = ROOT_DIR / "data"
PIT_JSONL = DATA_DIR / "pit_snapshots.jsonl"
EQUITY_CSV = DATA_DIR / "paper_equity.csv"
TRADES_CSV = DATA_DIR / "paper_trades.csv"
HEALTH_JSONL = DATA_DIR / "health_log.jsonl"

NEW_V3_KEYS = [
    "stockml_v3_all",
    "stockml_v3_us_r04_cta",
    "stockml_v3_commod6",
    "stockml_v3_us_r04",
    "stockml_v3_jp5",
    "stockml_v3_cta",
    "stockml_v3_hrp14",
]

V3_PRIORS: Dict[str, Tuple[float, float]] = {
    "stockml_v3_all":        (0.226, 0.117),
    "stockml_v3_jp5":        (0.269, 0.174),
    "stockml_v3_us_r04_cta": (0.251, 0.175),
    "stockml_v3_commod6":    (0.253, 0.179),
    "stockml_v3_us_r04":     (0.216, 0.167),
    "stockml_v3_cta":        (0.122, 0.126),
    "stockml_v3_hrp14":      (0.128, 0.105),
}


def _load_jsonl(path: Path) -> List[Dict]:
    if not path.exists():
        return []
    out = []
    for ln in path.read_text(encoding="utf-8").splitlines():
        ln = ln.strip()
        if not ln:
            continue
        try:
            out.append(json.loads(ln))
        except Exception:
            pass
    return out


def _load_csv(path: Path) -> List[Dict]:
    if not path.exists():
        return []
    with path.open("r", encoding="utf-8-sig", newline="") as f:
        return list(csv.DictReader(f))


def _t6_sample(rng: random.Random) -> float:
    """df=6 の標準化t乱数 (標準偏差1.0に正規化: Box-Muller + chi-sq(6) 経由)"""
    z = rng.gauss(0.0, 1.0)
    chi2 = sum(rng.gauss(0.0, 1.0) ** 2 for _ in range(6))
    t_val = z / math.sqrt(max(chi2 / 6.0, 1e-9))
    return t_val * math.sqrt(4.0 / 6.0)


def conservative_cone(cagr_ann: float, vol_ann: float, horizon: int, mean_scale: float = 0.5, n_sim: int = 2000, seed: int = 42) -> Dict[str, float]:
    h = max(1, int(horizon))
    mu_d = (math.log(max(1.0 + cagr_ann, 0.1)) / 252.0) * mean_scale
    sig_d = max(vol_ann, 0.03) / math.sqrt(252.0)
    rng = random.Random(seed + h)
    vals = []
    for _ in range(n_sim):
        s = 0.0
        for _ in range(h):
            s += mu_d - 0.5 * (sig_d ** 2) + sig_d * _t6_sample(rng)
        vals.append(math.expm1(s) * 100.0)
    vals.sort()
    def pct(p: float) -> float:
        idx = min(len(vals) - 1, max(0, int(round(p * (len(vals) - 1)))))
        return round(vals[idx], 2)
    return {"p05": pct(0.05), "p25": pct(0.25), "p50": pct(0.50), "p75": pct(0.75), "p95": pct(0.95)}


def audit_pit_and_replay(days: int = 30) -> Dict:
    pits = _load_jsonl(PIT_JSONL)[-days:]
    eq_rows = _load_csv(EQUITY_CSV)
    tr_rows = _load_csv(TRADES_CSV)
    health_rows = _load_jsonl(HEALTH_JSONL)[-days:]

    # 1. コード版数・設定ハッシュの変遷
    versions = sorted({f"{p.get('code_git_sha', 'legacy')}/{p.get('config_hash', 'legacy')}" for p in pits})
    missing_days = sum(
        1 for p in pits
        if (len((p.get("missing_tickers") or {}).get("us", [])) + len((p.get("missing_tickers") or {}).get("jp", []))) > 0
    )

    # 2. PIT 目標配分 × 翌日価格変化による理想リターン再生 vs paper_equity.csv 照合
    eq_by_bot: Dict[str, Dict[str, float]] = defaultdict(dict)
    eq_ideal_by_bot: Dict[str, Dict[str, float]] = defaultdict(dict)
    for r in eq_rows:
        bk = r.get("bot_key", "")
        dt = r.get("date", "")
        try:
            eq_by_bot[bk][dt] = float(r.get("equity_jpy", 0.0))
            eq_ideal_by_bot[bk][dt] = float(r.get("equity_ideal_jpy", r.get("equity_jpy", 0.0)))
        except Exception:
            pass

    replay_summary = {}
    for bk in NEW_V3_KEYS:
        diffs_bps = []
        paired_days = 0
        for i in range(len(pits) - 1):
            p_cur, p_nxt = pits[i], pits[i + 1]
            d0, d1 = p_cur.get("market_date", ""), p_nxt.get("market_date", "")
            alloc0 = (p_cur.get("target_allocs") or {}).get(bk) or {}
            px0 = p_cur.get("prices") or {}
            px1 = p_nxt.get("prices") or {}
            if not alloc0 or d0 not in eq_ideal_by_bot[bk] or d1 not in eq_ideal_by_bot[bk]:
                continue
            # PITリプレイ日次リターン
            r_pit = 0.0
            for asset, w in alloc0.items():
                if asset in px0 and asset in px1 and float(px0[asset]) > 0:
                    r_pit += float(w) * (float(px1[asset]) / float(px0[asset]) - 1.0)
            eq0 = eq_ideal_by_bot[bk][d0]
            eq1 = eq_ideal_by_bot[bk][d1]
            if eq0 > 0:
                r_live_ideal = (eq1 / eq0) - 1.0
                diffs_bps.append((r_live_ideal - r_pit) * 10000.0)
                paired_days += 1

        if paired_days > 0:
            mean_diff = sum(diffs_bps) / paired_days
            max_abs = max(abs(x) for x in diffs_bps)
            status = "PASS" if max_abs < 35.0 else "CHECK_DRIFT"
        else:
            mean_diff = 0.0
            max_abs = 0.0
            status = "ACCUMULATING"
        replay_summary[bk] = {
            "paired_days": paired_days,
            "mean_diff_bps": round(mean_diff, 2),
            "max_abs_diff_bps": round(max_abs, 2),
            "status": status,
        }

    # 3. 実測スリッページ集計 (target_price vs exec_price)
    slip_by_cat: Dict[str, List[float]] = defaultdict(list)
    for r in tr_rows:
        asset = r.get("asset", "")
        cat = "FX" if asset in ("USD/JPY", "EUR/USD") else (
            "CRYPTO" if asset in ("BTC", "ETH", "SOL") else (
                "JP_STOCK" if asset.endswith(".T") else "US_ETF"
            )
        )
        if r.get("slip_bps"):
            try:
                slip_by_cat[cat].append(float(r["slip_bps"]))
            except Exception:
                pass
        elif r.get("notional_jpy") and r.get("cost_jpy"):
            try:
                n_jpy = float(r["notional_jpy"])
                c_jpy = float(r["cost_jpy"])
                if n_jpy > 0:
                    slip_by_cat[cat].append((c_jpy / n_jpy) * 10000.0)
            except Exception:
                pass

    slip_summary = {
        cat: {
            "n_fills": len(vals),
            "avg_bps": round(sum(vals) / len(vals), 2),
            "max_bps": round(max(vals), 2),
        }
        for cat, vals in sorted(slip_by_cat.items()) if vals
    }

    # 4. 保守的期待レンジ (コーン) 検査
    cone_checks = {}
    for bk, (cagr_p, vol_p) in V3_PRIORS.items():
        dates = sorted(eq_by_bot[bk].keys())
        if len(dates) >= 2:
            eq0 = eq_by_bot[bk][dates[0]]
            eq1 = eq_by_bot[bk][dates[-1]]
            act_pct = ((eq1 / max(eq0, 1e-6)) - 1.0) * 100.0
            n_ret = len(dates) - 1
        else:
            act_pct = 0.0
            n_ret = 0
        c_now = conservative_cone(cagr_p, vol_p, max(n_ret, 5), mean_scale=0.5, n_sim=1500, seed=42)
        verdict = "WARMUP" if n_ret < 5 else (
            "BELOW_P05_ALERT" if act_pct < c_now["p05"] else (
                "ABOVE_P95_WARN" if act_pct > c_now["p95"] else "IN_RANGE_OK"
            )
        )
        cone_checks[bk] = {
            "n_ret_days": n_ret,
            "actual_pct": round(act_pct, 2),
            "cone_now": c_now,
            "verdict": verdict,
        }

    return {
        "window_days_requested": days,
        "pit_snapshots_checked": len(pits),
        "health_logs_checked": len(health_rows),
        "code_versions_seen": versions,
        "days_with_missing_tickers": missing_days,
        "replay_parity": replay_summary,
        "realized_slippage_bps": slip_summary,
        "expectation_cone_audit": cone_checks,
        "reference_master_cones_mean05": {
            "3m_63d":  conservative_cone(0.225, 0.145, 63,  mean_scale=0.5),
            "6m_126d": conservative_cone(0.225, 0.145, 126, mean_scale=0.5),
            "1y_252d": conservative_cone(0.225, 0.145, 252, mean_scale=0.5),
        },
    }


def main():
    parser = argparse.ArgumentParser(description="Crossandra V3.0 Replay Parity & Expectation Cone Audit")
    parser.add_argument("--days", type=int, default=30, help="Inspection window in PIT days (default: 30)")
    args = parser.parse_args()
    res = audit_pit_and_replay(days=args.days)
    print(json.dumps(res, indent=2, ensure_ascii=False))


if __name__ == "__main__":
    main()
