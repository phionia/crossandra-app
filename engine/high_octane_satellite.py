# ==============================================================================
# StockML High-Octane Satellite Engine V3.0 (high_octane_satellite.py)
#   「10万 -> 100万 -> 1,000万円+」3段階資産ラダー統合・自動売買エンジン
#
#   全モード (mode):
#     - "AUTO"        : 資産額に応じて Stage 1/2/3 を自動選択
#     - "BOOST_V2"    : Stage 1 (10万〜150万・追証ゼロ)
#                       新US3x(LEV5×R04×CADS 50%) + 旧Crossandra暗号3強Don+EMA(50%)
#                       ※9Y +60.1% / SR+1.51 / DD-37.0% / 50万到達84.6%(3.08y) / DD-70% 0.11%
#     - "LADDER_10M"  : Stage 2 (100万〜1,000万)
#                       5大柱(US3x 25% + F3a 15% + Commod6 20% + JP_SE11 25% + 暗号Don+EMA 15%) × DD-Kelly 1.6x
#                       enable_ratchet=True(S3): 300万で50%・600万で75%をコアV3.4へ退避 (DD-50% 5.4%)
#                       enable_ratchet=False(S2): 1,000万まで100%加速 (10M到達95.2% / 5.50y)
#     - "NO_MARGIN"   : 追証ゼロ・生存バイアス完全ゼロ全ETF (30万〜)
#     - "TAX_OPT"     : CML-C v2 20.315%分離課税オンリー (暗号0%・150万〜)
#     - "DD_KELLY_2X" : CML-D v2 5大柱 × DD-Kelly 2.0x (500万ゴール型・150万〜)
# ==============================================================================
from __future__ import annotations

import argparse
import hashlib
import json
import math
import warnings
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any, Dict, List

import numpy as np
import pandas as pd
import yfinance as yf
from scipy.cluster.hierarchy import leaves_list, linkage
from scipy.spatial.distance import squareform

warnings.filterwarnings("ignore")
JST = timezone(timedelta(hours=9))

LEV5 = ["TQQQ", "SOXL", "UPRO", "UGL", "TMF"]
COMMOD6 = ["GLD", "SLV", "CPER", "DBA", "USO", "GDX"]
JP30 = [
    "7203.T", "6758.T", "8035.T", "6857.T", "6920.T", "9984.T", "9983.T", "8306.T", "8316.T", "8411.T",
    "8058.T", "8001.T", "8031.T", "7011.T", "7012.T", "6501.T", "6503.T", "6861.T", "6954.T", "6367.T",
    "6273.T", "7974.T", "4063.T", "4502.T", "4568.T", "6098.T", "7735.T", "6526.T", "3382.T", "9432.T",
]


def resolve_sat_dir() -> Path:
    colab_drive = Path("/content/drive/MyDrive")
    root = (colab_drive / "StockML_Lab" / "live_satellite") if colab_drive.exists() else Path("./StockML_Lab/live_satellite")
    root.mkdir(parents=True, exist_ok=True)
    return root


def _sanitize_json(obj: Any) -> Any:
    if isinstance(obj, dict): return {str(k): _sanitize_json(v) for k, v in obj.items()}
    if isinstance(obj, (list, tuple)): return [_sanitize_json(v) for v in obj]
    if isinstance(obj, (np.bool_, bool)): return bool(obj)
    if isinstance(obj, (np.floating, float)):
        v = float(obj)
        return None if (math.isnan(v) or math.isinf(v)) else v
    if isinstance(obj, (np.integer, int)): return int(obj)
    return obj


def _deadband(w_s: pd.Series, band: float = 0.08) -> pd.Series:
    a = np.asarray(w_s.values, dtype=np.float64)
    o = np.empty_like(a); c = a[0] if len(a) else 1.0
    for i in range(len(a)):
        if np.isfinite(a[i]) and abs(a[i] - c) >= band: c = a[i]
        o[i] = c
    return pd.Series(o, index=w_s.index)


def compute_r04_hard(spy_close: pd.Series, lam_j: float = 2.5, L_p: int = 3) -> pd.Series:
    r_s = spy_close.pct_change().fillna(0.0)
    rv20 = (r_s.rolling(20, min_periods=10).std() * np.sqrt(252.0)).fillna(0.15)
    o1 = (r_s / r_s.rolling(60, min_periods=20).std().clip(lower=0.004).fillna(0.012)).clip(-4.0, 4.0).fillna(0.0).values
    o2 = ((rv20 - rv20.rolling(252, min_periods=60).mean()) / rv20.rolling(252, min_periods=60).std().clip(lower=0.015)).clip(-3.0, 4.0).fillna(0.0).values
    obs2, C2 = np.column_stack([o1, o2]), np.array([[+0.15, -0.5], [-0.45, +1.8]])
    V, pis = np.zeros(2), np.zeros((len(r_s), 2))
    for t in range(len(r_s)):
        ell = np.minimum(np.sum((obs2[t][None, :] - C2) ** 2, axis=1), 9.0)
        Vn = np.array([ell[k] + min(V[0] + (lam_j if k != 0 else 0.0), V[1] + (lam_j if k != 1 else 0.0)) for k in range(2)])
        V = Vn - Vn.min(); ex = np.exp(-V / 2.0); pis[t] = ex / ex.sum()
    p_p = np.array([0.0 if t < L_p else float(np.min(pis[t - L_p + 1:t + 1, 1])) for t in range(len(r_s))])
    return _deadband(pd.Series(np.clip(1.0 - p_p, 0.0, 1.0), index=r_s.index), 0.08)


def _hrp_weights(ret_win: pd.DataFrame) -> pd.Series:
    cols = list(ret_win.columns); n = len(cols)
    if n <= 1: return pd.Series(np.ones(n) / max(n, 1), index=cols)
    cov = np.nan_to_num(ret_win.cov().values, nan=0.0) + 1e-6 * np.eye(n)
    corr = np.clip(np.nan_to_num(ret_win.corr().values, nan=0.0), -1.0, 1.0); np.fill_diagonal(corr, 1.0)
    dist = np.sqrt(np.maximum(0.0, 0.5 * (1.0 - corr))); np.fill_diagonal(dist, 0.0); dist = 0.5 * (dist + dist.T)
    order = list(leaves_list(linkage(squareform(dist, checks=False), method="single")))
    w = np.ones(n, dtype=float); cls = [order]
    while cls:
        nxt = []
        for cl in cls:
            if len(cl) <= 1: continue
            mid = len(cl) // 2; c0, c1 = cl[:mid], cl[mid:]
            if len(c0) > 1: nxt.append(c0)
            if len(c1) > 1: nxt.append(c1)
            def _cv(ix):
                sc = cov[np.ix_(ix, ix)]; iv = 1.0 / np.clip(np.diag(sc), 1e-10, None); iv /= iv.sum(); return float(iv @ sc @ iv)
            v0, v1 = _cv(c0), _cv(c1); a = 1.0 - v0 / max(v0 + v1, 1e-12); w[c0] *= a; w[c1] *= (1.0 - a)
        cls = nxt
    return pd.Series(w / max(w.sum(), 1e-12), index=cols)


def _donchian_ema_signal(close: pd.Series, high: pd.Series, low: pd.Series) -> float:
    """旧Crossandra Boost互換 Donchian(7d/14d) + EMA(3/9, 6/20, 12/40) シグナル (0.0〜1.0)。"""
    if len(close) < 45:
        return 0.0
    hh7 = high.shift(1).rolling(7, min_periods=4).max().values
    ll4 = low.shift(1).rolling(4, min_periods=2).min().values
    hh14 = high.shift(1).rolling(14, min_periods=7).max().values
    ll7 = low.shift(1).rolling(7, min_periods=4).min().values
    cv = close.values; s1 = s2 = 0.0
    for i in range(1, len(cv)):
        if np.isfinite(hh7[i]) and np.isfinite(ll4[i]):
            if cv[i] > hh7[i]: s1 = 1.0
            elif cv[i] < ll4[i]: s1 = 0.0
        if np.isfinite(hh14[i]) and np.isfinite(ll7[i]):
            if cv[i] > hh14[i]: s2 = 1.0
            elif cv[i] < ll7[i]: s2 = 0.0
    ema = (
        0.30 * float(close.ewm(span=3, adjust=False).mean().iloc[-1] > close.ewm(span=9, adjust=False).mean().iloc[-1])
        + 0.40 * float(close.ewm(span=6, adjust=False).mean().iloc[-1] > close.ewm(span=20, adjust=False).mean().iloc[-1])
        + 0.30 * float(close.ewm(span=12, adjust=False).mean().iloc[-1] > close.ewm(span=40, adjust=False).mean().iloc[-1])
    )
    return round(0.50 * (0.5 * s1 + 0.5 * s2) + 0.50 * ema, 4)


def compute_dd_kelly_multiplier(current_equity_jpy: float, peak_equity_jpy: float, max_lev: float = 1.6) -> Dict[str, Any]:
    pk = max(peak_equity_jpy, current_equity_jpy, 1.0)
    dd = current_equity_jpy / pk - 1.0
    if dd > -0.10:
        lev, regime = max_lev, f"FULL_GEAR_{max_lev:.1f}X"
    elif dd > -0.20:
        lev, regime = min(max_lev, 1.25), "CAUTION_1.25X"
    elif dd > -0.30:
        lev, regime = 0.80, "DEFENSE_0.8X"
    else:
        lev, regime = 0.50, "SURVIVAL_0.5X"
    return {"current_dd_pct": round(dd * 100.0, 2), "dd_kelly_leverage": round(lev, 2), "dd_kelly_regime": regime}


def get_high_octane_v3_targets(
    current_equity_jpy: float = 100_000,
    peak_equity_jpy: float = 100_000,
    mode: str = "AUTO",  # "AUTO" | "BOOST_V2" | "LADDER_10M" | "NO_MARGIN" | "TAX_OPT" | "DD_KELLY_2X"
    enable_ratchet: bool = True,
    save_files: bool = True,
) -> Dict[str, Any]:
    now_jst = datetime.now(JST).strftime("%Y-%m-%d %H:%M:%S JST")

    # 資産額に応じた自動ステージ選択
    if mode == "AUTO":
        if current_equity_jpy < 1_000_000:
            eff_mode, stage_name = "BOOST_V2", "STAGE1_MICRO_100K_TO_1M"
        elif current_equity_jpy < 10_000_000:
            eff_mode, stage_name = "LADDER_10M", "STAGE2_LADDER_1M_TO_10M"
        else:
            eff_mode, stage_name = "DD_KELLY_2X", "STAGE3_WEALTH_PRESERVE_10M_PLUS"
    else:
        eff_mode, stage_name = mode, f"MANUAL_{mode}"

    # ラチェット退避率 (コア V3.4 auto_trade_v3_engine.py へ移管する比率)
    if eff_mode == "BOOST_V2":
        core_transfer_ratio = 0.0
        ratchet_note = "100万円(または150万円)到達で Stage 2 (LADDER_10M) へ昇格"
    elif eff_mode == "LADDER_10M":
        if not enable_ratchet:
            core_transfer_ratio, ratchet_note = 0.0, "S2フル加速モード(ラチェットOFF): 1,000万まで100%運用"
        elif current_equity_jpy >= 10_000_000:
            core_transfer_ratio, ratchet_note = 0.80, "1,000万円到達: 80%をコアV3.4へ退避・20%のみサテライト継続"
        elif current_equity_jpy >= 6_000_000:
            core_transfer_ratio, ratchet_note = 0.75, "600万円到達(S3): 75%をコアV3.4へ退避"
        elif current_equity_jpy >= 3_000_000:
            core_transfer_ratio, ratchet_note = 0.50, "300万円到達(S3): 50%をコアV3.4へ退避"
        else:
            core_transfer_ratio, ratchet_note = 0.00, "100万〜300万加速区間: 100% LADDER_10M運用"
    elif current_equity_jpy >= 10_000_000:
        core_transfer_ratio, ratchet_note = 0.80, "1,000万円超ステージ: 80%コアV3.4 + 20%サテライト"
    elif current_equity_jpy >= 5_000_000:
        core_transfer_ratio, ratchet_note = 0.80, "500万円到達: 80%をコアV3.4へ退避"
    elif current_equity_jpy >= 3_500_000:
        core_transfer_ratio, ratchet_note = 0.50, "350万円到達: 50%をコアV3.4へ退避"
    else:
        core_transfer_ratio, ratchet_note = 0.00, "積立・加速区間"

    active_sat_cap = current_equity_jpy * (1.0 - core_transfer_ratio)

    # DD-Kelly ＆ レバレッジ設定
    if eff_mode == "LADDER_10M":
        dd_info = compute_dd_kelly_multiplier(current_equity_jpy, peak_equity_jpy, max_lev=1.6)
        sub_lev = 2.0
    elif eff_mode == "DD_KELLY_2X":
        dd_info = compute_dd_kelly_multiplier(current_equity_jpy, peak_equity_jpy, max_lev=2.0)
        sub_lev = 2.0
    elif eff_mode == "TAX_OPT":
        dd_info = {"current_dd_pct": round((current_equity_jpy / max(peak_equity_jpy, current_equity_jpy, 1.0) - 1.0) * 100.0, 2), "dd_kelly_leverage": 1.0, "dd_kelly_regime": "FIXED_1.0X"}
        sub_lev = 2.0
    else:  # BOOST_V2, NO_MARGIN
        dd_info = {"current_dd_pct": round((current_equity_jpy / max(peak_equity_jpy, current_equity_jpy, 1.0) - 1.0) * 100.0, 2), "dd_kelly_leverage": 1.0, "dd_kelly_regime": "SPOT_1.0X"}
        sub_lev = 1.0
    dd_mult = float(dd_info["dd_kelly_leverage"])

    # データ取得 (SPY確定営業日でアライメント)
    start_dt = (datetime.now() - timedelta(days=520)).strftime("%Y-%m-%d")
    us_tks = sorted(set(["SPY", "JPY=X", "AUDJPY=X", "BTC-USD", "ETH-USD", "SOL-USD", "MTUM", "QUAL", "USMV", "HYG", "LQD", "TLT", "GLD", "DBC"] + LEV5 + COMMOD6))
    raw_u = yf.download(us_tks, start=start_dt, auto_adjust=True, progress=False)
    Cu, Hu, Lu = raw_u["Close"], raw_u["High"], raw_u["Low"]
    if getattr(Cu.index, "tz", None) is not None:
        Cu.index = Cu.index.tz_localize(None); Hu.index = Hu.index.tz_localize(None); Lu.index = Lu.index.tz_localize(None)
    m = Cu.loc[Cu["SPY"].notna()].ffill(limit=3)
    Hm = Hu.reindex(m.index).ffill(limit=3)
    us_dt = str(m.index[-1].date())
    fx = m["JPY=X"].ffill(limit=3)
    usdjpy = float(Cu["JPY=X"].dropna().iloc[-1])

    # 1) R-04 ハードカット + 独自指標 CADS ギア
    r04_h = compute_r04_hard(m["SPY"])
    w_r04_now = float(r04_h.iloc[-1])
    cads_now = float((m["SPY"].pct_change(20).iloc[-1] - 0.5 * ((m["DBC"] / m["GLD"]).pct_change(20).iloc[-1] + m["AUDJPY=X"].pct_change(20).iloc[-1])) * 100.0)
    cads_gear = 1.15 if cads_now < -1.5 else (0.70 if cads_now > 4.0 else 1.00)
    eq_gear = min(1.0, w_r04_now * cads_gear)

    # 2) LEV5 × R-04 × CADS (BOOST_V2では1株単価最小化・他モード共通Top2)
    mom60 = m[LEV5].pct_change(60).iloc[-1]
    ma100_ok = (m[LEV5].iloc[-1] > m[LEV5].rolling(100, min_periods=60).mean().iloc[-1])
    sc_lev = mom60.where(ma100_ok & (mom60 > 0.0)).dropna()
    lev5_w: Dict[str, float] = {}
    if len(sc_lev):
        picks = list(sc_lev.nlargest(min(2, len(sc_lev))).index)
        for tk in picks:
            eff = (1.0 / len(picks)) * (eq_gear if tk in ("TQQQ", "SOXL", "UPRO") else 1.0)
            if eff >= 0.01:
                lev5_w[tk] = round(eff * dd_mult, 4)

    # 3) F3a スマートベータ攻防切替
    f3_w: Dict[str, float] = {}; f3_off = False
    if eff_mode != "BOOST_V2":
        q_gr = (m["DBC"] / m["GLD"]).pct_change(40).iloc[-1] > 0.0
        q_cr = (m["HYG"] / m["LQD"]).pct_change(20).iloc[-1] > 0.0
        q_fx = m["AUDJPY=X"].pct_change(20).iloc[-1] > 0.0
        f3_off = (int(q_gr) + int(q_cr) + int(q_fx) >= 2) and (w_r04_now > 0.60)
        f3_base = {"MTUM": 0.50, "QUAL": 0.50} if f3_off else {"USMV": 0.50, "GLD": 0.25, "TLT": 0.25}
        f3_w = {tk: round(w * sub_lev * dd_mult, 4) for tk, w in f3_base.items()}

    # 4) Commod6 × SE11/HRP
    c6_w: Dict[str, float] = {}
    if eff_mode != "BOOST_V2":
        c6_rj = m[COMMOD6].multiply(fx, axis=0).pct_change().replace([np.inf, -np.inf], 0.0).fillna(0.0)
        w_c6_hrp = _hrp_weights(c6_rj.iloc[-252:])
        c6_n52 = m[COMMOD6] / Hm[COMMOD6].rolling(252, min_periods=120).max()
        c6_sc = c6_n52.where((m[COMMOD6] > m[COMMOD6].rolling(100, min_periods=60).mean()) & (c6_n52 > 0.88)).iloc[-1].dropna()
        w_c6_se = pd.Series(0.0, index=COMMOD6)
        if len(c6_sc):
            pk = c6_sc.nlargest(min(2, len(c6_sc))).index
            w_c6_se[pk] = 1.0 / len(pk)
        w_c6_mix = 0.50 * w_c6_hrp + 0.50 * w_c6_se
        c6_w = {tk: round(float(wv) * sub_lev * dd_mult, 4) for tk, wv in w_c6_mix.items() if wv >= 0.01}

    # 5) JP30 SE11_Near52w × R-04 ハードカット
    jp_w: Dict[str, float] = {}; jp_dt = us_dt; Cj = pd.DataFrame()
    if eff_mode in ("LADDER_10M", "TAX_OPT", "DD_KELLY_2X"):
        raw_jp = yf.download(JP30, start=start_dt, auto_adjust=True, progress=False)
        Cj, Hj = raw_jp["Close"].ffill(limit=3), raw_jp["High"].ffill(limit=3)
        if getattr(Cj.index, "tz", None) is not None: Cj.index = Cj.index.tz_localize(None); Hj.index = Hj.index.tz_localize(None)
        jp_dt = str(Cj.index[-1].date())
        Rj = Cj.pct_change().replace([np.inf, -np.inf], 0.0).fillna(0.0)
        v20j = (Rj.rolling(20, min_periods=10).std() * np.sqrt(252.0)).clip(lower=0.08)
        n52j = Cj / Hj.rolling(252, min_periods=120).max()
        c11 = (Cj > Cj.rolling(100, min_periods=60).mean()) & (n52j > 0.88)
        r11 = (1.0 / v20j).where(n52j.where(c11).rank(axis=1, ascending=False) <= 6, 0.0)
        w_se11 = (sum(r11.div(r11.sum(1).clip(lower=1.0), axis=0).shift(k).fillna(0.0) for k in range(20)) / 20.0).iloc[-1]
        jp_w = {tk: round(float(v) * w_r04_now * sub_lev * dd_mult, 4) for tk, v in w_se11.items() if float(v) * w_r04_now >= 0.015}

    # 6) Crypto (BOOST_V2 / LADDER_10M は Donchian+EMA 3強、DD_KELLY_2X は Crypto V2.0)
    cry_w: Dict[str, float] = {}
    if eff_mode in ("BOOST_V2", "LADDER_10M"):
        for tk, cw in (("BTC-USD", 0.40), ("ETH-USD", 0.30), ("SOL-USD", 0.30)):
            c_s = Cu[tk].dropna(); h_s = Hu[tk].dropna(); l_s = Lu[tk].dropna()
            sig_c = _donchian_ema_signal(c_s, h_s, l_s)
            if sig_c > 0.02:
                cry_w[tk] = round(cw * sig_c * dd_mult, 4)
    elif eff_mode == "DD_KELLY_2X":
        bp, ep = Cu["BTC-USD"].dropna(), Cu["ETH-USD"].dropna()
        b_tr = len(bp) >= 65 and bp.iloc[-1] > bp.rolling(60).mean().iloc[-1] and bp.iloc[-1] > bp.rolling(20).mean().iloc[-1]
        e_tr = len(ep) >= 65 and ep.iloc[-1] > ep.rolling(60).mean().iloc[-1] and ep.iloc[-1] > ep.rolling(20).mean().iloc[-1]
        bm30 = float(bp.pct_change(30).iloc[-1]) if len(bp) > 35 else 0.0
        em30 = float(ep.pct_change(30).iloc[-1]) if len(ep) > 35 else 0.0
        wb0 = (0.75 if bm30 >= em30 else 0.25) if (b_tr and e_tr) else (1.0 if b_tr else 0.0)
        we0 = (0.75 if em30 > bm30 else 0.25) if (b_tr and e_tr) else (1.0 if e_tr else 0.0)
        r_be = wb0 * (bp * fx.reindex(bp.index).ffill()).pct_change().fillna(0.0) + we0 * (ep * fx.reindex(ep.index).ffill()).pct_change().fillna(0.0)
        rv_c = float(r_be.iloc[-20:].std() * math.sqrt(252.0)) if len(r_be) >= 20 else 0.45
        lev_c = min(1.50, max(0.30, 0.45 / max(rv_c, 0.20)))
        if wb0 > 0: cry_w["BTC-USD"] = round(wb0 * lev_c * dd_mult, 4)
        if we0 > 0: cry_w["ETH-USD"] = round(we0 * lev_c * dd_mult, 4)

    # モード別スリーブ配分
    if eff_mode == "BOOST_V2":
        alloc = {"LEV5": 0.50, "F3_FACTOR": 0.0, "COMMOD6": 0.0, "JP_SE11": 0.0, "CRYPTO": 0.50}
    elif eff_mode == "LADDER_10M":
        alloc = {"LEV5": 0.25, "F3_FACTOR": 0.15, "COMMOD6": 0.20, "JP_SE11": 0.25, "CRYPTO": 0.15}
    elif eff_mode == "NO_MARGIN":
        alloc = {"LEV5": 0.45, "F3_FACTOR": 0.30, "COMMOD6": 0.25, "JP_SE11": 0.0, "CRYPTO": 0.0}
    elif eff_mode == "TAX_OPT":
        alloc = {"LEV5": 0.30, "F3_FACTOR": 0.20, "COMMOD6": 0.25, "JP_SE11": 0.25, "CRYPTO": 0.0}
    else:
        alloc = {"LEV5": 0.25, "F3_FACTOR": 0.15, "COMMOD6": 0.20, "JP_SE11": 0.20, "CRYPTO": 0.20}

    us_etf_orders: Dict[str, float] = {}
    for sl_name, w_dict in (("LEV5", lev5_w), ("F3_FACTOR", f3_w), ("COMMOD6", c6_w)):
        sl_cap = active_sat_cap * alloc[sl_name]
        for tk, w in w_dict.items():
            us_etf_orders[tk] = us_etf_orders.get(tk, 0.0) + sl_cap * w
    min_order_jpy = 2_000 if eff_mode == "BOOST_V2" else 5_000
    us_orders = [
        {"ticker": tk, "target_jpy": round(amt), "approx_shares": int(amt // max(float(Cu[tk].dropna().iloc[-1]) * usdjpy, 1.0))}
        for tk, amt in sorted(us_etf_orders.items(), key=lambda kv: kv[1], reverse=True) if amt >= min_order_jpy
    ]

    jp_cap = active_sat_cap * alloc["JP_SE11"]
    jp_orders = []
    if jp_cap > 0 and not Cj.empty:
        for tk, w in sorted(jp_w.items(), key=lambda kv: kv[1], reverse=True):
            px = float(Cj[tk].iloc[-1]); amt = jp_cap * w
            jp_orders.append({"ticker": tk, "last_price": round(px, 1), "weight_on_jp": w, "target_jpy": round(amt), "shares_1_skabu": int(amt // px) if px > 0 else 0, "shares_100": int((amt / px) // 100 * 100) if px > 0 else 0})

    cr_cap = active_sat_cap * alloc["CRYPTO"]
    cr_orders = [{"ticker": tk, "weight_on_crypto": w, "target_jpy": round(cr_cap * w)} for tk, w in cry_w.items() if cr_cap * w >= 500]

    sha = hashlib.sha256(Path(__file__).read_bytes()).hexdigest()[:12] if Path(__file__).exists() else "unknown"
    payload = _sanitize_json({
        "version": "HighOctane-V3.0-Ladder",
        "engine_sha256": sha,
        "timestamp_jst": now_jst,
        "requested_mode": mode,
        "effective_mode": eff_mode,
        "capital_stage": stage_name,
        "ladder_status": {
            "current_equity_jpy": round(current_equity_jpy),
            "peak_equity_jpy": round(peak_equity_jpy),
            "enable_ratchet": enable_ratchet,
            "move_to_core_v34_ratio": core_transfer_ratio,
            "move_to_core_v34_jpy": round(current_equity_jpy * core_transfer_ratio),
            "active_satellite_capital_jpy": round(active_sat_cap),
            "note": ratchet_note,
        },
        "dd_kelly_state": dd_info,
        "us_data_date": us_dt,
        "jp_data_date": jp_dt,
        "usdjpy": round(usdjpy, 3),
        "r04_hard_exposure": round(w_r04_now, 4),
        "cads_divergence_pct": round(cads_now, 2),
        "f3_factor_regime": ("UNUSED_IN_BOOST_V2" if eff_mode == "BOOST_V2" else ("OFFENSE_MTUM_QUAL" if f3_off else "DEFENSE_USMV_GLD_TLT")),
        "sleeve_allocation": alloc,
        "us_etf_orders": us_orders,
        "jp_se11_orders": jp_orders,
        "crypto_orders": cr_orders,
    })

    if save_files:
        out_dir = resolve_sat_dir()
        tmp = out_dir / "latest_satellite_v3_signals.json.tmp"
        tmp.write_text(json.dumps(payload, ensure_ascii=False, indent=2, allow_nan=False), encoding="utf-8")
        tmp.replace(out_dir / "latest_satellite_v3_signals.json")
        with (out_dir / "satellite_v3_history.jsonl").open("a", encoding="utf-8") as f:
            f.write(json.dumps(payload, ensure_ascii=False, allow_nan=False) + "\n")
    return payload


def compute_satellite_rebalance_diff(
    target_orders: List[Dict[str, Any]],
    current_positions_jpy: Dict[str, float],
    active_capital_jpy: float,
    abs_band: float = 0.03,
    min_trade_jpy: float = 2_000.0,
) -> List[Dict[str, Any]]:
    """自動売買チャット接続用のノートレードバンド差分発注ヘルパー。"""
    tgt_map = {str(o["ticker"]): float(o["target_jpy"]) for o in target_orders}
    all_tks = sorted(set(tgt_map) | {k for k, v in current_positions_jpy.items() if abs(v) > 100.0})
    trades: List[Dict[str, Any]] = []
    for tk in all_tks:
        cur = float(current_positions_jpy.get(tk, 0.0))
        tgt = float(tgt_map.get(tk, 0.0))
        diff = tgt - cur
        if abs(diff) < min_trade_jpy:
            continue
        if tgt > 0 and cur > 0 and (abs(diff) / max(active_capital_jpy, 1.0)) < abs_band:
            continue
        trades.append({"ticker": tk, "side": "BUY" if diff > 0 else "SELL", "delta_jpy": round(abs(diff)), "target_jpy": round(tgt)})
    return trades


if __name__ == "__main__":
    ap = argparse.ArgumentParser(description="StockML High-Octane Satellite Engine V3.0 (3-Stage Capital Ladder)")
    ap.add_argument("--mode", default="AUTO", choices=["AUTO", "BOOST_V2", "LADDER_10M", "NO_MARGIN", "TAX_OPT", "DD_KELLY_2X"])
    ap.add_argument("--equity", type=float, default=100_000, help="現在の運用資産額(円)")
    ap.add_argument("--peak", type=float, default=100_000, help="これまでの最高資産額(円)")
    ap.add_argument("--no-ratchet", action="store_true", help="LADDER_10Mで300万/600万ラチェット退避を無効化(S2フル加速)")
    ap.add_argument("--dry-run", action="store_true")
    args = ap.parse_args()
    res = get_high_octane_v3_targets(
        current_equity_jpy=args.equity,
        peak_equity_jpy=args.peak,
        mode=args.mode,
        enable_ratchet=not args.no_ratchet,
        save_files=not args.dry_run,
    )
    print(json.dumps(res, ensure_ascii=False, indent=2))
