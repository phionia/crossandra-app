# ==============================================================================
# Crossandra 新V3.0 執行ラボ (Execution Lab V1.0 — 6執行方式 A/B比較 & 安全レイヤー)
#   ※ シグナル(新V3.0 確定版)は完全固定し、「自動売買の執行のやり方だけ」を6方式で同時検証!
#   対象スリーブ:
#     - stockml_v3_jp5 : 新V3.0 日本株5本柱 (+SE11/MF8)
#     - stockml_v3_all : ★新V3.0 統合マスター (US35+JP30+HRP20+CTA15)
#   6つの執行ポリシー:
#     1) close_base : 基準 (終値成行・固定デッドバンド)
#     2) next_open  : リアル翌朝寄り付き Open 約定 (オーバーナイトギャップ実測)
#     3) atr_limit  : 日中押し目指値 (±0.3×ATR14, 刺さればメイカー優遇・未約定は引け補完)
#     4) gp_partial : Gârleanu-Pedersen最適速度 (ボラ連動動的DB + 目標差50%段階リバランス)
#     5) event_gate : イベント・ブラックアウト制御 (FOMC/日銀/米CPI/雇用統計日は新規見送り・R04緊急縮小は即時)
#     6) tax_aware  : 税金最適化リバランス (含み益+3%超の銘柄は売りDB2.2倍で20.315%課税を繰延)
#   常時稼働 安全レイヤー (Production Safety Layer):
#     - 異常価格スパイク検知 (前日比±25%超 / <=0価格を自動ブロック)
#     - OHLC整合性チェック (Low <= Open, Close <= High)
#     - 冪等性キー (同日・同銘柄の二重発注を構造上ブロック)
# ==============================================================================

from __future__ import annotations

import json
import math
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any, Dict, List, Tuple

import pandas as pd

ROOT_DIR = Path(__file__).resolve().parent.parent
DATA_DIR = ROOT_DIR / "data"
DATA_DIR.mkdir(parents=True, exist_ok=True)

EXEC_STATE_PATH = DATA_DIR / "execution_lab_state.json"
EXEC_EQUITY_CSV = DATA_DIR / "execution_lab_equity.csv"
EXEC_TRADES_CSV = DATA_DIR / "execution_lab_trades.csv"

JST = timezone(timedelta(hours=9))

# 重要マクロイベント日 (FOMC / 日銀金融政策決定会合) + 毎月第1金曜(雇用統計)を自動判定
MAJOR_EVENT_DATES = {
    "2026-12-09", "2026-12-10", "2026-12-18",
    "2027-01-22", "2027-01-27", "2027-01-28",
    "2027-03-17", "2027-03-18", "2027-03-19",
    "2027-04-28", "2027-04-29", "2027-04-30",
    "2027-06-16", "2027-06-17", "2027-06-18",
}

SLEEVE_SPECS = {
    "stockml_v3_jp5": {
        "label": "新V3.0 日本株5本柱",
        "calendar": "JP",
        "initial_capital": 3_000_000.0,
        "base_db": 0.015,
    },
    "stockml_v3_all": {
        "label": "★新V3.0 統合マスター",
        "calendar": "US",
        "initial_capital": 3_000_000.0,
        "base_db": 0.025,
    },
}

POLICY_SPECS = [
    ("close_base", "① 基準: 終値成行(固定DB)", "当日の終値で即時約定する理想基準"),
    ("next_open",  "② 翌朝寄り付き Open約定", "大引けシグナルを翌営業日の実Openで約定(ギャップ実測)"),
    ("atr_limit",  "③ 押し目指値(±0.3ATR)", "翌日の日中Low/Highで指値待ち(未約定は引け補完)"),
    ("gp_partial", "④ 最適速度(動的DB+50%)", "ボラ連動デッドバンド＋目標差分の50%ずつ段階執行"),
    ("event_gate", "⑤ イベント回避ゲート", "FOMC/日銀/雇用統計日は新規延期(R-04危機売りは即時)"),
    ("tax_aware",  "⑥ 税金最適化(20.3%繰延)", "含み益+3%超の売りDBを2.2倍にし課税ドラッグを削減"),
]


def _is_major_event_day(date_str: str) -> Tuple[bool, str]:
    if date_str in MAJOR_EVENT_DATES:
        return True, "FOMC/日銀会合"
    try:
        dt = datetime.strptime(date_str, "%Y-%m-%d")
        # 毎月第1金曜 = 米雇用統計
        if dt.weekday() == 4 and 1 <= dt.day <= 7:
            return True, "米雇用統計(NFP)"
        # 毎月10〜15日の火〜木(簡易CPI警戒窓)は通知のみ、ブラックアウトはFOMC/日銀/NFPに限定
    except Exception:
        pass
    return False, ""


def _is_jp_stock(tk: str, ohlc: Dict) -> bool:
    if tk.endswith(".T"):
        return True
    return ohlc.get(tk, {}).get("currency") == "JPY"


def _unit_jpy(tk: str, px_quote: float, ohlc: Dict, usdjpy: float) -> float:
    return px_quote if _is_jp_stock(tk, ohlc) else px_quote * usdjpy


def _cost_rate(tk: str, ohlc: Dict, vix: float, is_limit_fill: bool = False) -> float:
    vix_mult = 1.0 + max(0.0, (vix - 20.0) / 15.0)
    base = 0.0010 if _is_jp_stock(tk, ohlc) else 0.0015
    if is_limit_fill:
        # 指値約定時はスプレッド/インパクト半減 (メイカー優遇)
        return base * 0.50
    return base * vix_mult


def _run_safety_audit(ohlc: Dict[str, Dict], date_str: str) -> Tuple[Dict[str, Dict], Dict]:
    """⑥ 執行安全レイヤー: 異常価格スパイク検知(±25%超) ＆ OHLC整合性監査"""
    clean: Dict[str, Dict] = {}
    blocked: List[Dict] = []
    warnings_list: List[str] = []

    for tk, row in (ohlc or {}).items():
        c = float(row.get("close", 0.0))
        pc = float(row.get("prev_close", c))
        o = float(row.get("open", c))
        h = float(row.get("high", max(o, c)))
        l = float(row.get("low", min(o, c)))
        if c <= 0 or not math.isfinite(c):
            blocked.append({"ticker": tk, "reason": "価格<=0/NaN"})
            continue
        if pc > 0 and abs(c / pc - 1.0) >= 0.25:
            blocked.append({"ticker": tk, "reason": f"異常スパイク({(c/pc-1)*100:+.1f}%)"})
            continue
        if o <= 0 or not math.isfinite(o):
            o = c
        if h < max(o, c) or l > min(o, c) or l <= 0:
            warnings_list.append(f"{tk}:OHLC補正")
            h = max(h, o, c)
            l = min(l if l > 0 else c, o, c)
        clean[tk] = {
            **row,
            "open": o, "high": h, "low": l, "close": c, "prev_close": pc if pc > 0 else c,
        }

    is_ev, ev_lbl = _is_major_event_day(date_str)
    status = "BLOCKED_ANOMALY" if blocked else ("WARN_SANITIZED" if warnings_list else "ALL_CLEAR")
    audit = {
        "status": status,
        "checked_tickers": len(ohlc or {}),
        "passed_tickers": len(clean),
        "blocked_count": len(blocked),
        "blocked": blocked[:5],
        "sanitized_count": len(warnings_list),
        "event_blackout": is_ev,
        "event_label": ev_lbl,
    }
    return clean, audit


def _init_sim(cap: float, date_str: str) -> Dict:
    return {
        "started_at": date_str,
        "last_date": "",
        "initial_capital": cap,
        "cash_jpy": cap,
        "peak_equity_jpy": cap,
        "realized_pnl_jpy": 0.0,
        "total_cost_jpy": 0.0,
        "total_turnover_jpy": 0.0,
        "trades_total": 0,
        "slip_bps_sum": 0.0,
        "slip_bps_count": 0,
        "limit_attempts": 0,
        "limit_hits": 0,
        "event_defer_days": 0,
        "positions": {},          # tk -> {"qty": int, "avg_cost": float}
        "pending_targets": None,  # 翌朝Open / 日中指値用の前日予約ターゲット
        "pending_ref": {},        # tk -> {"ref_close": float, "atr14": float}
        "idempotency_keys": [],
        "equity_curve": [],
        "last_note": "初回待機",
    }


def _calc_equity(sim: Dict, ohlc: Dict, usdjpy: float) -> float:
    eq = float(sim["cash_jpy"])
    for tk, pos in sim["positions"].items():
        q = float(pos["qty"])
        if q <= 0 or tk not in ohlc:
            continue
        eq += q * _unit_jpy(tk, float(ohlc[tk]["close"]), ohlc, usdjpy)
    return eq


def _execute_rebalance(
    sim: Dict,
    sleeve_key: str,
    policy_key: str,
    date_str: str,
    target_alloc: Dict[str, float],
    ohlc: Dict[str, Dict],
    usdjpy: float,
    vix: float,
    base_db: float,
    r04_emergency: bool,
    fill_mode: str,
    pending_ref: Dict[str, Dict] = None,
) -> Tuple[List[Dict], str]:
    """厳密1株丸め・冪等キー付でリバランスを実行し、約定ログと要約を返す"""
    eq_before = max(_calc_equity(sim, ohlc, usdjpy), 1.0)
    idem_set = set(sim.get("idempotency_keys", []))
    trades_out: List[Dict] = []

    # イベント回避ゲート (⑤): FOMC/日銀/NFP当日は通常リバランスを延期 (ただしR-04危機縮小売りは即時許可)
    is_ev, ev_lbl = _is_major_event_day(date_str)
    if policy_key == "event_gate" and is_ev and not r04_emergency and len(sim["positions"]) > 0:
        sim["event_defer_days"] = int(sim.get("event_defer_days", 0)) + 1
        return [], f"イベント延期({ev_lbl})"

    cand = sorted(set(target_alloc.keys()) | set(sim["positions"].keys()))
    # 売り→買いの順に処理してキャッシュを確保
    ordered = []
    for tk in cand:
        if tk not in ohlc:
            continue
        pos = sim["positions"].get(tk, {"qty": 0.0, "avg_cost": 0.0})
        cur_q = float(pos["qty"])
        cur_w = (cur_q * _unit_jpy(tk, float(ohlc[tk]["close"]), ohlc, usdjpy)) / eq_before
        tgt_w = float(target_alloc.get(tk, 0.0))
        ordered.append((tgt_w - cur_w, tk, cur_q, float(pos["avg_cost"]), cur_w, tgt_w))
    ordered.sort(key=lambda x: x[0])  # マイナス(売り)が先

    for dw_raw, tk, cur_q, cur_avg, cur_w, tgt_w in ordered:
        idem_key = f"{sleeve_key}:{policy_key}:{date_str}:{tk}"
        if idem_key in idem_set:
            continue

        row = ohlc[tk]
        ref_close = float((pending_ref or {}).get(tk, {}).get("ref_close", row["prev_close"]))
        ref_atr = float((pending_ref or {}).get(tk, {}).get("atr14", row["atr14"]))
        vol20 = float(row.get("vol20", 0.25))
        need_close_all = (cur_q > 0 and tgt_w < 1e-4)

        # ポリシー別のデッドバンド & 段階追従率
        eff_db = base_db
        alpha = 1.0
        if policy_key == "gp_partial":
            # ③ ボラ連動動的デッドバンド + 50%段階リバランス
            eff_db = base_db * max(0.75, min(2.20, vol20 / 0.25))
            alpha = 1.0 if len(sim["positions"]) == 0 else 0.50
        elif policy_key == "tax_aware" and dw_raw < 0 and cur_q > 0 and cur_avg > 0:
            # ⑥ 含み益 +3% 超のポジションは売りデッドバンドを2.2倍に広げて課税繰延
            unr_pct = (float(row["close"]) / cur_avg) - 1.0
            if unr_pct > 0.03 and not r04_emergency:
                eff_db = base_db * 2.20

        if not need_close_all and abs(dw_raw) < eff_db:
            continue
        if policy_key == "event_gate" and is_ev and r04_emergency and dw_raw > 0:
            # イベント日×危機時は縮小売りのみ通し、新規買いはブロック
            continue

        eff_tgt_w = cur_w + dw_raw * alpha if not need_close_all else 0.0
        side = "BUY" if eff_tgt_w > cur_w else "SELL"

        # 約定価格の決定 (執行方式の核心!)
        is_limit_hit = False
        if fill_mode == "NEXT_OPEN":
            fill_px = float(row["open"])
            bench_px = ref_close
        elif fill_mode == "ATR_LIMIT":
            sim["limit_attempts"] = int(sim.get("limit_attempts", 0)) + 1
            bench_px = ref_close
            if side == "BUY":
                lim_px = max(0.01, ref_close - 0.30 * ref_atr)
                if float(row["open"]) <= lim_px:
                    fill_px = float(row["open"])
                    is_limit_hit = True
                elif float(row["low"]) <= lim_px:
                    fill_px = lim_px
                    is_limit_hit = True
                else:
                    fill_px = float(row["close"])  # 引け補完
            else:
                lim_px = ref_close + 0.30 * ref_atr
                if float(row["open"]) >= lim_px:
                    fill_px = float(row["open"])
                    is_limit_hit = True
                elif float(row["high"]) >= lim_px:
                    fill_px = lim_px
                    is_limit_hit = True
                else:
                    fill_px = float(row["close"])
            if is_limit_hit:
                sim["limit_hits"] = int(sim.get("limit_hits", 0)) + 1
        else:
            fill_px = float(row["close"])
            bench_px = float(row["close"])

        unit_fill_jpy = _unit_jpy(tk, fill_px, ohlc, usdjpy)
        if unit_fill_jpy <= 0:
            continue

        tgt_qty = math.floor(max(0.0, (eq_before * eff_tgt_w) / unit_fill_jpy) + 1e-9)
        if side == "BUY":
            # 現金上限ガード
            max_buy = math.floor(max(0.0, sim["cash_jpy"] * 0.996) / unit_fill_jpy)
            dq = min(tgt_qty - cur_q, max_buy)
        else:
            dq = max(-cur_q, tgt_qty - cur_q)

        if abs(dq) < 1.0:
            continue

        notional_jpy = abs(dq) * unit_fill_jpy
        c_rate = _cost_rate(tk, ohlc, vix, is_limit_fill=is_limit_hit)
        cost_jpy = notional_jpy * c_rate

        realized_jpy = 0.0
        if dq > 0:
            new_q = cur_q + dq
            new_avg = ((cur_q * cur_avg) + (dq * fill_px)) / max(new_q, 1e-9)
            sim["positions"][tk] = {"qty": float(new_q), "avg_cost": round(new_avg, 4)}
            sim["cash_jpy"] -= (notional_jpy + cost_jpy)
        else:
            sell_abs = abs(dq)
            new_q = cur_q - sell_abs
            px_diff_jpy = _unit_jpy(tk, fill_px - cur_avg, ohlc, usdjpy)
            realized_jpy = sell_abs * px_diff_jpy - cost_jpy
            sim["realized_pnl_jpy"] += realized_jpy
            if new_q < 1.0:
                sim["positions"].pop(tk, None)
            else:
                sim["positions"][tk] = {"qty": float(new_q), "avg_cost": cur_avg}
            sim["cash_jpy"] += (notional_jpy - cost_jpy)

        # スリッページ (bps): 買いは基準より高ければ不利(+), 売りは安ければ不利(+)
        sgn = 1.0 if side == "BUY" else -1.0
        slip_bps = sgn * ((fill_px / max(bench_px, 1e-8)) - 1.0) * 10000.0 + (c_rate * 10000.0)
        sim["slip_bps_sum"] += slip_bps
        sim["slip_bps_count"] += 1
        sim["total_cost_jpy"] += cost_jpy
        sim["total_turnover_jpy"] += notional_jpy
        sim["trades_total"] += 1
        idem_set.add(idem_key)

        trades_out.append({
            "date": date_str, "sleeve": sleeve_key, "policy": policy_key,
            "ticker": tk, "side": side, "qty": int(abs(dq)),
            "bench_px": round(bench_px, 3), "fill_px": round(fill_px, 3),
            "slip_bps": round(slip_bps, 2), "cost_jpy": round(cost_jpy, 1),
            "limit_hit": int(is_limit_hit),
        })

    sim["idempotency_keys"] = sorted(idem_set)[-400:]
    note = f"約定 {len(trades_out)}件" if trades_out else "据置(DB内)"
    return trades_out, note


def run_execution_lab_step(payload: Dict, ohlc_raw: Dict[str, Dict]) -> Dict:
    """新V3.0シグナルに対して6執行ポリシーを同時ライブ検証し、結果サマリーを返す"""
    now_jst = datetime.now(JST).strftime("%Y-%m-%d %H:%M JST")
    us_date = str(payload.get("market_date", ""))
    jp_date = str((payload.get("stockml_v3") or {}).get("jp_data_date") or (payload.get("jp_short") or {}).get("data_date") or us_date)
    usdjpy = float(payload.get("macro", {}).get("usdjpy", 150.0))
    vix = float(payload.get("macro", {}).get("vix", 18.0))
    r04_w_us = float((payload.get("stockml_v3") or {}).get("r04_state", {}).get("w_r04_us", 1.0))
    r04_emergency = r04_w_us < 0.92

    ohlc, safety_audit = _run_safety_audit(ohlc_raw, us_date)
    if not ohlc:
        return {"safety_audit": safety_audit, "sleeves": {}}

    # 状態読込
    state: Dict[str, Any] = {"sleeves": {}}
    if EXEC_STATE_PATH.exists():
        try:
            state = json.loads(EXEC_STATE_PATH.read_text(encoding="utf-8"))
        except Exception:
            state = {"sleeves": {}}

    new_eq_rows: List[Dict] = []
    new_tr_rows: List[Dict] = []
    web_sleeves: Dict[str, Any] = {}

    for sl_key, sl_spec in SLEEVE_SPECS.items():
        strat = payload.get("strategies", {}).get(sl_key)
        if not strat or not strat.get("alloc"):
            continue
        tgt_alloc = {k: float(v) for k, v in strat["alloc"].items() if k in ohlc}
        if not tgt_alloc:
            continue

        cur_date = jp_date if sl_spec["calendar"] == "JP" else us_date
        cap = float(sl_spec["initial_capital"])
        base_db = float(sl_spec["base_db"])
        sl_state = state["sleeves"].setdefault(sl_key, {})

        policy_summaries = []
        base_ret_pct = 0.0

        for pol_key, pol_label, pol_desc in POLICY_SPECS:
            sim = sl_state.setdefault(pol_key, _init_sim(cap, cur_date))
            already_ran = (sim.get("last_date") == cur_date)

            if not already_ran:
                if pol_key in ("next_open", "atr_limit"):
                    # 翌朝Open / 日中指値: 前営業日に予約されたターゲットを本日の実OHLCで約定!
                    if sim.get("pending_targets"):
                        f_mode = "NEXT_OPEN" if pol_key == "next_open" else "ATR_LIMIT"
                        trs, note = _execute_rebalance(
                            sim, sl_key, pol_key, cur_date,
                            sim["pending_targets"], ohlc, usdjpy, vix, base_db, r04_emergency,
                            fill_mode=f_mode, pending_ref=sim.get("pending_ref", {}),
                        )
                        new_tr_rows.extend(trs)
                        sim["last_note"] = note
                    else:
                        sim["last_note"] = "初回シグナル予約済(翌営業日Open/指値約定)"
                    # 本日の終値シグナルを翌営業日用に予約保存
                    sim["pending_targets"] = dict(tgt_alloc)
                    sim["pending_ref"] = {
                        tk: {"ref_close": float(ohlc[tk]["close"]), "atr14": float(ohlc[tk]["atr14"])}
                        for tk in (set(tgt_alloc.keys()) | set(sim["positions"].keys())) if tk in ohlc
                    }
                else:
                    trs, note = _execute_rebalance(
                        sim, sl_key, pol_key, cur_date,
                        tgt_alloc, ohlc, usdjpy, vix, base_db, r04_emergency,
                        fill_mode="CLOSE",
                    )
                    new_tr_rows.extend(trs)
                    sim["last_note"] = note

                sim["last_date"] = cur_date

            eq_now = _calc_equity(sim, ohlc, usdjpy)
            est_tax = max(0.0, float(sim["realized_pnl_jpy"])) * 0.20315
            eq_after_tax = eq_now - est_tax
            sim["peak_equity_jpy"] = max(float(sim.get("peak_equity_jpy", eq_now)), eq_now)
            dd_pct = ((eq_now / max(sim["peak_equity_jpy"], 1.0)) - 1.0) * 100.0
            ret_pct = ((eq_now / cap) - 1.0) * 100.0
            after_tax_ret_pct = ((eq_after_tax / cap) - 1.0) * 100.0
            avg_slip = (sim["slip_bps_sum"] / sim["slip_bps_count"]) if sim["slip_bps_count"] > 0 else 0.0
            lim_rate = (sim["limit_hits"] / sim["limit_attempts"] * 100.0) if sim["limit_attempts"] > 0 else None
            turnover_pct = (sim["total_turnover_jpy"] / cap) * 100.0

            if pol_key == "close_base":
                base_ret_pct = after_tax_ret_pct

            curve = sim.get("equity_curve", [])
            pt = {"date": cur_date, "eq": round(eq_after_tax, 0)}
            if curve and curve[-1]["date"] == cur_date:
                curve[-1] = pt
            else:
                curve.append(pt)
                new_eq_rows.append({
                    "timestamp_jst": now_jst, "date": cur_date, "sleeve": sl_key, "policy": pol_key,
                    "equity_jpy": round(eq_now, 0), "after_tax_equity_jpy": round(eq_after_tax, 0),
                    "ret_pct": round(ret_pct, 2), "after_tax_ret_pct": round(after_tax_ret_pct, 2),
                    "dd_pct": round(dd_pct, 2), "avg_slip_bps": round(avg_slip, 2),
                    "cost_jpy": round(sim["total_cost_jpy"], 0), "est_tax_jpy": round(est_tax, 0),
                    "trades_total": sim["trades_total"], "turnover_pct": round(turnover_pct, 1),
                })
            sim["equity_curve"] = curve[-252:]

            policy_summaries.append({
                "policy": pol_key,
                "label": pol_label,
                "desc": pol_desc,
                "n_days": len(sim["equity_curve"]),
                "ret_pct": round(ret_pct, 2),
                "after_tax_ret_pct": round(after_tax_ret_pct, 2),
                "diff_vs_base_pct": round(after_tax_ret_pct - base_ret_pct, 2),
                "dd_pct": round(dd_pct, 2),
                "avg_slip_bps": round(avg_slip, 1),
                "limit_hit_rate_pct": round(lim_rate, 1) if lim_rate is not None else None,
                "trades_total": int(sim["trades_total"]),
                "turnover_pct": round(turnover_pct, 1),
                "cost_jpy": round(sim["total_cost_jpy"], 0),
                "est_tax_jpy": round(est_tax, 0),
                "event_defer_days": int(sim.get("event_defer_days", 0)),
                "last_note": sim.get("last_note", ""),
            })

        web_sleeves[sl_key] = {
            "label": sl_spec["label"],
            "date": cur_date,
            "policies": policy_summaries,
        }

    EXEC_STATE_PATH.write_text(json.dumps(state, ensure_ascii=False, indent=2), encoding="utf-8")
    if new_eq_rows:
        df_eq = pd.DataFrame(new_eq_rows)
        if EXEC_EQUITY_CSV.exists():
            pd.concat([pd.read_csv(EXEC_EQUITY_CSV), df_eq], ignore_index=True).to_csv(EXEC_EQUITY_CSV, index=False, encoding="utf-8-sig")
        else:
            df_eq.to_csv(EXEC_EQUITY_CSV, index=False, encoding="utf-8-sig")
    if new_tr_rows:
        df_tr = pd.DataFrame(new_tr_rows)
        if EXEC_TRADES_CSV.exists():
            pd.concat([pd.read_csv(EXEC_TRADES_CSV), df_tr], ignore_index=True).to_csv(EXEC_TRADES_CSV, index=False, encoding="utf-8-sig")
        else:
            df_tr.to_csv(EXEC_TRADES_CSV, index=False, encoding="utf-8-sig")

    print(f"[Execution Lab Updated] sleeves={len(web_sleeves)} | safety={safety_audit['status']} ({safety_audit['passed_tickers']}/{safety_audit['checked_tickers']})")
    return {
        "updated_at_jst": now_jst,
        "safety_audit": safety_audit,
        "sleeves": web_sleeves,
    }
