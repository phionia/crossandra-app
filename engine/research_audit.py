# ==============================================================================
# Crossandra ライブ研究・統計監査エンジン (Research Audit Suite V1.0)
#   1. 全8モデル ライブ統計監査 (Sharpe / t値 / 片側p値 / 120試行補正 Deflated Sharpe / IR / 勝率 / PF)
#   2. 実装ショートフォール分解 (無コスト理想 vs 現実1x vs 鬼2x コストドラッグ)
#   3. 日本株全50銘柄 ライブ断面 RankIC 自動採点 (1D / 5D / 20D)
#   4. 4軸物理装甲・MOTの純寄与監査 (無装甲SPY vs 装甲済SPY) ＆ レジーム別成績分解
#   5. 8モデル間 ライブ実測相関マトリクス
#   6. FX 17特徴量 分布ドリフト (構造変化 Zスコア) 警報
#   7. 週次研究レポート (data/weekly_research_report.md) 自動生成
# ==============================================================================

from __future__ import annotations

import json
import math
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Dict, List, Tuple

import numpy as np
import pandas as pd
from scipy.special import logsumexp
from scipy.stats import norm, spearmanr

ROOT_DIR = Path(__file__).resolve().parent.parent
DATA_DIR = ROOT_DIR / "data"
DATA_DIR.mkdir(parents=True, exist_ok=True)

PAPER_EQUITY_CSV = DATA_DIR / "paper_equity.csv"
JP_ALL_SCORES_CSV = DATA_DIR / "jp_all_scores_log.csv"
V3_JP5_SCORES_CSV = DATA_DIR / "v3_jp5_scores_log.csv"
PIT_SNAPSHOTS_JSONL = DATA_DIR / "pit_snapshots.jsonl"
HEALTH_LOG_JSONL = DATA_DIR / "health_log.jsonl"
RESEARCH_REPORT_MD = DATA_DIR / "weekly_research_report.md"

JST = timezone(timedelta(hours=9))
N_TRIALS_LEDGER = 120  # 試行回数台帳 (Live_Governance_and_Trial_Ledger.md 準拠)

# 新V3.4-Hybrid 6年実測バックテスト基準 (期待レンジ・コーン ＆ SF-EDET 算出用; mean_scale=0.5 で保守割引)
V3_BACKTEST_PRIORS: Dict[str, Tuple[float, float]] = {
    "stockml_v3_all":        (0.226, 0.117),  # E3ハイブリッド: CAGR 22.6%, Vol 11.7%, SR 1.80
    "stockml_v3_jp5":        (0.269, 0.174),  # JP5+権利落除外: CAGR 26.9%, Vol 17.4%, SR 1.46
    "stockml_v3_us_r04_cta": (0.251, 0.175),  # US R04->CTA循環: CAGR 25.1%, Vol 17.5%, SR 1.37
    "stockml_v3_commod6":    (0.253, 0.179),  # V3.4 COMMOD6: CAGR 25.3%, Vol 17.9%, SR 1.35
    "stockml_v3_us_r04":     (0.216, 0.167),  # US R04現金基準: CAGR 21.6%, Vol 16.7%, SR 1.26
    "stockml_v3_cta":        (0.122, 0.126),  # CTA_NE6_VT12: CAGR 12.2%, Vol 12.6%, SR 0.98
    "stockml_v3_hrp14":      (0.128, 0.105),  # V3.4 HRP13無ヘッジ: CAGR 12.8%, Vol 10.5%, SR 1.20
}


def _deflated_sharpe_prob(sr_ann: float, n_days: int, skew: float = 0.0, kurt: float = 3.0, n_trials: int = N_TRIALS_LEDGER) -> float:
    """Bailey & Lopez de Prado (2014) Deflated Sharpe Ratio (DSR): 多重検定補正後の真の正エッジ確率 [0, 1]"""
    if n_days < 5 or not np.isfinite(sr_ann):
        return 0.5
    # 日次Sharpeスケールへ変換
    sr_d = sr_ann / math.sqrt(252.0)
    # N試行下のゼロスキル最大期待日次Sharpe (Euler-Mascheroni近似)
    euler_gamma = 0.5772156649
    z1 = norm.ppf(1.0 - 1.0 / max(n_trials, 2))
    z2 = norm.ppf(1.0 - 1.0 / (max(n_trials, 2) * math.e))
    sr_star_d = ((1.0 - euler_gamma) * z1 + euler_gamma * z2) / math.sqrt(max(n_days - 1, 1))
    denom_sq = max(1e-8, 1.0 - skew * sr_d + ((kurt - 1.0) / 4.0) * (sr_d ** 2))
    z_stat = (sr_d - sr_star_d) * math.sqrt(max(n_days - 1, 1)) / math.sqrt(denom_sq)
    return float(norm.cdf(z_stat))


def _audit_model_statistics(payload: Dict) -> Tuple[List[Dict], Dict]:
    """全8モデルのライブ統計監査 ＋ 8モデル実測相関マトリクス"""
    bots_meta = payload.get("paper_bots", {})
    if not PAPER_EQUITY_CSV.exists():
        return [], {"assets": [], "matrix": [], "n_days": 0}

    df = pd.read_csv(PAPER_EQUITY_CSV)
    if df.empty or "bot_key" not in df.columns:
        return [], {"assets": [], "matrix": [], "n_days": 0}

    df = df.drop_duplicates(subset=["bot_key", "date"], keep="last").sort_values(["bot_key", "date"])
    stats_rows: List[Dict] = []
    ret_series_map: Dict[str, pd.Series] = {}

    for bk, grp in df.groupby("bot_key"):
        g = grp.sort_values("date").reset_index(drop=True)
        eq = pd.to_numeric(g["equity_jpy"], errors="coerce").dropna()
        bn = pd.to_numeric(g["bench_spy_jpy"], errors="coerce").reindex(eq.index).ffill()
        n_obs = len(eq)
        meta = bots_meta.get(bk, {})
        init_cap = float(meta.get("initial_capital") or (eq.iloc[0] if n_obs >= 1 else 1.0))
        # ★ initial_capital を起点(Day -1)として含め、初日リターン欠落による符号反転を防止
        eq_full = pd.concat([pd.Series([init_cap]), eq.reset_index(drop=True)], ignore_index=True)
        bn_full = pd.concat([pd.Series([init_cap]), bn.reset_index(drop=True)], ignore_index=True)
        r = eq_full.pct_change().dropna()
        rb = bn_full.pct_change().dropna()
        n_ret = len(r)

        if n_ret >= 2:
            r_dates = g.loc[eq.index, "date"].values
            ret_series_map[bk] = pd.Series(r.values[:len(r_dates)], index=r_dates[:len(r)])

        label = meta.get("label", bk)
        tier_lbl = meta.get("tier_label", str(g["tier"].iloc[-1]) if "tier" in g.columns else "")
        ret_tot = float(meta.get("ret_pct", (eq.iloc[-1] / max(init_cap, 1.0) - 1.0) * 100.0)) if n_obs >= 1 else 0.0
        ret_ideal = float(meta.get("ret_ideal_pct", ret_tot))
        ret_2x = float(meta.get("ret_strict_2x_pct", ret_tot))
        cost_drag_1x = round(ret_ideal - ret_tot, 2)
        cost_drag_2x = round(ret_ideal - ret_2x, 2)

        stat_ready = n_ret >= 20
        if stat_ready:
            mean_d = float(r.mean())
            std_d = float(r.std(ddof=1))
            vol_ann = std_d * math.sqrt(252.0) * 100.0
            sr_ann = (mean_d / max(std_d, 1e-8)) * math.sqrt(252.0) if std_d > 1e-8 else 0.0
            t_stat = (mean_d / max(std_d, 1e-8)) * math.sqrt(n_ret) if std_d > 1e-8 else 0.0
            p_val = float(1.0 - norm.cdf(t_stat))
            sk = float(r.skew()) if np.isfinite(r.skew()) else 0.0
            ku = float(r.kurt() + 3.0) if np.isfinite(r.kurt()) else 3.0
            dsr_pct = _deflated_sharpe_prob(sr_ann, n_ret, sk, ku, N_TRIALS_LEDGER) * 100.0

            ex = r - rb.reindex(r.index).fillna(0.0)
            ex_sd = float(ex.std(ddof=1))
            ir_ann = (float(ex.mean()) / max(ex_sd, 1e-8)) * math.sqrt(252.0) if ex_sd > 1e-8 else 0.0
            win_rate = float((r > 0).mean() * 100.0)
            gains = float(r[r > 0].sum())
            losses = abs(float(r[r < 0].sum()))
            pf = round(gains / max(losses, 1e-8), 2) if losses > 1e-8 else (9.99 if gains > 0 else 1.0)
        else:
            vol_ann = float(r.std(ddof=1) * math.sqrt(252.0) * 100.0) if n_ret >= 2 else 0.0
            sr_ann = None
            t_stat = 0.0
            p_val = 0.5
            dsr_pct = None
            ir_ann = None
            win_rate = float((r > 0).mean() * 100.0) if n_ret >= 1 else 0.0
            pf = 1.0

        stats_rows.append({
            "bot_key": bk,
            "label": label,
            "generation": meta.get("generation", "LEGACY"),
            "tier_label": tier_lbl,
            "n_days": n_obs,
            "n_ret": n_ret,
            "stat_ready": stat_ready,
            "ret_pct": round(ret_tot, 2),
            "ret_ideal_pct": round(ret_ideal, 2),
            "ret_2x_pct": round(ret_2x, 2),
            "cost_drag_1x_pct": cost_drag_1x,
            "cost_drag_2x_pct": cost_drag_2x,
            "vol_ann_pct": round(vol_ann, 1),
            "sharpe": round(sr_ann, 2) if sr_ann is not None else None,
            "t_stat": round(t_stat, 2),
            "p_value": round(p_val, 3),
            "dsr_pct": round(dsr_pct, 1) if dsr_pct is not None else None,
            "ir_vs_spy": round(ir_ann, 2) if ir_ann is not None else None,
            "win_rate_pct": round(win_rate, 1),
            "profit_factor": pf,
            "max_dd_pct": round(float(pd.to_numeric(g["dd_pct"], errors="coerce").min()), 2) if "dd_pct" in g.columns else 0.0,
        })

    stats_rows.sort(
        key=lambda x: (1 if x["stat_ready"] else 0, x["sharpe"] if x["sharpe"] is not None else -999.0, x["ret_pct"]),
        reverse=True,
    )

    # 8モデル間 ライブ実測相関マトリクス
    corr_out = {"assets": [], "labels": [], "matrix": [], "n_days": 0}
    if len(ret_series_map) >= 2:
        rmat = pd.DataFrame(ret_series_map).dropna(how="all").fillna(0.0)
        if len(rmat) >= 3:
            cmat = rmat.corr().fillna(0.0)
            cols = list(cmat.columns)
            corr_out = {
                "assets": cols,
                "labels": [bots_meta.get(c, {}).get("label", c)[:10] for c in cols],
                "matrix": [[round(float(v), 2) for v in row] for row in cmat.values],
                "n_days": len(rmat),
            }

    return stats_rows, corr_out


def _audit_jp_live_rank_ic() -> Dict:
    """日本株全50銘柄ログ (jp_all_scores_log.csv) から 1D/5D/20D ライブ断面 RankIC を自動採点"""
    out = {"dates_logged": 0, "stocks_per_day": 0, "horizons": {}}
    if not JP_ALL_SCORES_CSV.exists():
        return out
    try:
        df = pd.read_csv(JP_ALL_SCORES_CSV)
        if df.empty or "data_date" not in df.columns:
            return out
        df = df.drop_duplicates(subset=["data_date", "ticker"], keep="last").sort_values(["data_date", "ticker"])
        dates = sorted(df["data_date"].astype(str).unique())
        out["dates_logged"] = len(dates)
        out["stocks_per_day"] = int(df.groupby("data_date")["ticker"].count().iloc[-1])

        px_piv = df.pivot(index="data_date", columns="ticker", values="close_jpy").sort_index()
        w_piv = df.pivot(index="data_date", columns="ticker", values="target_weight").sort_index()
        ibs_piv = df.pivot(index="data_date", columns="ticker", values="ibs").sort_index()
        r20_piv = df.pivot(index="data_date", columns="ticker", values="ret20").sort_index()

        for h_days in (1, 5, 20):
            fwd = px_piv.shift(-h_days) / px_piv - 1.0
            ic_w, ic_ibs, ic_r20 = [], [], []
            for dt in fwd.index:
                y = fwd.loc[dt].dropna()
                if len(y) < 15:
                    continue
                for arr, piv, sign in ((ic_w, w_piv, +1.0), (ic_ibs, ibs_piv, -1.0), (ic_r20, r20_piv, +1.0)):
                    x = (piv.loc[dt] * sign).reindex(y.index).dropna()
                    yy = y.reindex(x.index)
                    if len(x) >= 15 and x.nunique() >= 3 and yy.nunique() >= 3:
                        rho, _ = spearmanr(x.values, yy.values)
                        if np.isfinite(rho):
                            arr.append(float(rho))

            def _summ(vals):
                if not vals:
                    return {"n": 0, "mean_ic": None, "ic_ir": None, "pos_rate": None}
                a = np.array(vals, dtype=float)
                sd = float(a.std(ddof=1)) if len(a) > 1 else 0.0
                return {
                    "n": len(a),
                    "mean_ic": round(float(a.mean()), 4),
                    "ic_ir": round(float(a.mean() / max(sd, 1e-6)), 2) if sd > 1e-6 else 0.0,
                    "pos_rate": round(float((a > 0).mean() * 100.0), 1),
                }

            out["horizons"][f"{h_days}d"] = {
                "blend_weight": _summ(ic_w),
                "neg_ibs": _summ(ic_ibs),
                "mom_20d": _summ(ic_r20),
            }
    except Exception:
        pass
    return out


def _audit_armor_counterfactual_and_regimes() -> Dict:
    """PITスナップショットから『4軸装甲×MOTの純寄与 (無装甲SPY vs 装甲済SPY)』＆レジーム別成績を自動採点"""
    out = {
        "n_snapshots": 0,
        "unarmored_spy_pct": 0.0,
        "armored_spy_pct": 0.0,
        "armor_net_alpha_pct": 0.0,
        "avg_armor_mult": 1.0,
        "regimes": [],
    }
    if not PIT_SNAPSHOTS_JSONL.exists():
        return out
    snaps = []
    for line in PIT_SNAPSHOTS_JSONL.read_text(encoding="utf-8").splitlines():
        if line.strip():
            try:
                snaps.append(json.loads(line))
            except Exception:
                pass
    snaps.sort(key=lambda s: s.get("market_date", ""))
    out["n_snapshots"] = len(snaps)
    if len(snaps) < 2:
        if snaps:
            a0 = snaps[-1].get("armors", {})
            out["avg_armor_mult"] = round(float(a0.get("w_us_final", 1.0)) * float(a0.get("w_mot", 1.0)), 3)
        return out

    rows = []
    for i in range(1, len(snaps)):
        prev_s, cur_s = snaps[i - 1], snaps[i]
        p0 = float(prev_s.get("prices", {}).get("SPY", 0.0))
        p1 = float(cur_s.get("prices", {}).get("SPY", 0.0))
        if p0 <= 0 or p1 <= 0:
            continue
        r_spy = (p1 / p0) - 1.0
        arm_prev = prev_s.get("armors", {})
        w_arm = float(arm_prev.get("w_us_final", 1.0)) * float(arm_prev.get("w_mot", 1.0))
        r_arm = w_arm * r_spy
        vix_p = float(prev_s.get("macro", {}).get("vix", 18.0))
        hurst_p = float(arm_prev.get("hurst_spy", 0.5))
        fx0 = float(prev_s.get("macro", {}).get("usdjpy", 150.0))
        fx1 = float(cur_s.get("macro", {}).get("usdjpy", 150.0))
        rows.append({
            "date": cur_s.get("market_date"),
            "r_spy": r_spy, "r_arm": r_arm, "w_arm": w_arm,
            "vix_high": vix_p >= 20.0,
            "hurst_range": hurst_p < 0.50,
            "yen_strong": fx1 < fx0,
            "spy_down": r_spy < 0.0,
        })

    if not rows:
        return out
    df_r = pd.DataFrame(rows)
    eq_u = float((1.0 + df_r["r_spy"]).prod() - 1.0) * 100.0
    eq_a = float((1.0 + df_r["r_arm"]).prod() - 1.0) * 100.0
    out["unarmored_spy_pct"] = round(eq_u, 2)
    out["armored_spy_pct"] = round(eq_a, 2)
    out["armor_net_alpha_pct"] = round(eq_a - eq_u, 2)
    out["avg_armor_mult"] = round(float(df_r["w_arm"].mean()), 3)

    regime_defs = [
        ("株下落日 (SPY<0)", df_r["spy_down"]),
        ("株上昇日 (SPY>=0)", ~df_r["spy_down"]),
        ("高VIX局面 (VIX>=20)", df_r["vix_high"]),
        ("レンジ局面 (H_VR<0.5)", df_r["hurst_range"]),
        ("円高日 (USD/JPY下落)", df_r["yen_strong"]),
    ]
    for name, mask in regime_defs:
        sub = df_r[mask]
        if len(sub) == 0:
            continue
        u_sum = float(sub["r_spy"].sum() * 100.0)
        a_sum = float(sub["r_arm"].sum() * 100.0)
        out["regimes"].append({
            "name": name, "days": int(len(sub)),
            "unarmored_pct": round(u_sum, 2),
            "armored_pct": round(a_sum, 2),
            "armor_diff_pct": round(a_sum - u_sum, 2),
        })
    return out


def _audit_feature_drift(payload: Dict, bundle: Dict = None) -> Dict:
    """FX 17特徴量の学習分布に対する現在Zスコアから構造変化(ドリフト)を自動検知"""
    feats = payload.get("analytics", {}).get("fx_features_snapshot", [])
    alerts = []
    max_abs_z = 0.0
    mean_arr = std_arr = f_names = None
    if bundle and "fx_bundles" in bundle and "USD/JPY" in bundle["fx_bundles"]:
        jb = bundle["fx_bundles"]["USD/JPY"]
        mean_arr = np.asarray(jb["mean"]).reshape(-1)
        std_arr = np.asarray(jb["std"]).reshape(-1)
        f_names = jb.get("feature_names", [])

    name_to_idx = {n: i for i, n in enumerate(f_names)} if f_names else {}
    for f in feats:
        key = f["key"]
        raw = float(f["raw"])
        z_val = None
        if key in name_to_idx:
            i = name_to_idx[key]
            z_val = (raw - float(mean_arr[i])) / max(float(std_arr[i]), 1e-6)
        elif key.endswith("_Z"):
            z_val = raw
        if z_val is not None and np.isfinite(z_val):
            az = abs(z_val)
            max_abs_z = max(max_abs_z, az)
            if az >= 2.0:
                alerts.append({
                    "key": key, "name": f["name"], "display": f["display"],
                    "z": round(float(z_val), 2),
                    "severity": "ALERT" if az >= 3.0 else "WARN",
                })
    alerts.sort(key=lambda x: abs(x["z"]), reverse=True)
    status = "DRIFT_ALERT" if max_abs_z >= 3.0 else ("DRIFT_WARN" if max_abs_z >= 2.2 else "NORMAL")
    return {
        "status": status,
        "max_abs_z": round(float(max_abs_z), 2),
        "alert_count": len(alerts),
        "alerts": alerts[:8],
    }


def _write_markdown_report(audit: Dict, payload: Dict) -> None:
    now_jst = datetime.now(JST).strftime("%Y-%m-%d %H:%M JST")
    lines = [
        f"# Crossandra V3.0 ライブ研究・統計監査レポート ({payload.get('market_date', '')})",
        f"- **生成時刻**: {now_jst}",
        f"- **多重検定補正基準**: 試行回数台帳 `N = {N_TRIALS_LEDGER}` (Deflated Sharpe Ratio)",
        f"- **判断時点スナップショット蓄積**: `{audit['armor_audit']['n_snapshots']}日` (`data/pit_snapshots.jsonl`)",
        f"- **特徴量ドリフト状態**: `{audit['feature_drift']['status']}` (最大 |Z| = `{audit['feature_drift']['max_abs_z']}σ`)",
        "",
        "## 1. 全8モデル ライブ統計監査 ＆ 実装ショートフォール",
        "| モデル | 区分 | 日数 | 現実1x | 無コスト | 鬼2x | コスト差 | Sharpe | t値 | DSR(120補正) | 対SPY IR | MaxDD |",
        "| :--- | :---: | :---: | :---: | :---: | :---: | :---: | :---: | :---: | :---: | :---: | :---: |",
    ]
    for r in audit["model_stats"]:
        sr_s = f"{r['sharpe']:+.2f}" if r.get("sharpe") is not None else "--"
        t_s = f"{r['t_stat']:+.2f}" if r.get("stat_ready") else "--"
        dsr_s = f"{r['dsr_pct']:.1f}%" if r.get("dsr_pct") is not None else "--"
        ir_s = f"{r['ir_vs_spy']:+.2f}" if r.get("ir_vs_spy") is not None else "--"
        lines.append(
            f"| {r['label']} | {r['tier_label']} | {r['n_days']} | {r['ret_pct']:+.2f}% | {r['ret_ideal_pct']:+.2f}% | "
            f"{r['ret_2x_pct']:+.2f}% | -{r['cost_drag_1x_pct']:.2f}% | {sr_s} | {t_s} | "
            f"{dsr_s} | {ir_s} | {r['max_dd_pct']:.2f}% |"
        )

    aa = audit["armor_audit"]
    lines.extend([
        "",
        "## 2. 4軸物理装甲 × MOT 純寄与 (カウンターファクチュアル監査)",
        f"- 無装甲 SPY (円建て): `{aa['unarmored_spy_pct']:+.2f}%` vs 装甲適用 SPY: `{aa['armored_spy_pct']:+.2f}%` → **装甲純寄与: `{aa['armor_net_alpha_pct']:+.2f}%`** (平均装甲倍率 `{aa['avg_armor_mult']}x`)",
    ])
    for rg in aa["regimes"]:
        lines.append(f"  - {rg['name']} ({rg['days']}日): 無装甲 `{rg['unarmored_pct']:+.2f}%` vs 装甲済 `{rg['armored_pct']:+.2f}%` (差 `{rg['armor_diff_pct']:+.2f}%`)")

    jic = audit["jp_live_ic"]
    lines.extend([
        "",
        "## 3. 日本株全50銘柄 ライブ断面 RankIC",
        f"- 記録日数: `{jic['dates_logged']}日` (各日 `{jic['stocks_per_day']}銘柄`)",
    ])
    for hk, hv in jic.get("horizons", {}).items():
        bw = hv.get("blend_weight", {})
        if bw.get("n", 0) > 0:
            lines.append(f"  - `{hk}` 先: 6エンジン合算 IC=`{bw['mean_ic']:+.4f}` (n={bw['n']}, 正IC率 {bw['pos_rate']}%)")

    if audit["feature_drift"]["alerts"]:
        lines.extend(["", "## 4. 特徴量ドリフト警告 (|Z| >= 2.0)"])
        for al in audit["feature_drift"]["alerts"]:
            lines.append(f"- [{al['severity']}] **{al['name']}** (`{al['display']}`): Z = `{al['z']:+.2f}σ`")

    hc = audit.get("daily_health") or {}
    if hc:
        lines.extend([
            "",
            "## 5. システム稼働ヘルス ＆ 期待レンジ(コーン) 故障検知",
            f"- **ヘルス状態**: `{hc.get('status', 'OK')}` | Code SHA: `{hc.get('code_git_sha', '--')}` | Config Hash: `{hc.get('config_hash', '--')}`",
            f"- **データ遅延**: US `{hc.get('us_lag_days', 0)}日` / JP `{hc.get('jp_lag_days', 0)}日` | 欠損: US `{hc.get('missing_us_count', 0)}` / JP `{hc.get('missing_jp_count', 0)}`",
        ])
        for iss in hc.get("issues", []):
            lines.append(f"  - ⚠️ {iss}")

    ec = audit.get("expectation_cone") or {}
    if ec.get("models"):
        lines.append("- **期待レンジ(コーン, mean_scale=0.5 保守基準)**:")
        for m in ec["models"]:
            lines.append(
                f"  - {m['label']} ({m['n_ret']}日): 実績 `{m['actual_pct']:+.2f}%` vs [p05 `{m['p05']:+.1f}%` .. p50 `{m['p50']:+.1f}%` .. p95 `{m['p95']:+.1f}%`] -> `{m['status']}`"
            )

    RESEARCH_REPORT_MD.write_text("\n".join(lines) + "\n", encoding="utf-8")


def _simulate_cone_quantiles(cagr_ann: float, vol_ann: float, horizon: int, mean_scale: float = 0.5, n_sim: int = 3000, seed: int = 42) -> Dict[str, float]:
    """保守的期待レンジ(コーン): バックテスト平均を mean_scale(0.5) に割引し、ファットテール(t分布df=6)でN日累積リターン帯を算出"""
    h = max(1, int(horizon))
    mu_d = (math.log(max(1.0 + cagr_ann, 0.1)) / 252.0) * mean_scale
    sig_d = max(vol_ann, 0.03) / math.sqrt(252.0)
    rng = np.random.default_rng(seed + h)
    # df=6 の標準化t乱数 (標準偏差1.0に正規化: sqrt((df-2)/df))
    df_t = 6.0
    shocks = rng.standard_t(df_t, size=(n_sim, h)) * math.sqrt((df_t - 2.0) / df_t)
    daily_log_r = mu_d - 0.5 * (sig_d ** 2) + sig_d * shocks
    cum_r = np.expm1(np.sum(daily_log_r, axis=1))
    qs = [float(round(x * 100.0, 2)) for x in np.percentile(cum_r, [5, 25, 50, 75, 95])]
    return dict(zip(["p05", "p25", "p50", "p75", "p95"], qs))


def _audit_expectation_cone(model_stats: List[Dict]) -> Dict:
    """ライブ累積リターンが期待レンジ(p05..p95)内に収まっているか自動故障検知"""
    rows = []
    alerts = []
    for m in model_stats:
        bk = m.get("bot_key", "")
        if bk not in V3_BACKTEST_PRIORS:
            continue
        cagr_p, vol_p = V3_BACKTEST_PRIORS[bk]
        n_ret = int(m.get("n_ret", 0))
        act = float(m.get("ret_pct", 0.0))
        q_now = _simulate_cone_quantiles(cagr_p, vol_p, max(n_ret, 5), mean_scale=0.5, n_sim=3000, seed=42)
        if n_ret < 5:
            status = "WARMUP"
            note = f"蓄積中 ({n_ret}/5営業日〜判定)"
        elif act < q_now["p05"]:
            status = "BELOW_P05"
            note = "🚨 下位5%割れ: バグ/コスト想定違い/構造変化を要点検"
            alerts.append(f"{m['label']}: 実績{act:+.2f}% < p05({q_now['p05']:+.2f}%)")
        elif act > q_now["p95"]:
            status = "ABOVE_P95"
            note = "⚠️ 上位5%超え: 出来すぎ要点検(先読み/約定理想化)"
            alerts.append(f"{m['label']}: 実績{act:+.2f}% > p95({q_now['p95']:+.2f}%)")
        else:
            status = "IN_RANGE"
            note = "🟢 期待レンジ内 (正常)"

        rows.append({
            "bot_key": bk,
            "label": m.get("label", bk),
            "n_ret": n_ret,
            "actual_pct": round(act, 2),
            "p05": q_now["p05"],
            "p25": q_now["p25"],
            "p50": q_now["p50"],
            "p75": q_now["p75"],
            "p95": q_now["p95"],
            "status": status,
            "note": note,
        })

    # 参考基準コーン: 新V3.0 統合マスター (3ヶ月 / 半年 / 1年, mean_scale=0.5)
    cagr_m, vol_m = V3_BACKTEST_PRIORS["stockml_v3_all"]
    ref_horizons = {
        "3m_63d":  _simulate_cone_quantiles(cagr_m, vol_m, 63,  mean_scale=0.5, n_sim=4000, seed=101),
        "6m_126d": _simulate_cone_quantiles(cagr_m, vol_m, 126, mean_scale=0.5, n_sim=4000, seed=102),
        "1y_252d": _simulate_cone_quantiles(cagr_m, vol_m, 252, mean_scale=0.5, n_sim=4000, seed=103),
    }
    overall = "ALERT" if any(r["status"] == "BELOW_P05" for r in rows) else (
        "WARN" if any(r["status"] == "ABOVE_P95" for r in rows) else (
            "WARMUP" if all(r["status"] == "WARMUP" for r in rows) else "OK"
        )
    )
    return {
        "mean_scale": 0.5,
        "status": overall,
        "alerts": alerts,
        "models": rows,
        "ref_master_horizons": ref_horizons,
    }


def _audit_v3_jp5_rank_ic() -> Dict:
    """新V3.0 日本株5本柱 全50銘柄生スコアログ (data/v3_jp5_scores_log.csv) の 1D/5D/20D ライブ断面 RankIC"""
    out = {"dates_logged": 0, "stocks_per_day": 0, "horizons": {}}
    if not V3_JP5_SCORES_CSV.exists():
        return out
    try:
        df = pd.read_csv(V3_JP5_SCORES_CSV)
        if df.empty or "date" not in df.columns or "ticker" not in df.columns:
            return out
        df = df.drop_duplicates(subset=["date", "ticker"], keep="last").sort_values(["date", "ticker"])
        dates = sorted(df["date"].astype(str).unique())
        out["dates_logged"] = len(dates)
        out["stocks_per_day"] = int(df.groupby("date")["ticker"].nunique().iloc[-1])

        piv_close = df.pivot(index="date", columns="ticker", values="close").sort_index()
        sig_cols = ["blend_weight", "neg_ibs", "near52w", "mf8_flow", "mom_20d"]
        piv_sigs = {
            c: df.pivot(index="date", columns="ticker", values=c).sort_index()
            for c in sig_cols if c in df.columns
        }

        for h_days, h_lbl in ((1, "1d"), (5, "5d"), (20, "20d")):
            fwd_ret = piv_close.shift(-h_days) / piv_close - 1.0
            h_res = {}
            for sc, sdf in piv_sigs.items():
                ics = []
                for dt in sdf.index:
                    if dt not in fwd_ret.index:
                        continue
                    x = pd.to_numeric(sdf.loc[dt], errors="coerce")
                    y = pd.to_numeric(fwd_ret.loc[dt], errors="coerce")
                    valid = x.notna() & y.notna()
                    if int(valid.sum()) >= 10 and x[valid].nunique() >= 3 and y[valid].nunique() >= 3:
                        rho, _ = spearmanr(x[valid], y[valid])
                        if np.isfinite(rho):
                            ics.append(float(rho))
                if ics:
                    arr = np.array(ics)
                    h_res[sc] = {
                        "n": len(ics),
                        "mean_ic": round(float(arr.mean()), 4),
                        "ic_ir": round(float(arr.mean() / max(float(arr.std(ddof=1)), 1e-6)), 2) if len(ics) >= 2 else 0.0,
                        "pos_rate": round(float((arr > 0).mean() * 100.0), 1),
                    }
                else:
                    h_res[sc] = {"n": 0, "mean_ic": 0.0, "ic_ir": 0.0, "pos_rate": 0.0}
            out["horizons"][h_lbl] = h_res
    except Exception as e:
        out["error"] = str(e)
    return out


def _audit_daily_health(payload: Dict) -> Dict:
    """毎朝の自動稼働ヘルスチェック (鮮度・欠損・ボット整合性・コード版数) ＆ health_log.jsonl 永続記録"""
    now_jst_dt = datetime.now(JST)
    now_jst = now_jst_dt.strftime("%Y-%m-%d %H:%M JST")
    today_date = now_jst_dt.date()

    try:
        from engine.paper_trader import _resolve_code_version
        ver = _resolve_code_version()
    except Exception:
        ver = {"git_sha": "unknown", "config_hash": "unknown"}

    sm_v3 = payload.get("stockml_v3") or {}
    us_date_s = str(sm_v3.get("us_data_date") or payload.get("market_date") or "")
    jp_date_s = str(sm_v3.get("jp_data_date") or (payload.get("jp_short") or {}).get("data_date") or "")

    def _lag_days(ds: str) -> int:
        try:
            d = datetime.strptime(ds[:10], "%Y-%m-%d").date()
            return max(0, (today_date - d).days)
        except Exception:
            return 99

    us_lag = _lag_days(us_date_s)
    jp_lag = _lag_days(jp_date_s)
    miss_us = list(sm_v3.get("us_missing_tickers") or [])
    miss_jp = list(sm_v3.get("jp_missing_tickers") or [])

    pbs = payload.get("paper_bots") or {}
    expected_new = [
        "stockml_v3_all", "stockml_v3_us_r04_cta", "stockml_v3_commod6", "stockml_v3_us_r04",
        "stockml_v3_jp5", "stockml_v3_cta", "stockml_v3_hrp14",
    ]
    missing_bots = [k for k in expected_new if k not in pbs]
    bad_equity_bots = [
        k for k, v in pbs.items()
        if not np.isfinite(float(v.get("equity_jpy", 0.0))) or float(v.get("equity_jpy", 0.0)) <= 0.0
    ]

    # Stooq 二重照合 & 不変条件セルフテスト & Pre-Trade Guard の統合チェック
    stooq_rep = sm_v3.get("stooq_crosscheck") or {}
    stooq_div = [tk for tk, info in stooq_rep.items() if isinstance(info, dict) and info.get("status") == "DIVERGENCE"]
    inv_chk = sm_v3.get("invariant_check") or {"passed": True, "errors": []}
    al_guard = (sm_v3.get("aladdin_risk") or {}).get("pre_trade_guard") or {"halt_orders": False, "alerts": []}

    issues: List[str] = []
    severity = "OK"
    if stooq_div:
        issues.append(f"Stooq二重照合 >3%乖離: {','.join(stooq_div)}")
        severity = "ALERT"
    if not inv_chk.get("passed", True):
        issues.append(f"不変条件テスト異常: {'; '.join(inv_chk.get('errors', [])[:2])}")
        severity = "ALERT"
    if al_guard.get("alerts"):
        issues.append(f"Mini-Aladdinガード: {'; '.join(al_guard['alerts'][:2])}")
        if severity == "OK":
            severity = "WARN"
    if us_lag > 6:
        issues.append(f"米国データ遅延 ({us_date_s}, {us_lag}日前)")
        severity = "ALERT"
    elif us_lag > 4:
        issues.append(f"米国データやや遅延 ({us_date_s}, {us_lag}日前)")
        if severity == "OK":
            severity = "WARN"
    if jp_lag > 6:
        issues.append(f"日本株データ遅延 ({jp_date_s}, {jp_lag}日前)")
        severity = "ALERT"
    elif jp_lag > 4:
        issues.append(f"日本株データやや遅延 ({jp_date_s}, {jp_lag}日前)")
        if severity == "OK":
            severity = "WARN"
    if len(miss_us) >= 2:
        issues.append(f"米国ETF欠損 {len(miss_us)}件 ({','.join(miss_us[:5])})")
        severity = "ALERT"
    elif len(miss_us) == 1:
        issues.append(f"米国ETF欠損 1件 ({miss_us[0]})")
        if severity == "OK":
            severity = "WARN"
    if len(miss_jp) >= 4:
        issues.append(f"日本株欠損 {len(miss_jp)}件 ({','.join(miss_jp[:5])})")
        severity = "ALERT"
    elif len(miss_jp) >= 1:
        issues.append(f"日本株欠損 {len(miss_jp)}件 ({','.join(miss_jp[:5])})")
        if severity == "OK":
            severity = "WARN"
    if missing_bots:
        issues.append(f"新V3.0ボット未稼働: {','.join(missing_bots)}")
        severity = "ALERT"
    if bad_equity_bots:
        issues.append(f"資産異常(NaN/0以下): {','.join(bad_equity_bots)}")
        severity = "ALERT"

    rec = {
        "checked_at_jst": now_jst,
        "market_date": us_date_s,
        "jp_data_date": jp_date_s,
        "status": severity,
        "code_git_sha": ver["git_sha"],
        "config_hash": ver["config_hash"],
        "us_lag_days": us_lag,
        "jp_lag_days": jp_lag,
        "missing_us_count": len(miss_us),
        "missing_jp_count": len(miss_jp),
        "missing_us": miss_us[:10],
        "missing_jp": miss_jp[:10],
        "active_bots_count": len(pbs),
        "new_bots_ok": len(expected_new) - len(missing_bots),
        "new_bots_expected": len(expected_new),
        "stooq_crosscheck": stooq_rep,
        "invariant_passed": bool(inv_chk.get("passed", True)),
        "issues": issues,
    }

    # 日次ヘルスログへ追記 (同日重複を防止)
    logged_lines = []
    if HEALTH_LOG_JSONL.exists():
        logged_lines = [ln for ln in HEALTH_LOG_JSONL.read_text(encoding="utf-8").splitlines() if ln.strip()]
    today_key = str(today_date)
    if not any(today_key in ln[:45] for ln in logged_lines[-5:]):
        with HEALTH_LOG_JSONL.open("a", encoding="utf-8") as f:
            f.write(json.dumps(rec, ensure_ascii=False) + "\n")
        logged_lines.append(json.dumps(rec, ensure_ascii=False))
    rec["days_logged"] = len(logged_lines)
    return rec


def _elord_online_fdr(model_stats: List[Dict], alpha_target: float = 0.10) -> Dict:
    """Zhang et al. (2025, arXiv:2506.01452) e-LORD 任意依存下オンラインFDR制御 (e値検定)"""
    ready = [m for m in model_stats if m.get("stat_ready")]
    if not ready:
        return {"alpha_target": alpha_target, "tested": 0, "discoveries": [], "status": "ACCUMULATING (20営業日〜)"}
    w0 = 0.5 * alpha_target
    n = len(ready)
    idx = np.arange(1, n + 5, dtype=float)
    gammas = 1.0 / (idx * (np.log(idx + 2.0) ** 2))
    gammas /= np.sum(gammas)
    rej_times = []
    discoveries = []
    lam = 1.0
    for t_i, m in enumerate(ready, start=1):
        z = float(m.get("t_stat", 0.0))
        e_val = math.exp(min(30.0, lam * z - 0.5 * (lam ** 2)))
        a_t = w0 * float(gammas[t_i - 1])
        for j, tau in enumerate(rej_times):
            bonus = (alpha_target - w0) if j == 0 else alpha_target
            a_t += bonus * float(gammas[t_i - tau - 1])
        thresh = (1.0 / a_t) if a_t > 1e-12 else 1e9
        if e_val >= thresh:
            rej_times.append(t_i)
            discoveries.append({"bot_key": m["bot_key"], "label": m["label"], "e_val": round(e_val, 2), "thresh": round(thresh, 2)})
    return {
        "alpha_target": alpha_target,
        "tested": n,
        "discoveries": discoveries,
        "status": f"DISCOVERED ({len(discoveries)}/{n})" if discoveries else f"NO_DISCOVERY (0/{n})",
    }


def _audit_sf_edet(payload: Dict, alpha_arl: float = 0.0005) -> Dict:
    """V3.4 Tier-3 SF-EDET-KELLY v2.0 非侵襲劣化監視 (e値逐次変化点検知: 期待エッジ半分割れを任意時刻で検知)"""
    out_rows = []
    if not PAPER_EQUITY_CSV.exists():
        return {"status": "WARMUP", "stop_threshold": round(1.0 / alpha_arl, 1), "models": []}
    try:
        df = pd.read_csv(PAPER_EQUITY_CSV)
        if df.empty or "bot_key" not in df.columns:
            return {"status": "WARMUP", "stop_threshold": round(1.0 / alpha_arl, 1), "models": []}
        df = df.drop_duplicates(subset=["bot_key", "date"], keep="last").sort_values(["bot_key", "date"])
        bots_meta = payload.get("paper_bots", {})
        cg = np.array([0.05, 0.1, 0.2, 0.4, 0.8, 1.2])
        lg = np.clip(0.4 * cg / 0.50, 1e-4, 1.8)
        w0 = np.ones(len(cg)) / len(cg)
        B = 1.0 / alpha_arl

        for bk, (cagr_p, vol_p) in V3_BACKTEST_PRIORS.items():
            g = df[df["bot_key"] == bk].sort_values("date")
            eq = pd.to_numeric(g["equity_jpy"], errors="coerce").dropna()
            r_live = eq.pct_change().dropna().values
            n_ret = len(r_live)
            exp_sr = cagr_p / max(vol_p, 0.05)
            mu0_d = 0.5 * (exp_sr * vol_p) / 252.0
            log_R = np.full(len(cg), -np.inf)
            s2 = (vol_p ** 2) / 252.0
            Rt = 0.0
            for r_t in r_live:
                e_sign = np.clip(1.0 + lg * ((1.0 if r_t < mu0_d else 0.0) - 0.50), 1e-12, None)
                z = (mu0_d - float(r_t)) / math.sqrt(max(s2, 1e-10))
                e_sn = np.exp(np.clip(cg * z - 0.5 * (cg ** 2) * (z ** 2), -50.0, 50.0))
                log_R = np.logaddexp(0.0, log_R) + np.log(np.clip(0.5 * e_sign + 0.5 * e_sn, 1e-15, None))
                Rt = float(np.exp(min(float(logsumexp(log_R + np.log(w0))), 500.0)))
                s2 = 0.94 * s2 + 0.06 * ((float(r_t) - mu0_d) ** 2)
            st = "WARMUP" if n_ret < 10 else ("DECAY_ALERT" if Rt >= B else ("WATCH" if Rt >= 0.3 * B else "HEALTHY"))
            out_rows.append({
                "bot_key": bk,
                "label": bots_meta.get(bk, {}).get("label", bk),
                "n_ret": n_ret,
                "mu0_daily_bps": round(mu0_d * 10000.0, 2),
                "R_t": round(Rt, 2),
                "stop_threshold": round(B, 1),
                "status": st,
            })
        overall = "DECAY_ALERT" if any(x["status"] == "DECAY_ALERT" for x in out_rows) else (
            "WATCH" if any(x["status"] == "WATCH" for x in out_rows) else (
                "WARMUP" if all(x["status"] == "WARMUP" for x in out_rows) else "HEALTHY"
            )
        )
        return {"status": overall, "stop_threshold": round(B, 1), "models": out_rows}
    except Exception as e:
        return {"status": "ERROR", "error": str(e), "stop_threshold": round(1.0 / alpha_arl, 1), "models": []}


def run_research_audit(payload: Dict, bundle: Dict = None) -> Dict:
    model_stats, corr_matrix = _audit_model_statistics(payload)
    jp_live_ic = _audit_jp_live_rank_ic()
    v3_jp5_live_ic = _audit_v3_jp5_rank_ic()
    armor_audit = _audit_armor_counterfactual_and_regimes()
    feature_drift = _audit_feature_drift(payload, bundle)
    elord_fdr = _elord_online_fdr(model_stats, alpha_target=0.10)
    expectation_cone = _audit_expectation_cone(model_stats)
    daily_health = _audit_daily_health(payload)
    sf_edet = _audit_sf_edet(payload, alpha_arl=0.0005)

    audit = {
        "n_trials_ledger": N_TRIALS_LEDGER,
        "model_stats": model_stats,
        "corr_matrix": corr_matrix,
        "jp_live_ic": jp_live_ic,
        "v3_jp5_live_ic": v3_jp5_live_ic,
        "armor_audit": armor_audit,
        "feature_drift": feature_drift,
        "elord_fdr": elord_fdr,
        "expectation_cone": expectation_cone,
        "daily_health": daily_health,
        "sf_edet": sf_edet,
    }
    _write_markdown_report(audit, payload)
    print(
        f"[Research Audit Updated] {len(model_stats)} models | health={daily_health['status']} "
        f"| cone={expectation_cone['status']} | edet={sf_edet['status']} | drift={feature_drift['status']} | PIT={armor_audit['n_snapshots']}d"
    )
    return audit
