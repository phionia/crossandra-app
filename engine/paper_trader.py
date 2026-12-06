# ==============================================================================
# Crossandra 自動ペーパートレード V2 (モデル構造最適化・スマート執行エンジン)
#   - 各エンジンの本来の周期・制約に完全最適化:
#       * FX (USD/JPY, EUR/USD): 日次執行 (デッドバンド ±4%) + BIS最新金利差スワップ
#       * 暗号資産 4H (BTC/ETH/SOL): 日次即時執行 (撤退/突破即応・デッドバンド ±6%)
#       * 株式コア / CTA_NE6_VT12 / 14本HRP: 平常時は週1回(週初)のみ執行し回転コスト削減
#       * 緊急割り込み執行: 4軸物理装甲(<0.85) / MOT(<0.90) / QQQ MA200切替時は平日でも即縮小
#       * 14本HRP為替ヘッジ保険: H2/H7/H10相当の USD/JPY 売ヘッジを自動建玉
#       * ガバナンス規律内蔵: DD -25% 警告 / DD -38% で自動で全エクスポージャー50%強制縮小
#       * 税制トラッキング: 特定口座(20.315%)と仮想通貨(雑所得)を分離して税引後資産も算出
# ==============================================================================

from __future__ import annotations

import json
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Dict, List, Tuple

import pandas as pd

ROOT_DIR = Path(__file__).resolve().parent.parent
DATA_DIR = ROOT_DIR / "data"
DATA_DIR.mkdir(parents=True, exist_ok=True)

PAPER_STATE_PATH = DATA_DIR / "paper_portfolio.json"
PAPER_TRADES_CSV = DATA_DIR / "paper_trades.csv"
PAPER_EQUITY_CSV = DATA_DIR / "paper_equity.csv"

JST = timezone(timedelta(hours=9))

BOT_SPECS = {
    "v3_grand_master": {
        "label": "V3.0 グランドマスター",
        "initial_capital": 3_000_000.0,
        "etf_deadband": 0.03,
        "fx_deadband": 0.04,
        "crypto_deadband": 0.06,
        "apply_hrp_fx_hedge": False,
    },
    "v3_hrp14_small": {
        "label": "V3.0 14本因果HRP",
        "initial_capital": 2_000_000.0,
        "etf_deadband": 0.02,   # sunday_live_dashboard.py 仕様準拠 (±2%)
        "fx_deadband": 0.02,
        "crypto_deadband": 0.06,
        "apply_hrp_fx_hedge": True,  # H2/H7/H10 為替ヘッジ保険を USD/JPY 売で自動実行
    },
    "boost_blend": {
        "label": "Boost V1 (種銭10万)",
        "initial_capital": 100_000.0,
        "etf_deadband": 0.05,
        "fx_deadband": 0.05,
        "crypto_deadband": 0.06,
        "apply_hrp_fx_hedge": False,
        "daily_stock_exec": False,
    },
    "jp_short_term": {
        "label": "日本株 短期スイング(300万)",
        "initial_capital": 3_000_000.0,
        "etf_deadband": 0.015,   # 02_JP_Short_Term_Dashboard 仕様準拠 (±1.5%)
        "fx_deadband": 0.04,
        "crypto_deadband": 0.06,
        "apply_hrp_fx_hedge": False,
        "daily_stock_exec": True,  # 3-5日短期スイングのため毎営業日執行
    },
}


def _is_fx(asset: str) -> bool:
    return asset in ("USD/JPY", "EUR/USD")


def _is_crypto(asset: str) -> bool:
    return asset in ("BTC", "ETH", "SOL")


def _is_jpy_stock(asset: str, prices: Dict = None) -> bool:
    if asset.endswith(".T"):
        return True
    if prices and prices.get(asset, {}).get("currency") == "JPY":
        return True
    return False


def _cost_rate(asset: str, vix: float) -> float:
    """現実的な片道コスト率 (スプレッド+手数料+VIX連動スリッページ)"""
    vix_mult = 1.0 + max(0.0, (vix - 20.0) / 15.0)
    if _is_fx(asset):
        return 0.0002 * vix_mult
    if _is_jpy_stock(asset):
        return 0.0010 * vix_mult  # 日本株: 片道10bps (SBI/楽天無料+スリッページ)
    if _is_crypto(asset):
        return 0.0015 * vix_mult
    return 0.0015 * vix_mult


def _position_pnl_jpy(asset: str, qty: float, avg_cost_quote: float, prices: Dict, usdjpy: float) -> float:
    if abs(qty) < 1e-8 or avg_cost_quote <= 0 or asset not in prices:
        return 0.0
    cur_quote = float(prices[asset]["usd"])
    if asset == "USD/JPY":
        return qty * 10000.0 * (cur_quote - avg_cost_quote)
    if asset == "EUR/USD":
        return qty * 10000.0 * (cur_quote - avg_cost_quote) * usdjpy
    if _is_jpy_stock(asset, prices):
        return qty * (cur_quote - avg_cost_quote)
    return qty * (cur_quote - avg_cost_quote) * usdjpy


def _init_account(bot_key: str, spec: Dict, spy_jpy_now: float, today_str: str) -> Dict:
    cap = float(spec["initial_capital"])
    return {
        "bot_key": bot_key,
        "label": spec["label"],
        "started_at": today_str,
        "last_date": "",
        "last_weekly_rebal_week": "",
        "last_us3x_on": None,
        "initial_capital": cap,
        "cash_jpy": cap,
        "realized_pnl_jpy": 0.0,
        "realized_tokutei_jpy": 0.0,
        "realized_crypto_jpy": 0.0,
        "total_cost_jpy": 0.0,
        "total_swap_jpy": 0.0,
        "peak_equity_jpy": cap,
        "bench_spy_init_jpy": spy_jpy_now,
        "last_exec_summary": "初回待機",
        "governance_status": "NORMAL",
        "positions": {},
        "equity_curve": [],
        "recent_trades": [],
    }


def load_paper_state(spy_jpy_now: float, today_str: str) -> Dict:
    state = {}
    if PAPER_STATE_PATH.exists():
        try:
            state = json.loads(PAPER_STATE_PATH.read_text(encoding="utf-8"))
        except Exception:
            state = {}
    accounts = state.setdefault("accounts", {})
    for k, spec in BOT_SPECS.items():
        if k not in accounts:
            accounts[k] = _init_account(k, spec, spy_jpy_now, today_str)
        else:
            # 既存口座へV2新フィールドを後方互換マージ
            acct = accounts[k]
            acct.setdefault("last_weekly_rebal_week", "")
            acct.setdefault("last_us3x_on", None)
            acct.setdefault("realized_tokutei_jpy", float(acct.get("realized_pnl_jpy", 0.0)))
            acct.setdefault("realized_crypto_jpy", 0.0)
            acct.setdefault("last_exec_summary", "稼働中")
            acct.setdefault("governance_status", "NORMAL")
    return state


def _calc_account_equity(acct: Dict, prices: Dict, usdjpy: float) -> Tuple[float, float, float]:
    spot_val = 0.0
    unr_pnl = 0.0
    fx_unr = 0.0
    for asset, pos in acct["positions"].items():
        qty = float(pos["qty"])
        if abs(qty) < 1e-8 or asset not in prices:
            continue
        unit_yen = float(prices[asset]["jpy_unit"])
        pnl = _position_pnl_jpy(asset, qty, float(pos["avg_cost"]), prices, usdjpy)
        unr_pnl += pnl
        if _is_fx(asset):
            fx_unr += pnl
        else:
            spot_val += qty * unit_yen
    equity = float(acct["cash_jpy"]) + spot_val + fx_unr
    return equity, spot_val, unr_pnl


def _append_csv_rows(path: Path, rows: List[Dict]):
    if not rows:
        return
    new_df = pd.DataFrame(rows)
    if path.exists():
        old_df = pd.read_csv(path)
        out_df = pd.concat([old_df, new_df], ignore_index=True)
    else:
        out_df = new_df
    out_df.to_csv(path, index=False, encoding="utf-8-sig")


def run_paper_trading_step(payload: Dict) -> Dict:
    """モデル構造最適化済みのスマート自動売買ステップ"""
    now_jst = datetime.now(JST).strftime("%Y-%m-%d %H:%M JST")
    mkt_date = str(payload["market_date"])
    dt_obj = datetime.strptime(mkt_date, "%Y-%m-%d")
    iso_year, iso_week, _ = dt_obj.isocalendar()
    cur_week_key = f"{iso_year}-W{iso_week:02d}"

    prices = payload["prices"]
    macro = payload["macro"]
    usdjpy = float(macro["usdjpy"])
    vix = float(macro.get("vix", 18.0))
    irx = float(macro.get("irx", 4.0)) / 100.0
    us3x_on = bool(macro.get("us3x_on", True))
    mm = payload.get("model_meta", {})
    jp_rate = float(mm.get("jp_policy_rate", 1.25)) / 100.0
    eu_rate = float(mm.get("eu_policy_rate", 2.50)) / 100.0
    spy_jpy_now = float(prices["SPY"]["jpy_unit"]) if "SPY" in prices else 1.0

    v3 = payload.get("v3", {})
    arm = v3.get("armors", {})
    w_us_final = float(arm.get("w_us_final", 1.0))
    w_mot = float(arm.get("w_mot", 1.0))
    hrp_hedge_frac = float(v3.get("hrp14", {}).get("usd_hedge_frac", 0.0))
    armor_emergency = (w_us_final < 0.85) or (w_mot < 0.90)

    state = load_paper_state(spy_jpy_now, mkt_date)
    all_new_trades_csv = []
    all_new_equity_csv = []
    summary_for_web = {}

    for bot_key, spec in BOT_SPECS.items():
        if bot_key not in payload.get("strategies", {}):
            continue
        acct = state["accounts"][bot_key]
        already_ran_today = (acct.get("last_date") == mkt_date)
        is_first_build = (len(acct.get("positions", {})) == 0 and not acct.get("last_date"))
        is_weekly_window = (acct.get("last_weekly_rebal_week") != cur_week_key)
        us3x_switched = (acct.get("last_us3x_on") is not None and acct.get("last_us3x_on") != us3x_on)

        # 1. FX日次スワップ金利の計上
        if not already_ran_today and acct.get("last_date"):
            try:
                d_prev = datetime.strptime(acct["last_date"], "%Y-%m-%d")
                day_delta = max(1, min((dt_obj - d_prev).days, 7))
            except Exception:
                day_delta = 1
            for fx_a, rate_diff in (("USD/JPY", irx - jp_rate), ("EUR/USD", eu_rate - irx)):
                pos = acct["positions"].get(fx_a)
                if pos and abs(float(pos["qty"])) > 1e-6 and fx_a in prices:
                    notional_jpy = float(pos["qty"]) * float(prices[fx_a]["jpy_unit"])
                    swap_jpy = notional_jpy * (rate_diff / 365.0) * day_delta - abs(notional_jpy) * (0.002 / 365.0) * day_delta
                    acct["cash_jpy"] += swap_jpy
                    acct["total_swap_jpy"] += swap_jpy

        # 2. 事前ガバナンス DD サーキットブレーカー判定
        eq_before, _, _ = _calc_account_equity(acct, prices, usdjpy)
        peak_before = max(float(acct.get("peak_equity_jpy", eq_before)), eq_before)
        dd_before = ((eq_before / max(peak_before, 1.0)) - 1.0) * 100.0
        dd_breaker_scale = 1.0
        if dd_before <= -38.0:
            dd_breaker_scale = 0.50
            acct["governance_status"] = "BREAKER_50%"
        elif dd_before <= -25.0:
            acct["governance_status"] = "WARN_DD25"
        else:
            acct["governance_status"] = "NORMAL"

        # 目標ウェイト構築 (+ 14本HRP為替ヘッジ自動追加 + DD-38%ブレーカー適用)
        raw_alloc = dict(payload["strategies"][bot_key]["alloc"])
        if spec.get("apply_hrp_fx_hedge") and hrp_hedge_frac > 0.01:
            # H2/H7/H10相当の円高保険として USD/JPY 売りヘッジをネッティング合成
            raw_alloc["USD/JPY"] = round(float(raw_alloc.get("USD/JPY", 0.0)) - hrp_hedge_frac * w_mot, 4)
        tgt_alloc = {k: round(float(v) * dd_breaker_scale, 4) for k, v in raw_alloc.items()}

        bot_trades_today = []
        skipped_reasons = set()

        if not already_ran_today:
            cand_assets = set(tgt_alloc.keys()) | set(acct["positions"].keys())
            did_weekly_etf = False

            for asset in sorted(cand_assets):
                if asset not in prices:
                    continue
                unit_yen = float(prices[asset]["jpy_unit"])
                quote_px = float(prices[asset]["usd"])
                pos = acct["positions"].get(asset, {"qty": 0.0, "avg_cost": 0.0})
                cur_qty = float(pos["qty"])
                cur_avg = float(pos["avg_cost"])
                cur_w = (cur_qty * unit_yen) / max(eq_before, 1.0)
                tgt_w = float(tgt_alloc.get(asset, 0.0))
                need_close_all = (abs(cur_qty) > 1e-6 and abs(tgt_w) < 1e-4)

                # ★ モデル構造別の最適執行ゲート判定
                exec_reason = ""
                if is_first_build:
                    exec_reason = "初回ポートフォリオ構築"
                elif dd_breaker_scale < 1.0 and abs(tgt_w) < abs(cur_w):
                    exec_reason = "🚨DD-38%サーキットブレーカー(50%縮小)"
                elif _is_fx(asset):
                    if not need_close_all and abs(tgt_w - cur_w) < spec["fx_deadband"]:
                        skipped_reasons.add("FXデッドバンド内")
                        continue
                    exec_reason = "日次FX V3.0/ヘッジ調整"
                elif _is_crypto(asset):
                    if not need_close_all and abs(tgt_w - cur_w) < spec["crypto_deadband"]:
                        skipped_reasons.add("暗号4Hデッドバンド内")
                        continue
                    exec_reason = "暗号4Hシグナル即時執行"
                elif spec.get("daily_stock_exec"):
                    # 日本株短期スイング(3-5日): 毎営業日±1.5%デッドバンドで即時執行
                    if not need_close_all and abs(tgt_w - cur_w) < spec["etf_deadband"]:
                        skipped_reasons.add("短期スイングDB±1.5%内")
                        continue
                    exec_reason = "日本株短期スイング日次執行"
                else:
                    # 株式・ETF・CTA・14本HRP: 平常時は週1回(週初)のみ執行 / 緊急装甲やMA200切替時は即時割り込み!
                    if bot_key == "boost_blend" and us3x_switched and asset in ("TQQQ", "UPRO", "SHY"):
                        exec_reason = f"🚨QQQ MA200スイッチ({'ON' if us3x_on else '避難'})"
                    elif armor_emergency and abs(tgt_w) < abs(cur_w) - 0.02:
                        exec_reason = f"🚨緊急装甲ブレーキ(4軸{w_us_final:.2f}/MOT{w_mot:.2f})"
                    elif is_weekly_window:
                        if not need_close_all and abs(tgt_w - cur_w) < spec["etf_deadband"]:
                            skipped_reasons.add("週次デッドバンド内")
                            continue
                        exec_reason = f"週次最適リバランス({cur_week_key})"
                        did_weekly_etf = True
                    else:
                        skipped_reasons.add("ETF週次待機(回転コスト節約)")
                        continue

                tgt_qty = 0.0 if need_close_all else (tgt_w * eq_before) / max(unit_yen, 1e-6)
                diff_qty = tgt_qty - cur_qty
                if abs(diff_qty * unit_yen) < 100.0:
                    continue

                side = "BUY" if diff_qty > 0 else "SELL"
                c_rate = _cost_rate(asset, vix)
                exec_quote = quote_px * (1.0 + c_rate) if side == "BUY" else quote_px * (1.0 - c_rate)
                trade_notional_jpy = abs(diff_qty) * unit_yen
                cost_jpy = trade_notional_jpy * c_rate

                realized_jpy = 0.0
                next_qty = cur_qty + diff_qty
                if cur_qty != 0.0 and (cur_qty * diff_qty < 0.0):
                    closed_abs = min(abs(cur_qty), abs(diff_qty))
                    sgn = 1.0 if cur_qty > 0 else -1.0
                    if asset == "USD/JPY":
                        realized_jpy = sgn * closed_abs * 10000.0 * (exec_quote - cur_avg)
                    elif asset == "EUR/USD":
                        realized_jpy = sgn * closed_abs * 10000.0 * (exec_quote - cur_avg) * usdjpy
                    elif _is_jpy_stock(asset, prices):
                        realized_jpy = sgn * closed_abs * (exec_quote - cur_avg)
                    else:
                        realized_jpy = sgn * closed_abs * (exec_quote - cur_avg) * usdjpy

                if _is_fx(asset):
                    acct["cash_jpy"] += realized_jpy
                else:
                    if side == "BUY":
                        acct["cash_jpy"] -= (trade_notional_jpy + cost_jpy)
                    else:
                        acct["cash_jpy"] += (trade_notional_jpy - cost_jpy)

                if abs(next_qty) < 1e-7:
                    acct["positions"].pop(asset, None)
                elif cur_qty == 0.0 or (cur_qty * diff_qty > 0.0):
                    new_avg = ((abs(cur_qty) * cur_avg) + (abs(diff_qty) * exec_quote)) / (abs(cur_qty) + abs(diff_qty))
                    acct["positions"][asset] = {"qty": round(next_qty, 6), "avg_cost": round(new_avg, 5)}
                elif (cur_qty > 0 and next_qty > 0) or (cur_qty < 0 and next_qty < 0):
                    acct["positions"][asset] = {"qty": round(next_qty, 6), "avg_cost": round(cur_avg, 5)}
                else:
                    acct["positions"][asset] = {"qty": round(next_qty, 6), "avg_cost": round(exec_quote, 5)}

                acct["realized_pnl_jpy"] += realized_jpy
                if _is_crypto(asset):
                    acct["realized_crypto_jpy"] += realized_jpy
                else:
                    acct["realized_tokutei_jpy"] += realized_jpy
                acct["total_cost_jpy"] += cost_jpy

                tr_rec = {
                    "timestamp_jst": now_jst,
                    "date": mkt_date,
                    "bot_key": bot_key,
                    "asset": asset,
                    "side": side,
                    "qty": round(abs(diff_qty), 5),
                    "unit": prices[asset]["unit"],
                    "exec_price": round(exec_quote, 4),
                    "notional_jpy": round(trade_notional_jpy, 0),
                    "cost_jpy": round(cost_jpy, 0),
                    "realized_pnl_jpy": round(realized_jpy, 0),
                    "reason": exec_reason,
                }
                bot_trades_today.append(tr_rec)
                all_new_trades_csv.append(tr_rec)

            if is_first_build or is_weekly_window or did_weekly_etf:
                acct["last_weekly_rebal_week"] = cur_week_key
            acct["last_us3x_on"] = us3x_on
            acct["recent_trades"] = (bot_trades_today + acct.get("recent_trades", []))[:40]
            acct["last_date"] = mkt_date
            if bot_trades_today:
                reasons_u = list(dict.fromkeys(t["reason"] for t in bot_trades_today))
                acct["last_exec_summary"] = f"約定 {len(bot_trades_today)}件 ({' / '.join(reasons_u[:2])})"
            else:
                acct["last_exec_summary"] = f"据置 ({'・'.join(sorted(skipped_reasons)) or '調整不要'})"

        # 3. 最終時価評価・税引後概算・ドローダウン・ベンチマーク計算
        eq_now, _, unr_pnl = _calc_account_equity(acct, prices, usdjpy)
        est_tax_jpy = max(0.0, float(acct.get("realized_tokutei_jpy", 0.0))) * 0.20315
        eq_after_tax = eq_now - est_tax_jpy

        acct["peak_equity_jpy"] = max(float(acct.get("peak_equity_jpy", eq_now)), eq_now)
        dd_pct = ((eq_now / max(acct["peak_equity_jpy"], 1.0)) - 1.0) * 100.0
        ret_pct = ((eq_now / max(acct["initial_capital"], 1.0)) - 1.0) * 100.0
        bench_init = float(acct.get("bench_spy_init_jpy", spy_jpy_now))
        bench_eq = acct["initial_capital"] * (spy_jpy_now / max(bench_init, 1e-6))
        bench_ret_pct = ((bench_eq / max(acct["initial_capital"], 1.0)) - 1.0) * 100.0

        curve = acct.get("equity_curve", [])
        pt = {"date": mkt_date, "equity": round(eq_now, 0), "bench": round(bench_eq, 0), "dd_pct": round(dd_pct, 2)}
        if curve and curve[-1]["date"] == mkt_date:
            curve[-1] = pt
        else:
            curve.append(pt)
            all_new_equity_csv.append({
                "timestamp_jst": now_jst, "date": mkt_date, "bot_key": bot_key,
                "equity_jpy": round(eq_now, 0), "equity_after_tax_jpy": round(eq_after_tax, 0),
                "ret_pct": round(ret_pct, 2), "dd_pct": round(dd_pct, 2),
                "bench_spy_jpy": round(bench_eq, 0), "bench_ret_pct": round(bench_ret_pct, 2),
                "trades_count": len(bot_trades_today), "total_cost_jpy": round(acct["total_cost_jpy"], 0),
                "exec_summary": acct["last_exec_summary"],
            })
        acct["equity_curve"] = curve[-365:]

        pos_view = []
        for asset, p in sorted(acct["positions"].items()):
            q = float(p["qty"])
            ac = float(p["avg_cost"])
            if abs(q) < 1e-7 or asset not in prices:
                continue
            pnl = _position_pnl_jpy(asset, q, ac, prices, usdjpy)
            pos_view.append({
                "asset": asset, "qty": round(q, 4), "unit": prices[asset]["unit"],
                "avg_cost": round(ac, 3), "cur_price": round(float(prices[asset]["usd"]), 3),
                "value_jpy": round(q * float(prices[asset]["jpy_unit"]), 0),
                "pnl_jpy": round(pnl, 0),
            })

        summary_for_web[bot_key] = {
            "label": spec["label"],
            "started_at": acct["started_at"],
            "last_date": acct["last_date"],
            "initial_capital": round(acct["initial_capital"], 0),
            "equity_jpy": round(eq_now, 0),
            "equity_after_tax_jpy": round(eq_after_tax, 0),
            "est_tax_jpy": round(est_tax_jpy, 0),
            "cash_jpy": round(acct["cash_jpy"], 0),
            "total_pnl_jpy": round(eq_now - acct["initial_capital"], 0),
            "ret_pct": round(ret_pct, 2),
            "dd_pct": round(dd_pct, 2),
            "bench_ret_pct": round(bench_ret_pct, 2),
            "alpha_vs_spy_pct": round(ret_pct - bench_ret_pct, 2),
            "realized_pnl_jpy": round(acct["realized_pnl_jpy"], 0),
            "unrealized_pnl_jpy": round(unr_pnl, 0),
            "total_cost_jpy": round(acct["total_cost_jpy"], 0),
            "total_swap_jpy": round(acct["total_swap_jpy"], 0),
            "trades_today": len(bot_trades_today),
            "last_exec_summary": acct["last_exec_summary"],
            "governance_status": acct["governance_status"],
            "positions": pos_view,
            "equity_curve": acct["equity_curve"][-90:],
            "recent_trades": acct["recent_trades"][:25],
        }

    state["updated_at_jst"] = now_jst
    PAPER_STATE_PATH.write_text(json.dumps(state, ensure_ascii=False, indent=2), encoding="utf-8")
    _append_csv_rows(PAPER_TRADES_CSV, all_new_trades_csv)
    _append_csv_rows(PAPER_EQUITY_CSV, all_new_equity_csv)
    print(f"[Smart Paper Trader V2 Updated] {len(all_new_trades_csv)} trades executed across {len(summary_for_web)} bots.")
    return summary_for_web
