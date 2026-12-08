# ==============================================================================
# Crossandra 新V3.0 執行ラボ V2.0 (Stage 1 実証選抜版: 東証SRL + TCA Markout + 勝者6方式)
#   ※ シグナル(新V3.0 確定版)は完全固定し、Stage 1 (Colab 6年実データ) で実証された
#     執行方式・東証SRL実ADVインパクト・TCA Markout(+1D/+5D逆選択)を毎日ライブ計測!
#   6つの執行ポリシー:
#     1) close_base      : 基準 (終値成行・固定DB)
#     2) next_open       : ★Stage1王者 リアル翌朝Open成行 (SRL実測コスト込)
#     3) winhold_ma20    : ★Stage1勝者 X1_WinHold_MA20 (含み益+2%超&MA20上は売り繰延, MA20割れ即売)
#     4) skip_hot_night  : ★Stage1微勝 N4_SkipBuy_HotNight (米QQQ+2%超急騰の翌朝高値追い回避)
#     5) h11_strat_rebal : ★R2勝者 H11 Strategic Rebalancing (株60日下降中の株買い増し凍結)
#     6) atr_limit_ref   : 参考: 日中押し目指値 (±0.3ATR・Barzykin逆選択のライブ対照監視)
#   常時稼働 安全レイヤー (Production Safety Layer):
#     - 異常価格スパイク検知 (±25%超 / <=0価格ブロック)
#     - OHLC整合性チェック / 冪等性キー二重発注ガード
#     - Sato & Kanazawa (2025, PRL) 東証SRL (c=0.842, δ=0.5, Q*=1e-4) 実ADVインパクト＆キャパシティ監査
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
    ("close_base",      "① 基準: 終値成行(固定DB)",    "当日終値での理想約定ベースライン"),
    ("next_open",       "② ★翌朝Open成行(Stage1王者)", "大引けシグナルを翌営業日の実Openで100%即約定"),
    ("winhold_ma20",    "③ ★X1勝ち馬延長(MA20繰延)",   "含み益+2%超&MA20上は売りDB3倍で課税繰延,割れ即売"),
    ("skip_hot_night",  "④ N4米急騰翌朝回避",          "米国QQQ+2%超急騰の翌朝は高値追い新規買い回避"),
    ("h11_strat_rebal", "⑤ ★H11下降時買増凍結",        "株60日下降トレンド中の株買い増しリバランスを凍結"),
    ("atr_limit_ref",   "⑥ 参考: 押し目指値(±0.3ATR)", "Barzykin逆選択コスト(Markout)のライブ対照監視"),
]

EQUITY_LIKE_ETFS = {"SPY", "QQQ", "IWM", "EFA", "EEM", "EWJ", "EWH", "XLK", "XLF", "XLE", "XLV", "XLI", "XLP", "XLU", "VNQ", "DVY", "BRK-B"}


def _is_jp_stock(tk: str, ohlc: Dict) -> bool:
    if tk.endswith(".T"):
        return True
    return ohlc.get(tk, {}).get("currency") == "JPY"


def _unit_jpy(tk: str, px_quote: float, ohlc: Dict, usdjpy: float) -> float:
    return px_quote if _is_jp_stock(tk, ohlc) else px_quote * usdjpy


def tse_srl_cost_rate(notional_jpy: float, row: Dict, is_limit_fill: bool = False) -> float:
    """Sato & Kanazawa (2025, PRL) 平方根法則クロスオーバー (c=0.842, δ=0.5, Q*=1e-4)"""
    adv_jpy = max(float(row.get("adv20_jpy", 5.0e9)), 1.0e7)
    vol20_ann = float(row.get("vol20", 0.22))
    sigma_d = max(0.005, vol20_ann / math.sqrt(252.0))
    q = max(float(notional_jpy), 0.0) / adv_jpy
    c_srl, q_star = 0.842, 1.0e-4
    imp = c_srl * sigma_d * ((q_star ** -0.5) * q if q <= q_star else math.sqrt(q))
    half_spread = 0.00025 if is_limit_fill else (0.0005 if row.get("currency") == "JPY" else 0.0008)
    return half_spread + imp


def _compute_srl_capacity_audit(ohlc: Dict[str, Dict], alloc_jp5: Dict[str, float]) -> List[Dict]:
    """本日実ADV20から 300万/1,000万/3,000万/1億円 別の平均片道SRLインパクト(bps)を監査"""
    active = [(tk, float(w)) for tk, w in (alloc_jp5 or {}).items() if tk in ohlc and float(w) >= 0.008]
    if not active:
        return []
    out = []
    for lbl, cap_jpy in (("300万円", 3e6), ("1,000万円", 1e7), ("3,000万円", 3e7), ("1億円", 1e8)):
        w_sum, bps_sum = 0.0, 0.0
        for tk, w in active:
            cr = tse_srl_cost_rate(cap_jpy * w, ohlc[tk], is_limit_fill=False)
            bps_sum += w * cr * 1e4
            w_sum += w
        out.append({"capital": lbl, "oneway_srl_bps": round(bps_sum / max(w_sum, 1e-9), 2)})
    return out


def _run_safety_audit(ohlc: Dict[str, Dict], exec_signals: Dict) -> Tuple[Dict[str, Dict], Dict]:
    """執行安全レイヤー: 異常価格スパイク検知(±25%超) ＆ OHLC整合性監査"""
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
        clean[tk] = {**row, "open": o, "high": h, "low": l, "close": c, "prev_close": pc if pc > 0 else c}

    status = "BLOCKED_ANOMALY" if blocked else ("WARN_SANITIZED" if warnings_list else "ALL_CLEAR")
    audit = {
        "status": status,
        "checked_tickers": len(ohlc or {}),
        "passed_tickers": len(clean),
        "blocked_count": len(blocked),
        "blocked": blocked[:5],
        "sanitized_count": len(warnings_list),
        "us_hot_night": bool(exec_signals.get("us_hot_night", False)),
        "qqq_ret1d_pct": exec_signals.get("qqq_ret1d_pct", 0.0),
        "us_downtrend_60d": bool(exec_signals.get("us_downtrend_60d", False)),
        "spy_mom60_pct": exec_signals.get("spy_mom60_pct", 0.0),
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
        "rs_bps_sum": 0.0,
        "rs_bps_count": 0,
        "mo1d_sum": 0.0,
        "mo1d_count": 0,
        "mo5d_sum": 0.0,
        "mo5d_count": 0,
        "pending_markouts": [],   # [{"tk":..., "side":+1/-1, "fill_px":..., "age":0}]
        "limit_attempts": 0,
        "limit_hits": 0,
        "positions": {},
        "pending_targets": None,
        "pending_ref": {},
        "idempotency_keys": [],
        "equity_curve": [],
        "last_note": "初回待機",
    }


def _update_markouts(sim: Dict, ohlc: Dict[str, Dict]) -> None:
    """過去の約定に対して +1営業日 / +5営業日 の TCA Markout (順行+/逆選択-) を自動精算"""
    still_open = []
    for pm in sim.get("pending_markouts", []):
        pm["age"] = int(pm.get("age", 0)) + 1
        tk = pm["tk"]
        if tk in ohlc and float(ohlc[tk]["close"]) > 0 and float(pm["fill_px"]) > 0:
            c_now = float(ohlc[tk]["close"])
            mo_bps = float(pm["side"]) * ((c_now / float(pm["fill_px"])) - 1.0) * 1e4
            if pm["age"] == 1:
                sim["mo1d_sum"] = float(sim.get("mo1d_sum", 0.0)) + mo_bps
                sim["mo1d_count"] = int(sim.get("mo1d_count", 0)) + 1
            elif pm["age"] == 5:
                sim["mo5d_sum"] = float(sim.get("mo5d_sum", 0.0)) + mo_bps
                sim["mo5d_count"] = int(sim.get("mo5d_count", 0)) + 1
        if pm["age"] < 5:
            still_open.append(pm)
    sim["pending_markouts"] = still_open[-300:]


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
    base_db: float,
    exec_signals: Dict,
    fill_mode: str,
    pending_ref: Dict[str, Dict] = None,
) -> Tuple[List[Dict], str]:
    eq_before = max(_calc_equity(sim, ohlc, usdjpy), 1.0)
    idem_set = set(sim.get("idempotency_keys", []))
    trades_out: List[Dict] = []

    us_hot_night = bool(exec_signals.get("us_hot_night", False))
    us_downtrend = bool(exec_signals.get("us_downtrend_60d", False))

    cand = sorted(set(target_alloc.keys()) | set(sim["positions"].keys()))
    ordered = []
    for tk in cand:
        if tk not in ohlc:
            continue
        pos = sim["positions"].get(tk, {"qty": 0.0, "avg_cost": 0.0})
        cur_q = float(pos["qty"])
        cur_w = (cur_q * _unit_jpy(tk, float(ohlc[tk]["close"]), ohlc, usdjpy)) / eq_before
        tgt_w = float(target_alloc.get(tk, 0.0))
        ordered.append((tgt_w - cur_w, tk, cur_q, float(pos["avg_cost"]), cur_w, tgt_w))
    ordered.sort(key=lambda x: x[0])  # Sell-First キャッシュ制約遵守

    for dw_raw, tk, cur_q, cur_avg, cur_w, tgt_w in ordered:
        idem_key = f"{sleeve_key}:{policy_key}:{date_str}:{tk}"
        if idem_key in idem_set:
            continue

        row = ohlc[tk]
        ref_close = float((pending_ref or {}).get(tk, {}).get("ref_close", row["prev_close"]))
        ref_atr = float((pending_ref or {}).get(tk, {}).get("atr14", row["atr14"]))
        ref_ma20 = float((pending_ref or {}).get(tk, {}).get("ma20", row.get("ma20", ref_close)))
        need_close_all = (cur_q > 0 and tgt_w < 1e-4)
        eff_db = base_db

        # ③ X1_WinHold_MA20: 含み益+2%超かつMA20上(上昇継続中)の銘柄だけ売りDBを3倍へ繰延、MA20割れは即売り!
        if policy_key == "winhold_ma20" and dw_raw < 0 and cur_q > 0 and cur_avg > 0:
            unr = (ref_close / cur_avg) - 1.0
            if unr > 0.02 and ref_close > ref_ma20:
                need_close_all = False
                eff_db = base_db * 3.0

        # ④ N4_SkipBuy_HotNight: 米国QQQ+2%超急騰の翌朝は高値追い新規買いのみ見送り
        if policy_key == "skip_hot_night" and us_hot_night and dw_raw > 0:
            continue

        # ⑤ H11 Strategic Rebalancing: 株60日下降トレンド中は株・ETFの買い増しリバランスを凍結
        if policy_key == "h11_strat_rebal" and us_downtrend and dw_raw > 0 and (tk in EQUITY_LIKE_ETFS or _is_jp_stock(tk, ohlc)) and len(sim["positions"]) > 0:
            continue

        if not need_close_all and abs(dw_raw) < eff_db:
            continue

        eff_tgt_w = 0.0 if need_close_all else tgt_w
        side = "BUY" if eff_tgt_w > cur_w else "SELL"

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
                    fill_px, is_limit_hit = float(row["open"]), True
                elif float(row["low"]) <= lim_px:
                    fill_px, is_limit_hit = lim_px, True
                else:
                    fill_px = float(row["close"])
            else:
                lim_px = ref_close + 0.30 * ref_atr
                if float(row["open"]) >= lim_px:
                    fill_px, is_limit_hit = float(row["open"]), True
                elif float(row["high"]) >= lim_px:
                    fill_px, is_limit_hit = lim_px, True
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
            max_buy = math.floor(max(0.0, sim["cash_jpy"] * 0.996) / unit_fill_jpy)
            dq = min(tgt_qty - cur_q, max_buy)
        else:
            dq = max(-cur_q, tgt_qty - cur_q)
        if abs(dq) < 1.0:
            continue

        notional_jpy = abs(dq) * unit_fill_jpy
        c_rate = tse_srl_cost_rate(notional_jpy, row, is_limit_fill=is_limit_hit)
        cost_jpy = notional_jpy * c_rate

        if dq > 0:
            new_q = cur_q + dq
            new_avg = ((cur_q * cur_avg) + (dq * fill_px)) / max(new_q, 1e-9)
            sim["positions"][tk] = {"qty": float(new_q), "avg_cost": round(new_avg, 4)}
            sim["cash_jpy"] -= (notional_jpy + cost_jpy)
        else:
            sell_abs = abs(dq)
            new_q = cur_q - sell_abs
            px_diff_jpy = _unit_jpy(tk, fill_px - cur_avg, ohlc, usdjpy)
            sim["realized_pnl_jpy"] += sell_abs * px_diff_jpy - cost_jpy
            if new_q < 1.0:
                sim["positions"].pop(tk, None)
            else:
                sim["positions"][tk] = {"qty": float(new_q), "avg_cost": cur_avg}
            sim["cash_jpy"] += (notional_jpy - cost_jpy)

        # Realized Spread (+なら基準終値より有利約定) & Markout追跡登録
        sgn = 1.0 if side == "BUY" else -1.0
        rs_bps = sgn * ((bench_px / max(fill_px, 1e-8)) - 1.0) * 1e4
        sim["rs_bps_sum"] = float(sim.get("rs_bps_sum", 0.0)) + rs_bps
        sim["rs_bps_count"] = int(sim.get("rs_bps_count", 0)) + 1
        sim.setdefault("pending_markouts", []).append({"tk": tk, "side": sgn, "fill_px": fill_px, "age": 0})

        sim["total_cost_jpy"] += cost_jpy
        sim["total_turnover_jpy"] += notional_jpy
        sim["trades_total"] += 1
        idem_set.add(idem_key)

        trades_out.append({
            "date": date_str, "sleeve": sleeve_key, "policy": policy_key,
            "ticker": tk, "side": side, "qty": int(abs(dq)),
            "bench_px": round(bench_px, 3), "fill_px": round(fill_px, 3),
            "rs_bps": round(rs_bps, 2), "srl_cost_bps": round(c_rate * 1e4, 2),
            "cost_jpy": round(cost_jpy, 1), "limit_hit": int(is_limit_hit),
        })

    sim["idempotency_keys"] = sorted(idem_set)[-400:]
    note = f"約定 {len(trades_out)}件" if trades_out else "据置(DB内)"
    return trades_out, note


def run_execution_lab_step(payload: Dict, ohlc_raw: Dict[str, Dict]) -> Dict:
    now_jst = datetime.now(JST).strftime("%Y-%m-%d %H:%M JST")
    us_date = str(payload.get("market_date", ""))
    sm_v3 = payload.get("stockml_v3") or {}
    jp_date = str(sm_v3.get("jp_data_date") or (payload.get("jp_short") or {}).get("data_date") or us_date)
    usdjpy = float(payload.get("macro", {}).get("usdjpy", 150.0))
    exec_signals = sm_v3.get("exec_signals", {})

    ohlc, safety_audit = _run_safety_audit(ohlc_raw, exec_signals)
    if not ohlc:
        return {"safety_audit": safety_audit, "srl_capacity": [], "sleeves": {}}

    srl_capacity = _compute_srl_capacity_audit(ohlc, sm_v3.get("jp_net_weights", {}))

    state: Dict[str, Any] = {"version": "v2", "sleeves": {}}
    if EXEC_STATE_PATH.exists():
        try:
            loaded = json.loads(EXEC_STATE_PATH.read_text(encoding="utf-8"))
            if loaded.get("version") == "v2":
                state = loaded
        except Exception:
            pass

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
                _update_markouts(sim, ohlc)
                if pol_key == "close_base":
                    trs, note = _execute_rebalance(
                        sim, sl_key, pol_key, cur_date, tgt_alloc, ohlc, usdjpy, base_db, exec_signals, fill_mode="CLOSE"
                    )
                    new_tr_rows.extend(trs)
                    sim["last_note"] = note
                else:
                    # 実戦準拠: 前営業日の終値シグナルを本日の実Open (またはATR指値) で約定!
                    if sim.get("pending_targets"):
                        f_mode = "ATR_LIMIT" if pol_key == "atr_limit_ref" else "NEXT_OPEN"
                        trs, note = _execute_rebalance(
                            sim, sl_key, pol_key, cur_date,
                            sim["pending_targets"], ohlc, usdjpy, base_db, exec_signals,
                            fill_mode=f_mode, pending_ref=sim.get("pending_ref", {}),
                        )
                        new_tr_rows.extend(trs)
                        sim["last_note"] = note
                    else:
                        sim["last_note"] = "初回予約済(翌朝Open約定)"
                    sim["pending_targets"] = dict(tgt_alloc)
                    sim["pending_ref"] = {
                        tk: {
                            "ref_close": float(ohlc[tk]["close"]),
                            "atr14": float(ohlc[tk]["atr14"]),
                            "ma20": float(ohlc[tk].get("ma20", ohlc[tk]["close"])),
                        }
                        for tk in (set(tgt_alloc.keys()) | set(sim["positions"].keys())) if tk in ohlc
                    }
                sim["last_date"] = cur_date

            eq_now = _calc_equity(sim, ohlc, usdjpy)
            est_tax = max(0.0, float(sim["realized_pnl_jpy"])) * 0.20315
            eq_after_tax = eq_now - est_tax
            sim["peak_equity_jpy"] = max(float(sim.get("peak_equity_jpy", eq_now)), eq_now)
            dd_pct = ((eq_now / max(sim["peak_equity_jpy"], 1.0)) - 1.0) * 100.0
            ret_pct = ((eq_now / cap) - 1.0) * 100.0
            after_tax_ret_pct = ((eq_after_tax / cap) - 1.0) * 100.0
            avg_rs = (sim["rs_bps_sum"] / sim["rs_bps_count"]) if sim["rs_bps_count"] > 0 else 0.0
            mo1 = (sim["mo1d_sum"] / sim["mo1d_count"]) if sim["mo1d_count"] > 0 else None
            mo5 = (sim["mo5d_sum"] / sim["mo5d_count"]) if sim["mo5d_count"] > 0 else None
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
                    "dd_pct": round(dd_pct, 2), "avg_rs_bps": round(avg_rs, 2),
                    "mo1d_bps": round(mo1, 2) if mo1 is not None else "",
                    "mo5d_bps": round(mo5, 2) if mo5 is not None else "",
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
                "avg_rs_bps": round(avg_rs, 1),
                "mo1d_bps": round(mo1, 1) if mo1 is not None else None,
                "mo5d_bps": round(mo5, 1) if mo5 is not None else None,
                "limit_hit_rate_pct": round(lim_rate, 1) if lim_rate is not None else None,
                "trades_total": int(sim["trades_total"]),
                "turnover_pct": round(turnover_pct, 1),
                "cost_jpy": round(sim["total_cost_jpy"], 0),
                "est_tax_jpy": round(est_tax, 0),
                "last_note": sim.get("last_note", ""),
            })

        web_sleeves[sl_key] = {"label": sl_spec["label"], "date": cur_date, "policies": policy_summaries}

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

    print(f"[Execution Lab V2 Updated] sleeves={len(web_sleeves)} | safety={safety_audit['status']} | SRL_3M={srl_capacity[0]['oneway_srl_bps'] if srl_capacity else '--'}bp")
    return {
        "version": "V2.0_Stage1_SRL_Markout",
        "updated_at_jst": now_jst,
        "safety_audit": safety_audit,
        "srl_capacity": srl_capacity,
        "sleeves": web_sleeves,
    }
