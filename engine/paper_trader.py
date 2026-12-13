# ==============================================================================
# Crossandra 自動ペーパートレード V3 (厳格ライブ監査・リアル証券口座ロット準拠版)
#   - 現実の日本の証券口座と同一のロット丸め:
#       * 日本株 (.T)  : 整数 1株単位 (SBI S株 / 楽天かぶミニ準拠・片道10bps×VIX)
#       * 米国株・ETF  : 整数 1株単位 (SBI/楽天米国株準拠・片道15bps×VIX)
#       * 国内FX       : 0.01万通貨 (=100通貨) 単位 (片道2bps×VIX + BIS金利差スワップ)
#       * 暗号資産     : BTC 0.0001 / ETH 0.001 / SOL 0.01 単位 (片道15bps×VIX)
#   - 意味のあるデモ運用 5原則をコードに完全内蔵:
#       1) 本番1軍 (PROD_FROZEN・6ヶ月変更禁止) と シャドウ並走枠 (SHADOW) を明確分離
#       2) 判断時点スナップショット (data/pit_snapshots.jsonl) を取得時刻つきで毎回凍結保存
#       3) 3段階コスト別損益 (無コスト理想 / 現実1xコスト / 鬼2xコスト) を並列記録
#       4) ガバナンス撤退規律 (DD -25% 警告 / DD -38% 自動50%縮小) を自動執行
#       5) 各エンジンの最適周期 (FX日次 / 暗号4H日次 / 日本株短期日次 / 米国ETF・CTA・HRP週次) を厳守
# ==============================================================================

from __future__ import annotations

import hashlib
import json
import math
import os
import subprocess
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
PIT_SNAPSHOTS_JSONL = DATA_DIR / "pit_snapshots.jsonl"

JST = timezone(timedelta(hours=9))

BOT_SPECS = {
    # ==================== ✨ 新モデル (StockML V3.4-Hybrid 2026-12-10 確定版) ====================
    "stockml_v3_all": {
        "label": "★新V3.4 統合マスター",
        "generation": "NEW",
        "tier": "PROD_NEW",
        "tier_label": "新V3.4本番",
        "calendar": "US",
        "cadence_label": "E3ハイブリッド: US(R04×CTA)35%+JP5(権利落除)30%+HRP13無20%+COMMOD6 15%",
        "initial_capital": 3_000_000.0,
        "etf_deadband": 0.025,
        "fx_deadband": 0.03,
        "crypto_deadband": 0.06,
        "apply_hrp_fx_hedge": False,
        "apply_new_hrp_fx_hedge": False,
        "daily_stock_exec": True,
        "ma200_switch_only": False,
    },
    "stockml_v3_us_r04_cta": {
        "label": "★新V3.4 米国R-04×CTA循環",
        "generation": "NEW",
        "tier": "PROD_NEW",
        "tier_label": "新US最適",
        "calendar": "US",
        "cadence_label": "R-04退避キャッシュをCTA_NE6へ自動循環(パラメータ0・6年SR1.37)",
        "initial_capital": 3_500_000.0,
        "etf_deadband": 0.03,
        "fx_deadband": 0.04,
        "crypto_deadband": 0.06,
        "apply_hrp_fx_hedge": False,
        "apply_new_hrp_fx_hedge": False,
        "daily_stock_exec": False,
        "ma200_switch_only": False,
    },
    "stockml_v3_commod6": {
        "label": "★新V3.4 COMMOD6実物資産",
        "generation": "NEW",
        "tier": "PROD_NEW",
        "tier_label": "新実物勝者",
        "calendar": "US",
        "cadence_label": "GLD/SLV/CPER/DBA/USO/GDX (HRP50%+SE11 50%・週次・6年SR1.35)",
        "initial_capital": 1_500_000.0,
        "etf_deadband": 0.03,
        "fx_deadband": 0.04,
        "crypto_deadband": 0.06,
        "apply_hrp_fx_hedge": False,
        "apply_new_hrp_fx_hedge": False,
        "daily_stock_exec": False,
        "ma200_switch_only": False,
    },
    "stockml_v3_us_r04": {
        "label": "新V3.4 米国株 R-04(L=3)",
        "generation": "NEW",
        "tier": "PROD_NEW",
        "tier_label": "新US比較",
        "calendar": "US",
        "cadence_label": "SPY60/QQQ40×R-04単層装甲(現金退避基準)",
        "initial_capital": 3_500_000.0,
        "etf_deadband": 0.03,
        "fx_deadband": 0.04,
        "crypto_deadband": 0.06,
        "apply_hrp_fx_hedge": False,
        "apply_new_hrp_fx_hedge": False,
        "daily_stock_exec": False,
        "ma200_switch_only": False,
    },
    "stockml_v3_jp5": {
        "label": "新V3.4 日本株5本柱 (+権利落除)",
        "generation": "NEW",
        "tier": "PROD_NEW",
        "tier_label": "新JP本番",
        "calendar": "JP",
        "cadence_label": "ST25/TH6/TH5/MF8/SE11+権利落ち2日前除外 毎営業日(S株1株)",
        "initial_capital": 3_000_000.0,
        "etf_deadband": 0.015,
        "fx_deadband": 0.04,
        "crypto_deadband": 0.06,
        "apply_hrp_fx_hedge": False,
        "apply_new_hrp_fx_hedge": False,
        "daily_stock_exec": True,
        "ma200_switch_only": False,
    },
    "stockml_v3_cta": {
        "label": "新V3.4 CTA_NE6_VT12",
        "generation": "NEW",
        "tier": "PROD_NEW",
        "tier_label": "新CTA比較",
        "calendar": "US",
        "cadence_label": "金/銀/商品/国債60日モメンタムVT12%・週次 (R-04退避先エンジン)",
        "initial_capital": 1_500_000.0,
        "etf_deadband": 0.03,
        "fx_deadband": 0.04,
        "crypto_deadband": 0.06,
        "apply_hrp_fx_hedge": False,
        "apply_new_hrp_fx_hedge": False,
        "daily_stock_exec": False,
        "ma200_switch_only": False,
    },
    "stockml_v3_hrp14": {
        "label": "新V3.4 13本因果HRP(無ヘッジ)",
        "generation": "NEW",
        "tier": "PROD_NEW",
        "tier_label": "新HRP本番",
        "calendar": "US",
        "cadence_label": "ETF専用13本因果252日HRP・全体一括VT10%上限1.0x・現物100%",
        "initial_capital": 2_000_000.0,
        "etf_deadband": 0.02,
        "fx_deadband": 0.02,
        "crypto_deadband": 0.06,
        "apply_hrp_fx_hedge": False,
        "apply_new_hrp_fx_hedge": False,
        "daily_stock_exec": False,
        "ma200_switch_only": False,
    },
    "sat_v31_ladder": {
        "label": "★攻めサテライト LADDER_10M(1.6x)",
        "generation": "NEW",
        "tier": "SAT_NEW",
        "tier_label": "攻めサテライト",
        "calendar": "US",
        "cadence_label": "100万~1000万攻め5柱×DD-Kelly1.6x + 300万/600万コア退避(6年SR1.29)",
        "initial_capital": 1_000_000.0,
        "etf_deadband": 0.03,
        "fx_deadband": 0.04,
        "crypto_deadband": 0.06,
        "apply_hrp_fx_hedge": False,
        "apply_new_hrp_fx_hedge": False,
        "daily_stock_exec": True,
        "ma200_switch_only": False,
        "allow_margin_up_to": 1.60,
    },
    "sat_v31_taxopt": {
        "label": "★攻めサテライト TAX_OPT(分離課税)",
        "generation": "NEW",
        "tier": "SAT_NEW",
        "tier_label": "節税サテライト",
        "calendar": "US",
        "cadence_label": "暗号0%・20.315%分離課税オンリー×1.3x (6年CAGR29.3%/SR1.16)",
        "initial_capital": 1_500_000.0,
        "etf_deadband": 0.03,
        "fx_deadband": 0.04,
        "crypto_deadband": 0.06,
        "apply_hrp_fx_hedge": False,
        "apply_new_hrp_fx_hedge": False,
        "daily_stock_exec": True,
        "ma200_switch_only": False,
        "allow_margin_up_to": 1.50,
    },
    "fx_v35a_full": {
        "label": "★新FX Crossandra V3.5-A",
        "generation": "NEW",
        "tier": "PROD_NEW",
        "tier_label": "新FX本番",
        "calendar": "US",
        "cadence_label": "21特徴(Flight-to-Fundamentals+Q10)70%+G10Carry30%+月末25%+COT20% 日次",
        "initial_capital": 3_000_000.0,
        "etf_deadband": 0.03,
        "fx_deadband": 0.02,
        "crypto_deadband": 0.06,
        "apply_hrp_fx_hedge": False,
        "apply_new_hrp_fx_hedge": False,
        "daily_stock_exec": False,
        "ma200_switch_only": False,
    },
    # ==================== 📦 旧モデル (継続記録・比較検証用・一切停止しない) ====================
    "v3_grand_master": {
        "label": "V3.0 グランドマスター",
        "tier": "PROD_FROZEN",
        "tier_label": "本番1軍",
        "calendar": "US",
        "cadence_label": "株ETF/CTA:週次・FX:日次・緊急装甲:即時",
        "initial_capital": 3_000_000.0,
        "etf_deadband": 0.03,
        "fx_deadband": 0.04,
        "crypto_deadband": 0.06,
        "apply_hrp_fx_hedge": False,
        "daily_stock_exec": False,
        "ma200_switch_only": False,
    },
    "v3_hrp14_small": {
        "label": "V3.0 14本因果HRP",
        "tier": "PROD_FROZEN",
        "tier_label": "本番1軍",
        "calendar": "US",
        "cadence_label": "ETF合算:週次(DB±2%)・為替ヘッジ:日次",
        "initial_capital": 2_000_000.0,
        "etf_deadband": 0.02,
        "fx_deadband": 0.02,
        "crypto_deadband": 0.06,
        "apply_hrp_fx_hedge": True,
        "daily_stock_exec": False,
        "ma200_switch_only": False,
    },
    "v3_fx_full": {
        "label": "FX V3.0 フル単体",
        "tier": "PROD_FROZEN",
        "tier_label": "FX単体",
        "calendar": "US",
        "cadence_label": "USD/JPY+EUR/USD:日次(DB±4%)・スワップ計上",
        "initial_capital": 1_000_000.0,
        "etf_deadband": 0.05,
        "fx_deadband": 0.04,
        "crypto_deadband": 0.06,
        "apply_hrp_fx_hedge": False,
        "daily_stock_exec": False,
        "ma200_switch_only": False,
    },
    "v2_hrp": {
        "label": "旧Crossandra V2 (HRP)",
        "tier": "BENCHMARK",
        "tier_label": "旧王者",
        "calendar": "US",
        "cadence_label": "GLD/SPY:週次・FX:日次・BTC/ETH4H:日次",
        "initial_capital": 3_000_000.0,
        "etf_deadband": 0.05,
        "fx_deadband": 0.04,
        "crypto_deadband": 0.06,
        "apply_hrp_fx_hedge": False,
        "daily_stock_exec": False,
        "ma200_switch_only": False,
    },
    "boost_blend": {
        "label": "Boost V1 混合(10万)",
        "tier": "PROD_FROZEN",
        "tier_label": "少額本番",
        "calendar": "US",
        "cadence_label": "米国3x:MA200切替即時・暗号4H:日次",
        "initial_capital": 100_000.0,
        "etf_deadband": 0.05,
        "fx_deadband": 0.05,
        "crypto_deadband": 0.06,
        "apply_hrp_fx_hedge": False,
        "daily_stock_exec": False,
        "ma200_switch_only": False,
    },
    "boost_us3x": {
        "label": "Boost 米国3倍単体",
        "tier": "BENCHMARK",
        "tier_label": "3倍比較",
        "calendar": "US",
        "cadence_label": "QQQ MA200切替時のみ執行(超低回転)",
        "initial_capital": 100_000.0,
        "etf_deadband": 0.05,
        "fx_deadband": 0.05,
        "crypto_deadband": 0.06,
        "apply_hrp_fx_hedge": False,
        "daily_stock_exec": False,
        "ma200_switch_only": True,
    },
    "boost_crypto": {
        "label": "Boost 暗号3強4H単体",
        "tier": "BENCHMARK",
        "tier_label": "暗号比較",
        "calendar": "US",
        "cadence_label": "BTC/ETH/SOL 4H現物1.0x:日次(DB±6%)",
        "initial_capital": 100_000.0,
        "etf_deadband": 0.05,
        "fx_deadband": 0.05,
        "crypto_deadband": 0.06,
        "apply_hrp_fx_hedge": False,
        "daily_stock_exec": False,
        "ma200_switch_only": False,
    },
    "jp_short_term": {
        "label": "日本株 短期スイング",
        "tier": "SHADOW",
        "tier_label": "シャドウ",
        "calendar": "JP",
        "cadence_label": "東京大引け後 毎営業日(DB±1.5%・整数1株)",
        "initial_capital": 3_000_000.0,
        "etf_deadband": 0.015,
        "fx_deadband": 0.04,
        "crypto_deadband": 0.06,
        "apply_hrp_fx_hedge": False,
        "daily_stock_exec": True,
        "ma200_switch_only": False,
    },
    "jp_short_meta": {
        "label": "日本株短期×メタML",
        "tier": "SHADOW",
        "tier_label": "シャドウML",
        "calendar": "JP",
        "cadence_label": "既存6エンジン×2次メタAI(コスト控除勝率フィルター)",
        "initial_capital": 3_000_000.0,
        "etf_deadband": 0.015,
        "fx_deadband": 0.04,
        "crypto_deadband": 0.06,
        "apply_hrp_fx_hedge": False,
        "daily_stock_exec": True,
        "ma200_switch_only": False,
    },
    "v3_fx_meta": {
        "label": "FX V3.0×メタML",
        "tier": "SHADOW",
        "tier_label": "シャドウML",
        "calendar": "US",
        "cadence_label": "既存FX V3.0×2次メタAI(ダマシ見送り＆サイズ調整)",
        "initial_capital": 1_000_000.0,
        "etf_deadband": 0.05,
        "fx_deadband": 0.04,
        "crypto_deadband": 0.06,
        "apply_hrp_fx_hedge": False,
        "daily_stock_exec": False,
        "ma200_switch_only": False,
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


def _lot_step(asset: str, prices: Dict = None) -> float:
    """現実の日本の証券口座における最小発注単位"""
    if _is_fx(asset):
        return 0.01       # 0.01万通貨 (= 100通貨)
    if asset == "BTC":
        return 0.0001
    if asset == "ETH":
        return 0.001
    if asset == "SOL":
        return 0.01
    return 1.0            # 日本株 (.T) ＆ 米国ETF: 整数1株単位


def _round_target_qty(asset: str, raw_qty: float, prices: Dict = None) -> float:
    """現金不足や非現実的な小数株を防ぐため、最小単位へ厳密丸め (0方向へ切捨て)"""
    step = _lot_step(asset, prices)
    if abs(raw_qty) < step:
        return 0.0
    sgn = 1.0 if raw_qty >= 0 else -1.0
    units = math.floor(abs(raw_qty) / step + 1e-9)
    val = sgn * units * step
    return round(val, 6)


def _cost_rate(asset: str, vix: float) -> float:
    """現実的な片道コスト率 (スプレッド+手数料+VIX連動スリッページ)"""
    vix_mult = 1.0 + max(0.0, (vix - 20.0) / 15.0)
    if _is_fx(asset):
        return 0.0002 * vix_mult
    if _is_jpy_stock(asset):
        return 0.0010 * vix_mult  # 日本株: 片道10bps (SBI/楽天無料+S株スプレッド/滑り)
    if _is_crypto(asset):
        return 0.0015 * vix_mult
    return 0.0015 * vix_mult      # 米国ETF: 片道15bps (為替スプレッド+滑り)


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
        "tier": spec["tier"],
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
            acct = accounts[k]
            acct["tier"] = spec["tier"]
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


def _resolve_code_version() -> Dict[str, str]:
    """実行時のコード版数(Git SHA)とボット設定ハッシュを取得 (再現・監査台帳用)"""
    git_sha = os.environ.get("GITHUB_SHA", "").strip()[:10]
    if not git_sha:
        try:
            git_sha = subprocess.check_output(
                ["git", "rev-parse", "--short=10", "HEAD"],
                cwd=str(ROOT_DIR),
                stderr=subprocess.DEVNULL,
                timeout=3,
            ).decode("utf-8").strip()
        except Exception:
            git_sha = "local"
    cfg_raw = json.dumps(BOT_SPECS, sort_keys=True, ensure_ascii=False).encode("utf-8")
    cfg_hash = hashlib.sha256(cfg_raw).hexdigest()[:10]
    return {"git_sha": git_sha, "config_hash": cfg_hash}


def _save_pit_snapshot(payload: Dict, now_jst: str) -> int:
    """判断時点の全価格・装甲・特徴量・目標配分・コード版数を改ざん不能ログ(JSONL)へ保存"""
    mkt_date = str(payload["market_date"])
    existing_dates = set()
    line_count = 0
    if PIT_SNAPSHOTS_JSONL.exists():
        for line in PIT_SNAPSHOTS_JSONL.read_text(encoding="utf-8").splitlines():
            if not line.strip():
                continue
            line_count += 1
            try:
                existing_dates.add(json.loads(line).get("market_date"))
            except Exception:
                pass
    if mkt_date in existing_dates:
        return line_count

    ver = _resolve_code_version()
    sm_v3 = payload.get("stockml_v3") or {}
    snap = {
        "captured_at_jst": now_jst,
        "market_date": mkt_date,
        "us_data_date": sm_v3.get("us_data_date", mkt_date),
        "jp_data_date": sm_v3.get("jp_data_date", (payload.get("jp_short") or {}).get("data_date", mkt_date)),
        "code_git_sha": ver["git_sha"],
        "config_hash": ver["config_hash"],
        "missing_tickers": {
            "us": sm_v3.get("us_missing_tickers", []),
            "jp": sm_v3.get("jp_missing_tickers", []),
        },
        "macro": payload.get("macro", {}),
        "armors": payload.get("v3", {}).get("armors", {}),
        "stockml_v3_r04": sm_v3.get("r04_state", {}),
        "stockml_v3_exec_signals": sm_v3.get("exec_signals", {}),
        "fx_v3_positions": payload.get("v3", {}).get("fx_v3_positions", {}),
        "fx_v3_rules": payload.get("v3", {}).get("fx_v3_rules", {}),
        "prices": {k: v["jpy_unit"] for k, v in payload.get("prices", {}).items()},
        "target_allocs": {k: v.get("alloc", {}) for k, v in payload.get("strategies", {}).items() if k in BOT_SPECS},
    }
    with PIT_SNAPSHOTS_JSONL.open("a", encoding="utf-8") as f:
        f.write(json.dumps(snap, ensure_ascii=False) + "\n")
    return line_count + 1


def run_paper_trading_step(payload: Dict) -> Dict:
    """モデル構造最適化＆リアル証券口座ロット準拠のスマート自動売買ステップ"""
    now_jst = datetime.now(JST).strftime("%Y-%m-%d %H:%M JST")
    mkt_date = str(payload["market_date"])
    dt_obj = datetime.strptime(mkt_date, "%Y-%m-%d")
    iso_year, iso_week, _ = dt_obj.isocalendar()
    cur_week_key = f"{iso_year}-W{iso_week:02d}"

    # 判断時点の完全スナップショットを保存 (月次バックテスト再生照合用)
    pit_count = _save_pit_snapshot(payload, now_jst)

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
    sm_v3 = payload.get("stockml_v3") or {}
    r04_w_us = float(sm_v3.get("r04_state", {}).get("w_r04_us", 1.0))
    new_hrp_hedge_frac = float(sm_v3.get("hrp14_usd_hedge_frac", 0.0))
    armor_emergency = (w_us_final < 0.85) or (w_mot < 0.90) or (r04_w_us < 0.92)

    state = load_paper_state(spy_jpy_now, mkt_date)
    all_new_trades_csv = []
    all_new_equity_csv = []
    summary_for_web = {}

    jp_mkt_date = str((payload.get("jp_short") or {}).get("data_date") or mkt_date)

    for bot_key, spec in BOT_SPECS.items():
        if bot_key not in payload.get("strategies", {}):
            continue
        acct = state["accounts"][bot_key]
        bot_mkt_date = jp_mkt_date if spec.get("calendar") == "JP" else mkt_date
        bot_dt_obj = datetime.strptime(bot_mkt_date, "%Y-%m-%d")
        b_yr, b_wk, _ = bot_dt_obj.isocalendar()
        bot_week_key = f"{b_yr}-W{b_wk:02d}"

        already_ran_today = (acct.get("last_date") == bot_mkt_date)
        is_first_build = (len(acct.get("positions", {})) == 0 and not acct.get("last_date"))
        is_weekly_window = (acct.get("last_weekly_rebal_week") != bot_week_key)
        us3x_switched = (acct.get("last_us3x_on") is not None and acct.get("last_us3x_on") != us3x_on)

        # 1. FX日次スワップ金利の計上
        if not already_ran_today and acct.get("last_date"):
            try:
                d_prev = datetime.strptime(acct["last_date"], "%Y-%m-%d")
                day_delta = max(1, min((bot_dt_obj - d_prev).days, 7))
            except Exception:
                day_delta = 1
            for fx_a, rate_diff in (("USD/JPY", irx - jp_rate), ("EUR/USD", eu_rate - irx)):
                pos = acct["positions"].get(fx_a)
                if pos and abs(float(pos["qty"])) > 1e-6 and fx_a in prices:
                    notional_jpy = float(pos["qty"]) * float(prices[fx_a]["jpy_unit"])
                    swap_jpy = notional_jpy * (rate_diff / 365.0) * day_delta - abs(notional_jpy) * (0.002 / 365.0) * day_delta
                    acct["cash_jpy"] += swap_jpy
                    acct["total_swap_jpy"] += swap_jpy
            # 信用レバレッジサテライト枠の借入金利計上 (年率3.5% 日割り)
            if float(spec.get("allow_margin_up_to", 1.0)) > 1.0 and float(acct.get("cash_jpy", 0.0)) < 0.0:
                margin_cost_jpy = abs(float(acct["cash_jpy"])) * (0.035 / 365.0) * day_delta
                acct["cash_jpy"] -= margin_cost_jpy
                acct["total_cost_jpy"] += margin_cost_jpy

        # 2. ガバナンス DD サーキットブレーカー判定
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

        raw_alloc = dict(payload["strategies"][bot_key]["alloc"])
        if spec.get("apply_hrp_fx_hedge") and hrp_hedge_frac > 0.01:
            raw_alloc["USD/JPY"] = round(float(raw_alloc.get("USD/JPY", 0.0)) - hrp_hedge_frac * w_mot, 4)
        if spec.get("apply_new_hrp_fx_hedge") and new_hrp_hedge_frac > 0.01:
            raw_alloc["USD/JPY"] = round(float(raw_alloc.get("USD/JPY", 0.0)) - new_hrp_hedge_frac, 4)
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
                elif spec.get("daily_stock_exec") and _is_jpy_stock(asset, prices):
                    if not need_close_all and abs(tgt_w - cur_w) < spec["etf_deadband"]:
                        skipped_reasons.add("日本株スイングDB内")
                        continue
                    exec_reason = "日本株短期スイング日次執行"
                elif spec.get("ma200_switch_only"):
                    # Boost 米国3倍MA200単体: QQQ MA200切替時のみ売買(平常時は完全放置で超低コスト)
                    if us3x_switched:
                        exec_reason = f"🚨QQQ MA200スイッチ({'ON' if us3x_on else '避難'})"
                    else:
                        skipped_reasons.add("MA200維持中(完全放置)")
                        continue
                else:
                    if bot_key == "boost_blend" and us3x_switched and asset in ("TQQQ", "UPRO", "SHY"):
                        exec_reason = f"🚨QQQ MA200スイッチ({'ON' if us3x_on else '避難'})"
                    elif armor_emergency and abs(tgt_w) < abs(cur_w) - 0.02:
                        exec_reason = f"🚨緊急装甲ブレーキ(R04:{r04_w_us:.2f}/4軸:{w_us_final:.2f})"
                    elif is_weekly_window:
                        if not need_close_all and abs(tgt_w - cur_w) < spec["etf_deadband"]:
                            skipped_reasons.add("週次デッドバンド内")
                            continue
                        exec_reason = f"週次最適リバランス({bot_week_key})"
                        did_weekly_etf = True
                    else:
                        skipped_reasons.add("ETF週次待機(回転コスト節約)")
                        continue

                # ★ 現実の証券口座ロットへ厳密丸め (日本株1株・米国ETF1株・FX 0.01万通貨)
                raw_tgt_qty = 0.0 if need_close_all else (tgt_w * eq_before) / max(unit_yen, 1e-6)
                tgt_qty = 0.0 if need_close_all else _round_target_qty(asset, raw_tgt_qty, prices)
                diff_qty = tgt_qty - cur_qty
                if abs(diff_qty) < 1e-7 or (not need_close_all and abs(diff_qty * unit_yen) < 100.0):
                    continue

                side = "BUY" if diff_qty > 0 else "SELL"
                c_rate = _cost_rate(asset, vix)
                exec_quote = quote_px * (1.0 + c_rate) if side == "BUY" else quote_px * (1.0 - c_rate)
                trade_notional_jpy = abs(diff_qty) * unit_yen
                cost_jpy = trade_notional_jpy * c_rate

                # 現物買いは手元現金の範囲内に制限 (allow_margin_up_to > 1.0 のサテライト枠のみ上限内で信用買許可)
                max_margin_mult = float(spec.get("allow_margin_up_to", 1.0))
                max_debt_jpy = eq_before * max(0.0, max_margin_mult - 1.0)
                avail_buying_power = acct["cash_jpy"] + max_debt_jpy
                if not _is_fx(asset) and side == "BUY" and (trade_notional_jpy + cost_jpy) > avail_buying_power:
                    affordable_raw = max(0.0, avail_buying_power / max(unit_yen * (1.0 + c_rate), 1.0))
                    affordable_qty = _round_target_qty(asset, affordable_raw, prices)
                    if affordable_qty <= 0:
                        continue
                    diff_qty = affordable_qty
                    tgt_qty = cur_qty + diff_qty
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
                    "date": bot_mkt_date,
                    "bot_key": bot_key,
                    "tier": spec["tier"],
                    "asset": asset,
                    "side": side,
                    "qty": round(abs(diff_qty), 5),
                    "unit": prices[asset]["unit"],
                    "target_price": round(quote_px, 4),
                    "exec_price": round(exec_quote, 4),
                    "slip_bps": round(c_rate * 10000.0, 2),
                    "notional_jpy": round(trade_notional_jpy, 0),
                    "cost_jpy": round(cost_jpy, 0),
                    "realized_pnl_jpy": round(realized_jpy, 0),
                    "reason": exec_reason,
                }
                bot_trades_today.append(tr_rec)
                all_new_trades_csv.append(tr_rec)

            if is_first_build or is_weekly_window or did_weekly_etf:
                acct["last_weekly_rebal_week"] = bot_week_key
            acct["last_us3x_on"] = us3x_on
            acct["recent_trades"] = (bot_trades_today + acct.get("recent_trades", []))[:40]
            acct["last_date"] = bot_mkt_date
            if bot_trades_today:
                reasons_u = list(dict.fromkeys(t["reason"] for t in bot_trades_today))
                acct["last_exec_summary"] = f"約定 {len(bot_trades_today)}件 ({' / '.join(reasons_u[:2])})"
            else:
                acct["last_exec_summary"] = f"据置 ({'・'.join(sorted(skipped_reasons)) or '調整不要'})"

        # 3. 3段階コスト別評価 (無コスト理想 / 現実1x / 鬼2x) ＆ 税引後評価
        eq_now, _, unr_pnl = _calc_account_equity(acct, prices, usdjpy)
        total_cost = float(acct["total_cost_jpy"])
        eq_ideal = eq_now + total_cost          # 無コスト理想約定ベース
        eq_strict_2x = eq_now - total_cost      # 鬼2xコスト (小型株スリッページ2倍想定)
        est_tax_jpy = max(0.0, float(acct.get("realized_tokutei_jpy", 0.0))) * 0.20315
        eq_after_tax = eq_now - est_tax_jpy

        init_cap = max(float(acct["initial_capital"]), 1.0)
        acct["peak_equity_jpy"] = max(float(acct.get("peak_equity_jpy", eq_now)), eq_now)
        dd_pct = ((eq_now / max(acct["peak_equity_jpy"], 1.0)) - 1.0) * 100.0
        ret_pct = ((eq_now / init_cap) - 1.0) * 100.0
        ret_ideal_pct = ((eq_ideal / init_cap) - 1.0) * 100.0
        ret_strict_2x_pct = ((eq_strict_2x / init_cap) - 1.0) * 100.0

        curve = acct.get("equity_curve", [])
        # ★ 開始日当日(Day 0)に同一market_dateで複数回実行された場合も、
        #   bench_spy_init_jpy を当日の確定 spy_jpy_now に同期し初日ベンチマークズレを根絶
        if acct.get("started_at") == bot_mkt_date and (len(curve) == 0 or (len(curve) == 1 and curve[0].get("date") == bot_mkt_date)):
            acct["bench_spy_init_jpy"] = round(spy_jpy_now, 2)
        bench_init = float(acct.get("bench_spy_init_jpy", spy_jpy_now))
        bench_eq = init_cap * (spy_jpy_now / max(bench_init, 1e-6))
        bench_ret_pct = ((bench_eq / init_cap) - 1.0) * 100.0
        pt = {
            "date": bot_mkt_date,
            "equity": round(eq_now, 0),
            "equity_2x": round(eq_strict_2x, 0),
            "bench": round(bench_eq, 0),
            "spy_jpy": round(spy_jpy_now, 2),
            "dd_pct": round(dd_pct, 2),
        }
        if curve and curve[-1]["date"] == bot_mkt_date:
            curve[-1] = pt
        else:
            curve.append(pt)
            all_new_equity_csv.append({
                "timestamp_jst": now_jst, "date": bot_mkt_date, "bot_key": bot_key, "tier": spec["tier"],
                "equity_ideal_jpy": round(eq_ideal, 0),
                "equity_jpy": round(eq_now, 0),
                "equity_strict_2x_jpy": round(eq_strict_2x, 0),
                "equity_after_tax_jpy": round(eq_after_tax, 0),
                "ret_ideal_pct": round(ret_ideal_pct, 2),
                "ret_pct": round(ret_pct, 2),
                "ret_strict_2x_pct": round(ret_strict_2x_pct, 2),
                "dd_pct": round(dd_pct, 2),
                "bench_spy_jpy": round(bench_eq, 0), "bench_ret_pct": round(bench_ret_pct, 2),
                "trades_count": len(bot_trades_today), "total_cost_jpy": round(total_cost, 0),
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
            "generation": spec.get("generation", "LEGACY"),
            "tier": spec["tier"],
            "tier_label": spec["tier_label"],
            "cadence_label": spec["cadence_label"],
            "started_at": acct["started_at"],
            "last_date": acct["last_date"],
            "initial_capital": round(init_cap, 0),
            "equity_ideal_jpy": round(eq_ideal, 0),
            "equity_jpy": round(eq_now, 0),
            "equity_strict_2x_jpy": round(eq_strict_2x, 0),
            "equity_after_tax_jpy": round(eq_after_tax, 0),
            "est_tax_jpy": round(est_tax_jpy, 0),
            "cash_jpy": round(acct["cash_jpy"], 0),
            "total_pnl_jpy": round(eq_now - init_cap, 0),
            "ret_ideal_pct": round(ret_ideal_pct, 2),
            "ret_pct": round(ret_pct, 2),
            "ret_strict_2x_pct": round(ret_strict_2x_pct, 2),
            "dd_pct": round(dd_pct, 2),
            "bench_ret_pct": round(bench_ret_pct, 2),
            "alpha_vs_spy_pct": round(ret_pct - bench_ret_pct, 2),
            "realized_pnl_jpy": round(acct["realized_pnl_jpy"], 0),
            "unrealized_pnl_jpy": round(unr_pnl, 0),
            "total_cost_jpy": round(total_cost, 0),
            "total_swap_jpy": round(acct["total_swap_jpy"], 0),
            "trades_today": len(bot_trades_today),
            "last_exec_summary": acct["last_exec_summary"],
            "governance_status": acct["governance_status"],
            "pit_snapshots_count": pit_count,
            "positions": pos_view,
            "equity_curve": acct["equity_curve"][-365:],
            "recent_trades": acct["recent_trades"][:25],
        }

    # 4. 全モデル統一基準 (共通開始日・同一円建てSPY基準) のフェア比較メトリクスを付与
    #    既存 equity_curve に equity_2x が無い旧データ行があれば paper_equity.csv から補完
    eq2x_lookup: Dict[Tuple[str, str], float] = {}
    if PAPER_EQUITY_CSV.exists():
        try:
            _df_eq = pd.read_csv(PAPER_EQUITY_CSV)
            if {"bot_key", "date", "equity_strict_2x_jpy"}.issubset(_df_eq.columns):
                _df_eq = _df_eq.drop_duplicates(subset=["bot_key", "date"], keep="last")
                for _, _row in _df_eq.iterrows():
                    val_2x = pd.to_numeric(_row["equity_strict_2x_jpy"], errors="coerce")
                    if pd.notna(val_2x) and float(val_2x) > 0:
                        eq2x_lookup[(str(_row["bot_key"]), str(_row["date"]))] = float(val_2x)
        except Exception:
            pass

    for bk, acct in state["accounts"].items():
        for pt_c in acct.get("equity_curve", []):
            if "equity_2x" not in pt_c:
                v2x = eq2x_lookup.get((bk, str(pt_c.get("date", ""))))
                if v2x is not None:
                    pt_c["equity_2x"] = round(v2x, 0)
        if bk in summary_for_web:
            summary_for_web[bk]["equity_curve"] = acct["equity_curve"][-365:]

    first_dates_common = []
    for bk, meta in summary_for_web.items():
        c_list = meta.get("equity_curve") or []
        if len(c_list) >= 2 and c_list[0].get("date"):
            first_dates_common.append(str(c_list[0]["date"]))
    common_anchor = max(first_dates_common) if first_dates_common else None

    if common_anchor:
        for bk, meta in summary_for_web.items():
            c_list = sorted(meta.get("equity_curve") or [], key=lambda p: str(p.get("date", "")))
            if len(c_list) < 2:
                continue
            s_idx = next((i for i, p in enumerate(c_list) if str(p.get("date")) == common_anchor), -1)
            if s_idx < 0:
                le_idxs = [i for i, p in enumerate(c_list) if str(p.get("date")) <= common_anchor]
                s_idx = le_idxs[-1] if le_idxs else 0
            sub_c = c_list[s_idx:]
            if len(sub_c) < 2:
                continue
            p0, p1 = sub_c[0], sub_c[-1]
            eq0 = max(float(p0.get("equity", 0.0)), 1e-6)
            eq1 = float(p1.get("equity", eq0))
            bn0 = max(float(p0.get("bench", 0.0)), 1e-6)
            bn1 = float(p1.get("bench", bn0))
            c_ret = ((eq1 / eq0) - 1.0) * 100.0
            c_spy = ((bn1 / bn0) - 1.0) * 100.0
            c_alpha = c_ret - c_spy
            win_peak = max(float(p.get("equity", eq0)) for p in sub_c)
            c_dd = ((eq1 / max(win_peak, 1e-6)) - 1.0) * 100.0
            c_ret_2x = None
            if p0.get("equity_2x") and p1.get("equity_2x") and float(p0["equity_2x"]) > 0:
                c_ret_2x = round(((float(p1["equity_2x"]) / float(p0["equity_2x"])) - 1.0) * 100.0, 2)
            meta["common_start_date"] = str(p0.get("date", common_anchor))
            meta["common_end_date"] = str(p1.get("date", ""))
            meta["common_days"] = len(sub_c)
            meta["common_ret_pct"] = round(c_ret, 2)
            meta["common_ret_2x_pct"] = c_ret_2x
            meta["common_dd_pct"] = round(c_dd, 2)
            meta["common_bench_ret_pct"] = round(c_spy, 2)
            meta["common_alpha_vs_spy_pct"] = round(c_alpha, 2)

    state["updated_at_jst"] = now_jst
    PAPER_STATE_PATH.write_text(json.dumps(state, ensure_ascii=False, indent=2), encoding="utf-8")
    _append_csv_rows(PAPER_TRADES_CSV, all_new_trades_csv)
    _append_csv_rows(PAPER_EQUITY_CSV, all_new_equity_csv)
    print(f"[Smart Paper Trader V3 Updated] {len(all_new_trades_csv)} trades | PIT snapshots={pit_count}")
    return summary_for_web
