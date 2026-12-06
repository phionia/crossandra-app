# ==============================================================================
# Crossandra 自動ペーパートレード（仮想自動売買ボット・リアル約定シミュレーター）
#   - 実際には発注せず、毎朝07:30 JSTの最新市場価格＋現実コストで自動売買＆全記録
#   - 3つの仮想口座を並列自動運用:
#       1) v3_grand_master (仮想 3,000,000円)
#       2) v3_hrp14_small  (仮想 2,000,000円)
#       3) boost_blend     (仮想   100,000円)
#   - 現実コスト完全再現:
#       * FX: 片道 2bps × VIX連動滑り係数 + BIS最新政策金利差による日次スワップ自動計上
#       * 米国ETF: 片道 15bps (手数料+為替スプレッド+滑り) × VIX連動
#       * 暗号資産: 片道 15bps × VIX連動
#   - 保存先:
#       * data/paper_portfolio.json (最新口座状態)
#       * data/paper_trades.csv     (全自動約定ログ)
#       * data/paper_equity.csv     (日次資産推移・DD・SPYベンチマーク比較)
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
    "v3_grand_master": {"label": "V3.0 グランドマスター", "initial_capital": 3_000_000.0, "deadband": 0.03},
    "v3_hrp14_small":  {"label": "V3.0 14本因果HRP",      "initial_capital": 2_000_000.0, "deadband": 0.02},
    "boost_blend":     {"label": "Boost V1 (種銭10万)",   "initial_capital":   100_000.0, "deadband": 0.05},
}


def _cost_rate(asset: str, vix: float) -> float:
    """現実的な片道コスト率 (スプレッド+手数料+VIX連動スリッページ)"""
    vix_mult = 1.0 + max(0.0, (vix - 20.0) / 15.0)  # VIX35で2倍、VIX50で3倍
    if asset in ("USD/JPY", "EUR/USD"):
        return 0.0002 * vix_mult
    if asset in ("BTC", "ETH", "SOL"):
        return 0.0015 * vix_mult
    return 0.0015 * vix_mult  # 米国ETF (為替スプレッド+取引コスト)


def _is_fx(asset: str) -> bool:
    return asset in ("USD/JPY", "EUR/USD")


def _position_pnl_jpy(asset: str, qty: float, avg_cost_quote: float, prices: Dict, usdjpy: float) -> float:
    if abs(qty) < 1e-8 or avg_cost_quote <= 0 or asset not in prices:
        return 0.0
    cur_quote = float(prices[asset]["usd"])
    if asset == "USD/JPY":
        return qty * 10000.0 * (cur_quote - avg_cost_quote)
    if asset == "EUR/USD":
        return qty * 10000.0 * (cur_quote - avg_cost_quote) * usdjpy
    return qty * (cur_quote - avg_cost_quote) * usdjpy


def _init_account(bot_key: str, spec: Dict, spy_jpy_now: float, today_str: str) -> Dict:
    cap = float(spec["initial_capital"])
    return {
        "bot_key": bot_key,
        "label": spec["label"],
        "started_at": today_str,
        "last_date": "",
        "initial_capital": cap,
        "cash_jpy": cap,            # 現物売買後の現金残高 (FXは証拠金決済のため実現損益のみ現金増減)
        "realized_pnl_jpy": 0.0,
        "total_cost_jpy": 0.0,
        "total_swap_jpy": 0.0,
        "peak_equity_jpy": cap,
        "bench_spy_init_jpy": spy_jpy_now,
        "positions": {},            # {asset: {"qty": float, "avg_cost": float}}
        "equity_curve": [],         # [{"date": str, "equity": float, "bench": float, "dd_pct": float}]
        "recent_trades": [],        # 直近40件の約定ログ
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
    return state


def _calc_account_equity(acct: Dict, prices: Dict, usdjpy: float) -> Tuple[float, float, float]:
    """(総資産円, 現物評価額円, 合計含み損益円)"""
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
    # 現物は購入時にcash_jpyから代金差引済 → 総資産 = cash_jpy + 現物評価額 + FX含み損益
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
    """latest.json のペイロードを受け取り、全仮想ボットでリアル同等の自動売買＆記録を実行"""
    now_jst = datetime.now(JST).strftime("%Y-%m-%d %H:%M JST")
    mkt_date = str(payload["market_date"])
    prices = payload["prices"]
    macro = payload["macro"]
    usdjpy = float(macro["usdjpy"])
    vix = float(macro.get("vix", 18.0))
    irx = float(macro.get("irx", 4.0)) / 100.0
    mm = payload.get("model_meta", {})
    jp_rate = float(mm.get("jp_policy_rate", 1.25)) / 100.0
    eu_rate = float(mm.get("eu_policy_rate", 2.50)) / 100.0
    spy_jpy_now = float(prices["SPY"]["jpy_unit"]) if "SPY" in prices else 1.0

    state = load_paper_state(spy_jpy_now, mkt_date)
    all_new_trades_csv = []
    all_new_equity_csv = []
    summary_for_web = {}

    for bot_key, spec in BOT_SPECS.items():
        if bot_key not in payload.get("strategies", {}):
            continue
        acct = state["accounts"][bot_key]
        already_ran_today = (acct.get("last_date") == mkt_date)

        # 1. FX日次スワップ金利の計上 (同日2回目以降の実行では二重計上しない)
        if not already_ran_today and acct.get("last_date"):
            try:
                d_prev = datetime.strptime(acct["last_date"], "%Y-%m-%d")
                d_cur = datetime.strptime(mkt_date, "%Y-%m-%d")
                day_delta = max(1, min((d_cur - d_prev).days, 7))
            except Exception:
                day_delta = 1
            for fx_a, rate_diff in (("USD/JPY", irx - jp_rate), ("EUR/USD", eu_rate - irx)):
                pos = acct["positions"].get(fx_a)
                if pos and abs(float(pos["qty"])) > 1e-6 and fx_a in prices:
                    notional_jpy = float(pos["qty"]) * float(prices[fx_a]["jpy_unit"])
                    # 現実的スワップ: 金利差 − ブローカー抜分0.2%/年
                    swap_jpy = notional_jpy * (rate_diff / 365.0) * day_delta - abs(notional_jpy) * (0.002 / 365.0) * day_delta
                    acct["cash_jpy"] += swap_jpy
                    acct["total_swap_jpy"] += swap_jpy

        # 2. 現在の総資産を時価評価し、目標数量との差分から自動売買を執行
        eq_before, _, _ = _calc_account_equity(acct, prices, usdjpy)
        tgt_alloc = payload["strategies"][bot_key]["alloc"]
        deadband = float(spec["deadband"])
        bot_trades_today = []

        if not already_ran_today:
            # 保有中＋目標対象の全銘柄をチェック
            cand_assets = set(tgt_alloc.keys()) | set(acct["positions"].keys())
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

                # 目標が0(撤退)またはデッドバンド超過時のみ約定
                need_close_all = (abs(cur_qty) > 1e-6 and abs(tgt_w) < 1e-4)
                if not need_close_all and abs(tgt_w - cur_w) < deadband:
                    continue

                tgt_qty = 0.0 if need_close_all else (tgt_w * eq_before) / max(unit_yen, 1e-6)
                diff_qty = tgt_qty - cur_qty
                if abs(diff_qty * unit_yen) < 100.0:  # 100円未満の端数売買はスキップ
                    continue

                side = "BUY" if diff_qty > 0 else "SELL"
                c_rate = _cost_rate(asset, vix)
                # 現実スリッページを約定価格へ直接織り込む (買いは不利に高く・売りは不利に安く)
                exec_quote = quote_px * (1.0 + c_rate) if side == "BUY" else quote_px * (1.0 - c_rate)
                trade_notional_jpy = abs(diff_qty) * unit_yen
                cost_jpy = trade_notional_jpy * c_rate

                # 実現損益＆加重平均取得単価の厳密更新
                realized_jpy = 0.0
                next_qty = cur_qty + diff_qty
                if cur_qty != 0.0 and (cur_qty * diff_qty < 0.0):
                    closed_abs = min(abs(cur_qty), abs(diff_qty))
                    sgn = 1.0 if cur_qty > 0 else -1.0
                    if asset == "USD/JPY":
                        realized_jpy = sgn * closed_abs * 10000.0 * (exec_quote - cur_avg)
                    elif asset == "EUR/USD":
                        realized_jpy = sgn * closed_abs * 10000.0 * (exec_quote - cur_avg) * usdjpy
                    else:
                        realized_jpy = sgn * closed_abs * (exec_quote - cur_avg) * usdjpy

                # 現金残高の更新
                if _is_fx(asset):
                    # FXは差金決済: 実現損益を現金へ反映 (スリッページ分はexec_quoteに内包済)
                    acct["cash_jpy"] += realized_jpy
                else:
                    # 現物株/ETF/暗号: 買いは代金+コストを現金から引き落とし、売りは代金-コストを現金へ入金
                    if side == "BUY":
                        acct["cash_jpy"] -= (trade_notional_jpy + cost_jpy)
                    else:
                        acct["cash_jpy"] += (trade_notional_jpy - cost_jpy)

                # 新ポジション保存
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
                }
                bot_trades_today.append(tr_rec)
                all_new_trades_csv.append(tr_rec)

            acct["recent_trades"] = (bot_trades_today + acct.get("recent_trades", []))[:40]
            acct["last_date"] = mkt_date

        # 3. 約定後の最終時価評価・ドローダウン・ベンチマーク(SPY円建て)計算
        eq_now, spot_val, unr_pnl = _calc_account_equity(acct, prices, usdjpy)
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
                "equity_jpy": round(eq_now, 0), "ret_pct": round(ret_pct, 2),
                "dd_pct": round(dd_pct, 2), "bench_spy_jpy": round(bench_eq, 0),
                "bench_ret_pct": round(bench_ret_pct, 2),
                "trades_count": len(bot_trades_today),
                "total_cost_jpy": round(acct["total_cost_jpy"], 0),
            })
        acct["equity_curve"] = curve[-365:]

        # スマホ表示用の保有ポジション明細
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
            "positions": pos_view,
            "equity_curve": acct["equity_curve"][-90:],
            "recent_trades": acct["recent_trades"][:25],
        }

    state["updated_at_jst"] = now_jst
    PAPER_STATE_PATH.write_text(json.dumps(state, ensure_ascii=False, indent=2), encoding="utf-8")
    _append_csv_rows(PAPER_TRADES_CSV, all_new_trades_csv)
    _append_csv_rows(PAPER_EQUITY_CSV, all_new_equity_csv)
    print(f"[Paper Trader Updated] {len(all_new_trades_csv)} trades executed across {len(summary_for_web)} bots.")
    return summary_for_web
