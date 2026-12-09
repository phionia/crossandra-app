# ==============================================================================
# StockML V3.0 自動売買・リアルタイム連携 ＆ 永続記録 統合エンジン (auto_trade_v3_engine.py)
#   2026-12-08 Phase I〜VII 確定V3.0仕様 (1ファイル自己完結・.bfill()ゼロ・厳格因果 shift(1))
#       1) 米国株防御 : Stage 2 単独昇格 R-04(L=3, λJ=2.5, floor=0.35, DB=0.08) 米国株単層適用
#       2) 日本株短期 : V3.0 確定5本柱 (ST25 22.5% / TH6 22.5% / TH5 15% / MF8 15% / ★SE11_Near52w20d 25%)
#       3) マクロ分散 : CTA_NE6_VT12 + 厳選14本スモールエッジ因果252日HRP (ETF別100%ネッティング済)
#       4) 非侵襲2027+監視 : Q-06b マクロ先行3指標 / M6-C v2 Sheafフラストレーション / M4-B v2 Waterfill
#   ※ Crossandra GitHub Actions 安定動作のため yf.download(..., threads=False) ＆ data/ 保存統合済み
# ==============================================================================
from __future__ import annotations

import json
import math
import warnings
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

import numpy as np
import pandas as pd
import yfinance as yf
from scipy.cluster.hierarchy import leaves_list, linkage
from scipy.spatial.distance import squareform

warnings.filterwarnings("ignore", category=FutureWarning)
warnings.filterwarnings("ignore", category=UserWarning, module="yfinance")
JST = timezone(timedelta(hours=9))

ROOT_DIR = Path(__file__).resolve().parent.parent


def resolve_live_v3_dir() -> Path:
    colab_drive = Path("/content/drive/MyDrive")
    if colab_drive.exists():
        root = colab_drive / "StockML_Lab" / "live_v3"
    else:
        root = ROOT_DIR / "data" / "live_v3"
    root.mkdir(parents=True, exist_ok=True)
    return root


# ------------------------------------------------------------------------------
# 1. ユニバース定義 (JP30 + 6テーマ / グローバルETF)
# ------------------------------------------------------------------------------
JP30: List[str] = [
    "7203.T", "6758.T", "8035.T", "6857.T", "6920.T", "9984.T", "9983.T", "8306.T", "8316.T", "8411.T",
    "8058.T", "8001.T", "8031.T", "7011.T", "7012.T", "6501.T", "6503.T", "6861.T", "6954.T", "6367.T",
    "6273.T", "7974.T", "4063.T", "4502.T", "4568.T", "6098.T", "7735.T", "6526.T", "3382.T", "9432.T",
]

JP_THEMES: Dict[str, List[str]] = {
    "CyberSecurity": ["3692.T", "4704.T", "2326.T", "4493.T", "4258.T"],
    "Defense":       ["7011.T", "7012.T", "7013.T", "6503.T", "7721.T"],
    "DataCenter":    ["5803.T", "5801.T", "5802.T", "1942.T", "1951.T"],
    "Semicon":       ["8035.T", "6857.T", "6920.T", "7735.T", "6146.T"],
    "Banks":         ["8306.T", "8316.T", "8411.T", "8308.T", "8354.T"],
    "AI_DX":         ["3993.T", "4180.T", "3697.T", "6532.T", "4478.T"],
}

JP_V3_WEIGHTS: Dict[str, float] = {
    "ST25_IBS5d":      0.225,
    "TH6_ThemeLag5d":  0.225,
    "TH5_Top2Theme20": 0.150,
    "MF8_FlowShare5d": 0.150,
    "SE11_Near52w20d": 0.250,
}

GLOBAL_TICKERS: List[str] = [
    "SPY", "QQQ", "^N225", "HYG", "LQD", "^VIX", "^VIX3M", "^IRX", "JPY=X",
    "AUDJPY=X", "GBPJPY=X", "MXNJPY=X",
    "GLD", "SLV", "DBC", "USO", "TLT", "IEF", "SHY",
    "EFA", "EEM", "EWJ", "EWH", "VNQ", "DVY", "BRK-B", "IWM",
    "XLK", "XLF", "XLE", "XLV", "XLI", "XLP", "XLU",
]


# ------------------------------------------------------------------------------
# 2. コア数理モジュール (R-04(L=3) / HRP / Sheaf / Waterfill / FRED)
# ------------------------------------------------------------------------------
def _deadband(w_s: pd.Series, band: float = 0.08) -> pd.Series:
    a = np.asarray(w_s.values, dtype=np.float64)
    o = np.empty_like(a)
    c = a[0] if len(a) else 1.0
    for i in range(len(a)):
        if np.isfinite(a[i]) and abs(a[i] - c) >= band:
            c = a[i]
        o[i] = c
    return pd.Series(o, index=w_s.index)


def _fetch_fred(series_id: str, index: pd.DatetimeIndex) -> pd.Series:
    url = f"https://fred.stlouisfed.org/graph/fredgraph.csv?id={series_id}"
    try:
        df = pd.read_csv(url)
        dt = pd.to_datetime(df.iloc[:, 0], errors="coerce")
        val = pd.to_numeric(df.iloc[:, 1], errors="coerce")
        return pd.Series(val.values, index=dt).dropna().reindex(index).ffill()
    except Exception:
        return pd.Series(np.nan, index=index)


def compute_r04_l3(spy_close: pd.Series, floor: float = 0.35, lam_j: float = 2.5, L_p: int = 3) -> Dict[str, float]:
    """Stage 2 単独昇格 R-04(L=3) 標準化2変数 Persistence-IG-SSM (学習ゼロ・切断誤差0.00)"""
    r_s = spy_close.pct_change().fillna(0.0)
    rv20 = (r_s.rolling(20, min_periods=10).std() * np.sqrt(252.0)).fillna(0.15)
    o1 = (r_s / r_s.rolling(60, min_periods=20).std().clip(lower=0.004).fillna(0.012)).clip(-4.0, 4.0).fillna(0.0).values
    o2 = ((rv20 - rv20.rolling(252, min_periods=60).mean()) / rv20.rolling(252, min_periods=60).std().clip(lower=0.015)).clip(-3.0, 4.0).fillna(0.0).values
    obs2, C2 = np.column_stack([o1, o2]), np.array([[+0.15, -0.5], [-0.45, +1.8]])
    V, pis = np.zeros(2), np.zeros((len(r_s), 2))
    for t in range(len(r_s)):
        ell = np.minimum(np.sum((obs2[t][None, :] - C2) ** 2, axis=1), 9.0)
        Vn = np.array([ell[k] + min(V[0] + (lam_j if k != 0 else 0.0), V[1] + (lam_j if k != 1 else 0.0)) for k in range(2)])
        V = Vn - Vn.min()
        ex = np.exp(-V / 2.0)
        pis[t] = ex / ex.sum()
    p_p = np.array([0.0 if t < L_p else float(np.min(pis[t - L_p + 1:t + 1, 1])) for t in range(len(r_s))])
    w_s = _deadband(pd.Series(np.clip(1.0 - (1.0 - floor) * p_p, floor, 1.0), index=r_s.index), 0.08)
    w_us = float(w_s.iloc[-1])
    w_jp_mild = float(0.70 + 0.30 * (w_us - floor) / (1.0 - floor))
    return {"p_crisis_3d": round(float(p_p[-1]), 4), "w_r04_us": round(w_us, 4), "w_r04_jp_mild": round(w_jp_mild, 4)}


def _hrp_weights(ret_win: pd.DataFrame) -> pd.Series:
    cols = list(ret_win.columns)
    n = len(cols)
    if n <= 1:
        return pd.Series(np.ones(n) / max(n, 1), index=cols)
    cov = ret_win.cov().values + 1e-6 * np.eye(n)
    corr = np.clip(ret_win.corr().fillna(0.0).values, -1.0, 1.0)
    np.fill_diagonal(corr, 1.0)
    dist = np.sqrt(np.maximum(0.0, 0.5 * (1.0 - corr)))
    np.fill_diagonal(dist, 0.0)
    dist = 0.5 * (dist + dist.T)
    order = list(leaves_list(linkage(squareform(dist, checks=False), method="single")))
    w = np.ones(n, dtype=float)
    cls = [order]
    while cls:
        nxt = []
        for cl in cls:
            if len(cl) <= 1:
                continue
            mid = len(cl) // 2
            c0, c1 = cl[:mid], cl[mid:]
            if len(c0) > 1:
                nxt.append(c0)
            if len(c1) > 1:
                nxt.append(c1)

            def _cv(ix):
                sc = cov[np.ix_(ix, ix)]
                iv = 1.0 / np.clip(np.diag(sc), 1e-10, None)
                iv /= iv.sum()
                return float(iv @ sc @ iv)

            v0, v1 = _cv(c0), _cv(c1)
            a = 1.0 - v0 / max(v0 + v1, 1e-12)
            w[c0] *= a
            w[c1] *= (1.0 - a)
        cls = nxt
    return pd.Series(w / max(w.sum(), 1e-12), index=cols)


def _compute_sheaf_frustration(px: pd.DataFrame) -> float:
    cols = [c for c in ["SPY", "EFA", "EEM", "EWJ", "TLT", "IEF", "HYG", "LQD", "GLD", "DBC", "XLK", "XLF", "XLU"] if c in px.columns]
    if len(cols) < 6 or len(px) < 65:
        return 0.0
    win = px[cols].pct_change().replace([np.inf, -np.inf], 0.0).fillna(0.0).iloc[-60:].values
    corr = np.nan_to_num(np.corrcoef(win.T), nan=0.0)
    np.fill_diagonal(corr, 1.0)
    ac = np.abs(corr)
    np.fill_diagonal(ac, 0.0)
    A = np.maximum(0.0, np.tanh(ac / 0.4) - math.tanh(0.25 / 0.4))
    W_s = A * np.sign(corr)
    deg = A.sum(1)
    inv_sd = np.where(deg > 1e-8, 1.0 / np.sqrt(np.maximum(deg, 1e-8)), 0.0)
    L_norm = np.eye(len(cols)) - (inv_sd[:, None] * W_s * inv_sd[None, :])
    return round(float(np.clip(np.linalg.eigvalsh(L_norm)[0], 0.0, 1.0)), 4)


def _compute_waterfill_weights(R_df: pd.DataFrame, kappa_bits: float = 1.0) -> Dict[str, float]:
    sub = R_df.dropna(axis=1, thresh=max(60, int(len(R_df) * 0.8))).fillna(0.0)
    if sub.shape[1] < 5 or len(sub) < 120:
        return {}
    win = sub.iloc[-252:].values if len(sub) >= 252 else sub.values
    N = win.shape[1]
    S_emp = np.cov(win.T)
    S_lw = 0.85 * S_emp + 0.15 * np.diag(np.diag(S_emp)) + 1e-6 * np.eye(N)
    m60 = np.abs(sub.iloc[-60:].mean().values) + 1e-4
    Om = np.diag(m60 / m60.mean())
    e0, U0 = np.linalg.eigh(S_lw)
    e0 = np.clip(e0, 1e-6, None)
    S_half = U0 @ np.diag(np.sqrt(e0)) @ U0.T
    M_mat = 0.5 * (S_half @ Om @ S_half + (S_half @ Om @ S_half).T)
    lam, V = np.linalg.eigh(M_mat)
    lam = np.clip(lam, 1e-8, None)
    lo, hi = 1e-8, float(lam.max()) * 2.0
    for _ in range(40):
        mid = 0.5 * (lo + hi)
        if 0.5 * np.sum(np.maximum(0.0, np.log(lam / mid))) > kappa_bits:
            lo = mid
        else:
            hi = mid
    S_wf = S_half @ V @ np.diag(np.minimum(1.0, hi / lam)) @ V.T @ S_half
    inv = np.linalg.inv(S_wf + 1e-5 * np.eye(N))
    w = np.maximum(0.0, inv @ np.ones(N))
    w = w / max(w.sum(), 1e-12)
    return {tk: round(float(v), 4) for tk, v in pd.Series(w, index=sub.columns).sort_values(ascending=False).items() if v >= 0.01}


def _build_ohlc_snapshot(
    O: pd.DataFrame, H: pd.DataFrame, L: pd.DataFrame, C: pd.DataFrame,
    v20: pd.DataFrame, tickers: List[str], currency: str,
    V: Optional[pd.DataFrame] = None, usdjpy: float = 150.0,
) -> Dict[str, Dict[str, Any]]:
    """執行ラボ用の最新OHLC・前日終値・MA20・ATR14・年率20日ボラ・実ADV20(円)スナップショット"""
    out: Dict[str, Dict[str, Any]] = {}
    fx_m = 1.0 if currency == "JPY" else float(usdjpy)
    for tk in tickers:
        if tk not in C.columns:
            continue
        cs = C[tk].dropna()
        if len(cs) < 2:
            continue
        c_now = float(cs.iloc[-1])
        c_prev = float(cs.iloc[-2])
        ma20_now = float(cs.rolling(20, min_periods=5).mean().iloc[-1])
        o_now = float(O[tk].dropna().iloc[-1]) if tk in O.columns and not O[tk].dropna().empty else c_now
        h_now = float(H[tk].dropna().iloc[-1]) if tk in H.columns and not H[tk].dropna().empty else max(o_now, c_now)
        l_now = float(L[tk].dropna().iloc[-1]) if tk in L.columns and not L[tk].dropna().empty else min(o_now, c_now)
        # 14日 ATR
        try:
            hh = H[tk].reindex(cs.index).ffill()
            ll = L[tk].reindex(cs.index).ffill()
            pc = cs.shift(1)
            tr = pd.concat([(hh - ll).abs(), (hh - pc).abs(), (ll - pc).abs()], axis=1).max(axis=1)
            atr14 = float(tr.rolling(14, min_periods=5).mean().iloc[-1])
            if not np.isfinite(atr14) or atr14 <= 0:
                atr14 = abs(c_now) * 0.015
        except Exception:
            atr14 = abs(c_now) * 0.015
        v_now = float(v20[tk].dropna().iloc[-1]) if tk in v20.columns and not v20[tk].dropna().empty else 0.25
        if not np.isfinite(v_now):
            v_now = 0.25
        # 実20日平均売買代金 (ADV20, 円建て: Sato & Kanazawa 2025 SRL実測インパクト算出用)
        adv20_jpy = 5.0e9
        if V is not None and tk in V.columns:
            try:
                vs = V[tk].reindex(cs.index).fillna(0.0)
                adv_v = float((cs * vs).rolling(20, min_periods=5).mean().iloc[-1]) * fx_m
                if np.isfinite(adv_v) and adv_v > 1.0e6:
                    adv20_jpy = adv_v
            except Exception:
                pass
        out[tk] = {
            "open": round(o_now, 4), "high": round(h_now, 4), "low": round(l_now, 4),
            "close": round(c_now, 4), "prev_close": round(c_prev, 4),
            "ma20": round(ma20_now, 4), "atr14": round(atr14, 4),
            "vol20": round(v_now, 4), "adv20_jpy": round(adv20_jpy, 0), "currency": currency,
        }
    return out


# ------------------------------------------------------------------------------
# 3. グローバル (US_R04 + CTA_NE6_VT12 + 14本HRP + 2027+監視)
# ------------------------------------------------------------------------------
def compute_global_v3_targets(us_capital_jpy: float, cta_capital_jpy: float, hrp14_capital_jpy: float) -> Dict[str, Any]:
    start_dt = (datetime.now() - timedelta(days=760)).strftime("%Y-%m-%d")
    raw_all = yf.download(GLOBAL_TICKERS, start=start_dt, auto_adjust=True, progress=False, threads=False)
    raw = raw_all["Close"]
    O_g = raw_all["Open"].ffill(limit=3)
    H_g = raw_all["High"].ffill(limit=3)
    L_g = raw_all["Low"].ffill(limit=3)
    V_g = raw_all["Volume"].fillna(0.0)
    if getattr(raw.index, "tz", None) is not None:
        raw.index = raw.index.tz_localize(None)
        for df_ in (O_g, H_g, L_g, V_g):
            df_.index = df_.index.tz_localize(None)
    m = raw.ffill(limit=3).dropna(subset=["SPY", "TLT", "HYG", "GLD", "JPY=X"])
    idx = m.index
    last_dt = str(idx[-1].date())
    usdjpy = float(m["JPY=X"].iloc[-1])

    # 1) R-04(L=3) 米国株単層装甲
    r04 = compute_r04_l3(m["SPY"])
    us_eff_w = r04["w_r04_us"]
    us_orders = [
        {"ticker": "SPY", "weight": round(0.60 * us_eff_w, 4), "target_jpy": round(us_capital_jpy * 0.60 * us_eff_w)},
        {"ticker": "QQQ", "weight": round(0.40 * us_eff_w, 4), "target_jpy": round(us_capital_jpy * 0.40 * us_eff_w)},
        {"ticker": "JPY_CASH", "weight": round(1.0 - us_eff_w, 4), "target_jpy": round(us_capital_jpy * (1.0 - us_eff_w))},
    ]

    # 2) CTA_NE6_VT12
    cta_risk = ["GLD", "SLV", "DBC", "TLT", "IEF"]
    p_jpy = m[cta_risk + ["SHY"]].multiply(m["JPY=X"], axis=0)
    mom60 = p_jpy.iloc[-1] / p_jpy.iloc[-61] - 1.0
    vol20 = p_jpy.pct_change().rolling(20).std().iloc[-1] * np.sqrt(252.0)
    fx_mom60 = float(m["JPY=X"].iloc[-1] / m["JPY=X"].iloc[-61] - 1.0)
    cta_w: Dict[str, float] = {}
    for a in mom60[cta_risk][mom60[cta_risk] > 0.0].nlargest(2).index:
        v_a = float(vol20[a]) if np.isfinite(vol20[a]) else 0.15
        cta_w[a] = float(min(0.50, 0.50 * (0.12 / max(v_a, 0.08))))
    rem = 1.0 - sum(cta_w.values())
    if rem > 1e-6:
        cta_w["SHY" if fx_mom60 > 0 else "JPY_CASH"] = rem
    cta_orders = [{"ticker": k, "weight": round(v, 4), "target_jpy": round(cta_capital_jpy * v)} for k, v in cta_w.items()]

    # 3) 厳選14本スモールエッジ 因果252日HRP (ETF別100%ネッティング済)
    is_m = pd.Series(idx.to_period("M"), index=idx).ne(pd.Series(idx.to_period("M"), index=idx).shift(1)).fillna(True)
    is_w = pd.Series(idx.isocalendar().week.to_numpy(), index=idx).ne(pd.Series(idx.isocalendar().week.to_numpy(), index=idx).shift(1)).fillna(True)
    irx = (m["^IRX"].clip(0.0, 10.0).fillna(0.0) / 100.0 / 252.0).shift(1).fillna(0.0) if "^IRX" in m.columns else pd.Series(0.00015, index=idx)
    etfs = [c for c in ["SPY", "EFA", "EEM", "EWJ", "EWH", "TLT", "IEF", "SHY", "GLD", "SLV", "DBC", "USO", "VNQ", "DVY", "BRK-B", "IWM", "LQD", "HYG", "XLK", "XLF", "XLE", "XLV", "XLI", "XLP", "XLU"] if c in m.columns]
    p_u = m[etfs]
    r_u = p_u.pct_change().replace([np.inf, -np.inf], 0.0).fillna(0.0)
    r_h = r_u.sub(irx, axis=0)
    r_j = p_u.multiply(m["JPY=X"], axis=0).pct_change().replace([np.inf, -np.inf], 0.0).fillna(0.0)
    v_j20 = (r_j.rolling(20, min_periods=10).std() * np.sqrt(252.0)).clip(lower=0.04)
    v_u20 = (r_u.rolling(20, min_periods=10).std() * np.sqrt(252.0)).clip(lower=0.04)

    def _run_s(w_raw: pd.DataFrame, r_mat: pd.DataFrame, mask: pd.Series, tv: float = 0.12) -> Tuple[pd.Series, Dict[str, float]]:
        ws = w_raw.where(mask).ffill().shift(1).fillna(0.0)
        ret = (ws * r_mat[w_raw.columns]).sum(1) - ws.diff().abs().sum(1).fillna(0.0) * 0.0005
        rv = (ret.rolling(20, min_periods=10).std() * np.sqrt(252.0)).shift(1).clip(lower=0.03)
        lev = (tv / rv).clip(0.2, 1.5).fillna(1.0)
        wl = w_raw.where(mask).ffill().iloc[-1]
        cl = float(lev.iloc[-1])
        return (ret * lev).fillna(0.0), {c: float(v * cl) for c, v in wl.items() if abs(v) > 1e-4}

    sl: Dict[str, pd.Series] = {}
    sh: Dict[str, Dict[str, float]] = {}
    fx_c = [c for c in ["JPY=X", "AUDJPY=X", "GBPJPY=X", "MXNJPY=X"] if c in m.columns]
    cz = ((m["HYG"] / m["LQD"]) - (m["HYG"] / m["LQD"]).rolling(60).mean()) / (m["HYG"] / m["LQD"]).rolling(60).std().clip(lower=1e-6)
    e9_on = (cz > -1.0).astype(float)
    sl["E9_G10_Carry"] = (e9_on.shift(1).fillna(1.0) * (m[fx_c].pct_change().fillna(0.0).mean(1) + 0.025 / 252.0)).fillna(0.0)
    sh["E9_G10_Carry"] = {"FX_G10_CARRY": float(e9_on.iloc[-1])}

    m120_s, m120_e = p_u["SPY"].pct_change(120), p_u["EFA"].pct_change(120)
    wf3 = pd.DataFrame({"SPY": np.where((m120_s > 0) & (m120_s >= m120_e), 1.0, 0.0), "EFA": np.where((m120_e > 0) & (m120_e > m120_s), 1.0, 0.0)}, index=idx)
    wf3["IEF"] = 1.0 - wf3["SPY"] - wf3["EFA"]
    sl["F3_GEM_DualMom"], sh["F3_GEM_DualMom"] = _run_s(wf3, r_j, is_m, 0.12)

    cmd = ["GLD", "SLV", "DBC", "USO"]
    rf4 = (1.0 / v_j20[cmd]).where((p_u[cmd].pct_change(60) > 0) | (p_u[cmd].pct_change(120) > 0), 0.0)
    wf4 = rf4.div(rf4.sum(1).clip(lower=1.0), 0)
    wf4["SHY"] = (1.0 - wf4.sum(1)).clip(lower=0.0)
    sl["F4_Commod_Trend"], sh["F4_Commod_Trend"] = _run_s(wf4, r_j, is_m, 0.12)

    d3 = ["XLU", "XLP", "XLV"]
    rf5 = (1.0 / v_j20[d3]).where(p_u[d3] > p_u[d3].rolling(200, min_periods=60).mean(), 0.0)
    wf5 = rf5.div(rf5.sum(1).clip(lower=1.0), 0)
    wf5["SHY"] = (1.0 - wf5.sum(1)).clip(lower=0.0)
    sl["F5_Def3_MA200"], sh["F5_Def3_MA200"] = _run_s(wf5, r_j, is_m, 0.12)

    ok8 = p_u["VNQ"].pct_change(120) > 0
    sl["F8_REIT_DualMom"], sh["F8_REIT_DualMom"] = _run_s(pd.DataFrame({"VNQ": np.where(ok8, 1.0, 0.0), "IEF": np.where(ok8, 0.0, 1.0)}, index=idx), r_j, is_m, 0.12)

    ae = ["EEM", "EWJ", "EWH"]
    rf9 = (1.0 / v_j20[ae]).where(p_u[ae] > p_u[ae].rolling(120, min_periods=40).mean(), 0.0)
    wf9 = rf9.div(rf9.sum(1).clip(lower=1.0), 0)
    wf9["SHY"] = (1.0 - wf9.sum(1)).clip(lower=0.0)
    sl["F9_Asia_EM_Mom"], sh["F9_Asia_EM_Mom"] = _run_s(wf9, r_j, is_m, 0.12)

    rp3 = ["SPY", "TLT", "GLD"]
    wf10 = (1.0 / v_j20[rp3]).div((1.0 / v_j20[rp3]).sum(1), 0)
    sl["F10_SPD_Swap"], sh["F10_SPD_Swap"] = _run_s(wf10, r_j, is_w, 0.12)

    gs = np.log((p_u["GLD"] / p_u["SLV"]).clip(lower=1e-4))
    zgs = ((gs - gs.rolling(120, min_periods=40).mean()) / gs.rolling(120, min_periods=40).std().clip(lower=1e-4)).fillna(0.0)
    pmi = 0.5 * (p_u["GLD"] / p_u["GLD"].iloc[0]) + 0.5 * (p_u["SLV"] / p_u["SLV"].iloc[0])
    pmo = pmi > pmi.rolling(120, min_periods=40).mean()
    wg5 = pd.DataFrame(0.0, index=idx, columns=["GLD", "SLV", "SHY"])
    wg5["GLD"] = np.where(pmo, np.where(zgs < -0.5, 0.70, np.where(zgs > 0.5, 0.30, 0.50)), 0.0)
    wg5["SLV"] = np.where(pmo, 1.0 - wg5["GLD"], 0.0)
    wg5["SHY"] = np.where(pmo, 0.0, 1.0)
    sl["G5_Gold_Silver_RV"], sh["G5_Gold_Silver_RV"] = _run_s(wg5, r_j, is_m, 0.12)

    sec = ["XLK", "XLF", "XLE", "XLV", "XLI", "XLP", "XLU", "TLT", "GLD"]
    rg7 = 1.0 / (v_j20[sec] * (1.0 + r_j[sec].rolling(60, min_periods=20).corr(r_j["SPY"]).clip(0, 1).fillna(0.5)))
    sl["G7_Sector_AntiCorr"], sh["G7_Sector_AntiCorr"] = _run_s(rg7.div(rg7.sum(1).clip(lower=1e-6), 0), r_j, is_w, 0.12)

    cyc = (((p_u["XLI"] / p_u["GLD"]).pct_change(60) > 0).astype(int) + ((p_u["DBC"] / p_u["GLD"]).pct_change(60) > 0).astype(int)) >= 1
    wg8 = pd.DataFrame({c: np.where(cyc, 1 / 3, 0.0) for c in ["XLI", "XLE", "IWM"]}, index=idx)
    for c in ["TLT", "GLD", "XLP"]:
        wg8[c] = np.where(cyc, 0.0, 1 / 3)
    sl["G8_Cyclical_Barometer"], sh["G8_Cyclical_Barometer"] = _run_s(wg8, r_j, is_m, 0.12)

    inc = ["DVY", "XLU", "XLP", "VNQ", "LQD", "GLD"]
    sv = np.sqrt((r_j[inc].clip(upper=0.0) ** 2).rolling(60, min_periods=20).mean() * 252.0).clip(lower=0.04)
    rg10 = (1.0 / sv).where(p_u[inc] > p_u[inc].rolling(150, min_periods=60).mean(), 0.0)
    wg10 = rg10.div(rg10.sum(1).clip(lower=1.0), 0)
    wg10["SHY"] = (1.0 - wg10.sum(1)).clip(lower=0.0)
    sl["G10_Downside_Income"], sh["G10_Downside_Income"] = _run_s(wg10, r_j, is_m, 0.10)

    rh2 = 1.0 / (v_u20[sec] * (1.0 + r_u[sec].rolling(60, min_periods=20).corr(r_u["SPY"]).clip(0, 1).fillna(0.5)))
    sl["H2_Hedged_AntiCorr"], sh["H2_Hedged_AntiCorr"] = _run_s(rh2.div(rh2.sum(1).clip(lower=1e-6), 0), r_h, is_w, 0.12)

    qu = ["BRK-B", "XLV", "XLP", "XLU", "DVY"]
    vq60 = (r_u[qu].rolling(60, min_periods=20).std() * np.sqrt(252.0)).clip(lower=0.05)
    rh7 = (1.0 / vq60).where(p_u[qu] > p_u[qu].rolling(200, min_periods=60).mean(), 0.0)
    sl["H7_Quality_BRK_Hedged"], sh["H7_Quality_BRK_Hedged"] = _run_s(rh7.div(rh7.sum(1).clip(lower=1.0), 0), r_h, is_m, 0.12)

    is_win = pd.Series(idx.month.isin([11, 12, 1, 2, 3, 4]), index=idx)
    wu, su = ["SPY", "IWM", "EFA", "XLI"], ["TLT", "GLD", "XLP", "XLV"]
    ww = (1.0 / v_u20[wu]).div((1.0 / v_u20[wu]).sum(1), 0)
    ws_ = (1.0 / v_u20[su]).div((1.0 / v_u20[su]).sum(1), 0)
    wh10 = pd.DataFrame({c: np.where(is_win, ww[c], 0.0) for c in wu}, index=idx)
    for c in su:
        wh10[c] = np.where(~is_win, ws_[c], 0.0)
    sl["H10_Seasonality_Hedged"], sh["H10_Seasonality_Hedged"] = _run_s(wh10, r_h, is_m, 0.10)

    df_14 = pd.DataFrame(sl, index=idx).fillna(0.0)
    hrp_w = _hrp_weights(df_14.iloc[-252:])
    net_alloc: Dict[str, float] = {}
    usd_hedge_frac = 0.0
    for sn, sw in hrp_w.items():
        for tk, tw in sh.get(sn, {}).items():
            net_alloc[tk] = net_alloc.get(tk, 0.0) + float(sw) * float(tw)
            if "Hedged" in sn and tk != "FX_G10_CARRY":
                usd_hedge_frac += float(sw) * float(tw)
    tot = sum(net_alloc.values())
    if tot > 1.0:
        net_alloc = {k: v / tot for k, v in net_alloc.items()}
        usd_hedge_frac /= tot
    elif tot < 0.999:
        net_alloc["JPY_CASH"] = 1.0 - tot
    hrp14_orders = [
        {"ticker": tk, "weight": round(w, 4), "target_jpy": round(hrp14_capital_jpy * w)}
        for tk, w in sorted(net_alloc.items(), key=lambda kv: kv[1], reverse=True) if w >= 0.005
    ]

    # 4) 2027+ ペーパー監視指標
    dgs10 = _fetch_fred("DGS10", idx).shift(1).fillna(4.0)
    dgs2 = _fetch_fred("DGS2", idx).shift(1).fillna(4.0)
    q_gr = int(((m["DBC"] / m["GLD"]).pct_change(40).iloc[-1] > 0.0)) if len(m) > 45 else 1
    q_cr = int(((m["HYG"] / m["LQD"]).pct_change(20).iloc[-1] > 0.0)) if len(m) > 25 else 1
    q_yc = int((dgs10.iloc[-1] - dgs2.iloc[-1]) > -0.20)
    q06_eq = round(0.35 + 0.55 * (q_gr + q_cr + q_yc) / 3.0, 3)

    # ★ Stage 1 勝者: R-04退避キャッシュ -> CTA_NE6_VT12 自動リサイクル (追加パラメータ0・6年実測 CAGR +2.07%/年, SR +0.06)
    us_cta_w: Dict[str, float] = {"SPY": round(0.60 * us_eff_w, 4), "QQQ": round(0.40 * us_eff_w, 4)}
    idle_cash = max(0.0, 1.0 - us_eff_w)
    if idle_cash > 1e-4:
        for k, v in cta_w.items():
            us_cta_w[k] = round(us_cta_w.get(k, 0.0) + idle_cash * float(v), 4)
    us_r04_cta_orders = [
        {"ticker": k, "weight": round(v, 4), "target_jpy": round(us_capital_jpy * v)}
        for k, v in us_cta_w.items() if v >= 0.005
    ]

    # 執行ラボ用マクロ判定 (N4: 米国急騰翌朝高値追い回避 / H11: 株60日下降トレンド判定)
    qqq_ret1d = float(m["QQQ"].pct_change().iloc[-1]) if "QQQ" in m.columns and len(m) > 2 else 0.0
    spy_mom60 = float(m["SPY"].pct_change(60).iloc[-1]) if "SPY" in m.columns and len(m) > 61 else 0.0
    exec_signals = {
        "qqq_ret1d_pct": round(qqq_ret1d * 100.0, 2),
        "spy_mom60_pct": round(spy_mom60 * 100.0, 2),
        "us_hot_night": bool(qqq_ret1d > 0.020),
        "us_downtrend_60d": bool(spy_mom60 < 0.0),
    }

    # ETF最新USD価格マップ ＆ 執行ラボ用OHLC/ADV20スナップショット
    extra_prices_usd = {tk: round(float(m[tk].dropna().iloc[-1]), 2) for tk in etfs if not m[tk].dropna().empty}
    us_missing_tickers = [tk for tk in etfs if tk not in m.columns or m[tk].dropna().empty]
    ohlc_us = _build_ohlc_snapshot(O_g.reindex(idx), H_g.reindex(idx), L_g.reindex(idx), m, v_u20, etfs, "USD", V=V_g.reindex(idx), usdjpy=usdjpy)

    return {
        "data_date": last_dt,
        "usdjpy": round(usdjpy, 3),
        "us_missing_tickers": us_missing_tickers,
        "r04": r04,
        "us_orders": us_orders,
        "us_r04_cta_orders": us_r04_cta_orders,
        "cta_orders": cta_orders,
        "hrp14_orders": hrp14_orders,
        "hrp14_usd_hedge_frac": round(usd_hedge_frac, 4),
        "extra_prices_usd": extra_prices_usd,
        "ohlc_us": ohlc_us,
        "exec_signals": exec_signals,
        "monitors_2027": {
            "q06_signals": {"growth": q_gr, "credit": q_cr, "yield_curve": q_yc},
            "q06_eq_target": q06_eq,
            "sheaf_frustration_lmin": _compute_sheaf_frustration(m),
        },
    }


# ------------------------------------------------------------------------------
# 4. 日本株短期 V3.0 (確定5本柱: V2.0 75% + SE11_Near52w20d 25%)
# ------------------------------------------------------------------------------
def compute_jp_v3_targets(jp_capital_jpy: float, w_us_mild: float = 1.0, use_us_mild_brake: bool = False) -> Dict[str, Any]:
    all_stocks = sorted(set(JP30) | {t for lst in JP_THEMES.values() for t in lst})
    start_dt = (datetime.now() - timedelta(days=430)).strftime("%Y-%m-%d")
    raw = yf.download(all_stocks + ["^N225"], start=start_dt, auto_adjust=True, progress=False, threads=False)
    O = raw["Open"].ffill(limit=3)
    H = raw["High"].ffill(limit=3)
    L = raw["Low"].ffill(limit=3)
    C = raw["Close"].ffill(limit=3)
    V = raw["Volume"].fillna(0.0)
    if getattr(C.index, "tz", None) is not None:
        for df_ in (O, H, L, C, V):
            df_.index = df_.index.tz_localize(None)
    R = C.pct_change().replace([np.inf, -np.inf], np.nan)
    v20 = (R.rolling(20, min_periods=10).std() * np.sqrt(252.0)).clip(lower=0.08)
    ma100 = C.rolling(100, min_periods=60).mean()
    ibs = ((C - L) / (H - L).clip(lower=1e-6)).clip(0.0, 1.0)
    vol_rat = V / V.rolling(20, min_periods=10).mean().clip(lower=1.0)
    alive = C.notna() & ma100.notna() & v20.notna()

    # 1) ST25_IBS5d
    c25 = alive[JP30] & (C[JP30] > ma100[JP30]) & (ibs[JP30] < 0.20)
    r25 = (1.0 / v20[JP30]).where(ibs[JP30].where(c25).rank(axis=1, ascending=True) <= 5, 0.0)
    w25 = sum(r25.div(r25.sum(1).clip(lower=1.0), 0).shift(k).fillna(0.0) for k in range(5)) / 5.0

    # 2) MF8_FlowShare5d
    Cj, Hj, Lj, Vj = C[JP30], H[JP30], L[JP30], V[JP30]
    yv = (Cj * Vj).clip(lower=0.0).fillna(0.0)
    cmf5 = ((((Cj - Lj) - (Hj - Cj)) / (Hj - Lj).clip(lower=1e-6)).clip(-1, 1) * yv).rolling(5, min_periods=3).sum() / yv.rolling(5, min_periods=3).sum().clip(lower=1.0)
    sh = yv.div(yv.sum(1).clip(lower=1.0), 0)
    mom_f = (sh.rolling(5, min_periods=3).mean() / sh.rolling(20, min_periods=10).mean().clip(lower=1e-6) - 1.0) * cmf5.clip(lower=0.0)
    c8 = alive[JP30] & (Cj > ma100[JP30]) & (cmf5 > 0.05)
    r8 = (1.0 / v20[JP30]).where(mom_f.where(c8).rank(axis=1, ascending=False) <= 5, 0.0)
    w_mf8 = sum(r8.div(r8.sum(1).clip(lower=1.0), 0).shift(k).fillna(0.0) for k in range(5)) / 5.0

    # 3) TH6 & 4) TH5
    th_tks = sorted({t for lst in JP_THEMES.values() for t in lst})
    w_th6_1d = pd.DataFrame(0.0, index=C.index, columns=th_tks)
    rel5 = pd.DataFrame(index=C.index)
    nk_r5 = C["^N225"].pct_change(5)
    for th, tks in JP_THEMES.items():
        val = [t for t in tks if t in C.columns]
        ta = C[val].notna()
        burst = ((R[val] > 0.01) & (vol_rat[val] > 1.3) & ta).sum(1) / ta.sum(1).clip(lower=1.0)
        rel5[th] = C[val].pct_change(5).mean(1) - nk_r5
        rk = R[val].where(ta).rank(axis=1, ascending=True)
        for tk in val:
            w_th6_1d[tk] += np.where((burst >= 0.40) & (rk[tk] <= 2) & ta[tk], 0.5, 0.0)
    w_th6 = sum(w_th6_1d.div(w_th6_1d.sum(1).clip(lower=1.0), 0).shift(k).fillna(0.0) for k in range(5)) / 5.0
    sig5 = ((rel5.rank(axis=1, ascending=False) <= 2) & (rel5 > 0.01)).astype(float)
    w_th5_t = sum(sig5.div(sig5.sum(1).clip(lower=1.0), 0).shift(k).fillna(0.0) for k in range(20)) / 20.0
    w_th5 = pd.DataFrame(0.0, index=C.index, columns=th_tks)
    for th, tks in JP_THEMES.items():
        val = [t for t in tks if t in C.columns]
        ta = C[val].notna()
        na = ta.sum(1).clip(lower=1.0)
        for tk in val:
            w_th5[tk] += np.where(ta[tk], w_th5_t[th] / na, 0.0)

    # 5) ★ SE11_Near52w20d
    n52 = C[JP30] / H[JP30].rolling(252, min_periods=120).max()
    c11 = alive[JP30] & (C[JP30] > ma100[JP30]) & (n52 > 0.88)
    r11 = (1.0 / v20[JP30]).where(n52.where(c11).rank(axis=1, ascending=False) <= 6, 0.0)
    w_se11 = sum(r11.div(r11.sum(1).clip(lower=1.0), 0).shift(k).fillna(0.0) for k in range(20)) / 20.0

    mats = {"ST25_IBS5d": w25, "TH6_ThemeLag5d": w_th6, "TH5_Top2Theme20": w_th5, "MF8_FlowShare5d": w_mf8, "SE11_Near52w20d": w_se11}
    mult = w_us_mild if use_us_mild_brake else 1.0
    net_w: Dict[str, float] = {}
    for en, em in mats.items():
        ew = JP_V3_WEIGHTS[en] * mult
        for tk, val in em.iloc[-1].items():
            if np.isfinite(val) and val > 1e-4:
                net_w[tk] = net_w.get(tk, 0.0) + ew * float(val)

    orders = []
    jp_prices_jpy: Dict[str, float] = {}
    jp_missing_tickers: List[str] = []
    for tk in all_stocks:
        if tk in C.columns and not C[tk].dropna().empty:
            jp_prices_jpy[tk] = round(float(C[tk].dropna().iloc[-1]), 1)
        else:
            jp_missing_tickers.append(tk)

    # 全50銘柄・毎日生スコアログ (新V3.0 ライブ断面 RankIC 自動採点用: 買付ゼロ銘柄も含め全日保存)
    n52_all = C[all_stocks] / H[all_stocks].rolling(252, min_periods=120).max()
    mom20_all = C[all_stocks].pct_change(20)
    jp_date_str = str(C.index[-1].date())
    jp_all_scores: List[Dict[str, Any]] = []
    for tk in all_stocks:
        if tk not in jp_prices_jpy:
            continue
        c_last = float(jp_prices_jpy[tk])
        ibs_v = float(ibs[tk].iloc[-1]) if tk in ibs.columns and np.isfinite(ibs[tk].iloc[-1]) else np.nan
        n52_v = float(n52_all[tk].iloc[-1]) if tk in n52_all.columns and np.isfinite(n52_all[tk].iloc[-1]) else np.nan
        m20_v = float(mom20_all[tk].iloc[-1]) if tk in mom20_all.columns and np.isfinite(mom20_all[tk].iloc[-1]) else np.nan
        mf_v = float(mom_f[tk].iloc[-1]) if tk in mom_f.columns and np.isfinite(mom_f[tk].iloc[-1]) else np.nan
        w_st25_v = float(w25[tk].iloc[-1]) if tk in w25.columns and np.isfinite(w25[tk].iloc[-1]) else 0.0
        w_mf8_v = float(w_mf8[tk].iloc[-1]) if tk in w_mf8.columns and np.isfinite(w_mf8[tk].iloc[-1]) else 0.0
        w_th6_v = float(w_th6[tk].iloc[-1]) if tk in w_th6.columns and np.isfinite(w_th6[tk].iloc[-1]) else 0.0
        w_th5_v = float(w_th5[tk].iloc[-1]) if tk in w_th5.columns and np.isfinite(w_th5[tk].iloc[-1]) else 0.0
        w_se11_v = float(w_se11[tk].iloc[-1]) if tk in w_se11.columns and np.isfinite(w_se11[tk].iloc[-1]) else 0.0
        jp_all_scores.append({
            "date": jp_date_str,
            "ticker": tk,
            "close": c_last,
            "blend_weight": round(float(net_w.get(tk, 0.0)), 5),
            "w_st25": round(w_st25_v, 5),
            "w_mf8": round(w_mf8_v, 5),
            "w_th6": round(w_th6_v, 5),
            "w_th5": round(w_th5_v, 5),
            "w_se11": round(w_se11_v, 5),
            "neg_ibs": round(-ibs_v, 4) if np.isfinite(ibs_v) else None,
            "near52w": round(n52_v, 4) if np.isfinite(n52_v) else None,
            "mf8_flow": round(mf_v, 5) if np.isfinite(mf_v) else None,
            "mom_20d": round(m20_v, 5) if np.isfinite(m20_v) else None,
        })

    for tk, w in sorted(net_w.items(), key=lambda kv: kv[1], reverse=True):
        if w < 0.008:
            continue
        px = float(C[tk].iloc[-1])
        amt = jp_capital_jpy * w
        orders.append({
            "ticker": tk, "last_price": round(px, 1), "weight": round(w, 4),
            "target_jpy": round(amt), "shares_100": int((amt / px) // 100 * 100) if px > 0 else 0,
        })

    return {
        "jp_data_date": jp_date_str,
        "n225_close": round(float(C["^N225"].dropna().iloc[-1]), 1),
        "invested_w": round(sum(net_w.values()), 4),
        "cash_w": round(max(0.0, 1.0 - sum(net_w.values())), 4),
        "net_weights": {k: round(v, 4) for k, v in sorted(net_w.items(), key=lambda kv: kv[1], reverse=True) if v >= 0.008},
        "jp_orders": orders,
        "jp_prices_jpy": jp_prices_jpy,
        "jp_missing_tickers": jp_missing_tickers,
        "jp_all_scores": jp_all_scores,
        "ohlc_jp": _build_ohlc_snapshot(O, H, L, C, v20, all_stocks, "JPY", V=V, usdjpy=1.0),
        "jp_waterfill_2027_monitor": _compute_waterfill_weights(R[JP30], kappa_bits=1.0),
    }


# ------------------------------------------------------------------------------
# 5. 自動売買システム向け 統一エントリポイント ＆ リアルタイム約定ロガー
# ------------------------------------------------------------------------------
def get_v3_target_portfolio(
    us_capital_jpy: float = 3_500_000,
    cta_capital_jpy: float = 1_500_000,
    hrp14_capital_jpy: float = 2_000_000,
    jp_capital_jpy: float = 3_000_000,
    use_jp_us_mild_brake: bool = False,
    save_files: bool = True,
) -> Dict[str, Any]:
    """全V3.0ターゲット発注票を生成し、Drive/ローカルのJSON＆履歴CSVへ自動保存する。"""
    now_jst = datetime.now(JST).strftime("%Y-%m-%d %H:%M:%S JST")
    gl = compute_global_v3_targets(us_capital_jpy, cta_capital_jpy, hrp14_capital_jpy)
    jp = compute_jp_v3_targets(jp_capital_jpy, w_us_mild=gl["r04"]["w_r04_jp_mild"], use_us_mild_brake=use_jp_us_mild_brake)

    payload: Dict[str, Any] = {
        "version": "V3.0_2026-12-08",
        "timestamp_jst": now_jst,
        "us_data_date": gl["data_date"],
        "jp_data_date": jp["jp_data_date"],
        "usdjpy": gl["usdjpy"],
        "n225_close": jp["n225_close"],
        "r04_state": gl["r04"],
        "us_orders": gl["us_orders"],
        "us_r04_cta_orders": gl["us_r04_cta_orders"],
        "cta_orders": gl["cta_orders"],
        "exec_signals": gl.get("exec_signals", {}),
        "hrp14_orders": gl["hrp14_orders"],
        "hrp14_usd_hedge_frac": gl["hrp14_usd_hedge_frac"],
        "jp_orders": jp["jp_orders"],
        "jp_net_weights": jp["net_weights"],
        "jp_invested_w": jp["invested_w"],
        "jp_cash_w": jp["cash_w"],
        "extra_prices_usd": gl["extra_prices_usd"],
        "jp_prices_jpy": jp["jp_prices_jpy"],
        "us_missing_tickers": gl.get("us_missing_tickers", []),
        "jp_missing_tickers": jp.get("jp_missing_tickers", []),
        "ohlc_snapshot": {**gl.get("ohlc_us", {}), **jp.get("ohlc_jp", {})},
        "monitors_2027": {**gl["monitors_2027"], "jp_waterfill_top": dict(list(jp["jp_waterfill_2027_monitor"].items())[:5])},
    }

    if save_files:
        # 新V3.0 日本株5本柱: 全50銘柄・毎日生スコアをリポジトリ data/v3_jp5_scores_log.csv へ永続保存 (ライブRankIC用)
        scores_rows = jp.get("jp_all_scores") or []
        if scores_rows:
            try:
                repo_data_dir = Path(__file__).resolve().parent.parent / "data"
                repo_data_dir.mkdir(parents=True, exist_ok=True)
                v3_scores_csv = repo_data_dir / "v3_jp5_scores_log.csv"
                new_sc_df = pd.DataFrame(scores_rows)
                if v3_scores_csv.exists():
                    old_sc_df = pd.read_csv(v3_scores_csv)
                    old_sc_df = old_sc_df[old_sc_df["date"].astype(str) != str(jp["jp_data_date"])]
                    out_sc_df = pd.concat([old_sc_df, new_sc_df], ignore_index=True)
                else:
                    out_sc_df = new_sc_df
                out_sc_df.to_csv(v3_scores_csv, index=False, encoding="utf-8-sig")
            except Exception as e:
                print(f"[WARN] v3_jp5_scores_log save failed: {e}")

        out_dir = resolve_live_v3_dir()
        json_path = out_dir / "latest_v3_signals.json"
        save_payload = {k: v for k, v in payload.items() if k not in ("extra_prices_usd", "jp_prices_jpy", "ohlc_snapshot")}
        json_path.write_text(json.dumps(save_payload, ensure_ascii=False, indent=2), encoding="utf-8")

        hist_csv = out_dir / "signal_history_v3.csv"
        row = pd.DataFrame([{
            "timestamp_jst": now_jst,
            "us_data_date": gl["data_date"],
            "jp_data_date": jp["jp_data_date"],
            "usdjpy": gl["usdjpy"],
            "n225_close": jp["n225_close"],
            "w_r04_us": gl["r04"]["w_r04_us"],
            "w_r04_jp_mild": gl["r04"]["w_r04_jp_mild"],
            "q06_eq_target": gl["monitors_2027"]["q06_eq_target"],
            "sheaf_frust": gl["monitors_2027"]["sheaf_frustration_lmin"],
            "jp_invested_w": jp["invested_w"],
            "payload_json": json.dumps(save_payload, ensure_ascii=False),
        }])
        if hist_csv.exists():
            old_h = pd.read_csv(hist_csv)
            if "us_data_date" in old_h.columns and "jp_data_date" in old_h.columns:
                mask = (old_h["us_data_date"].astype(str) == gl["data_date"]) & (old_h["jp_data_date"].astype(str) == jp["jp_data_date"])
                old_h = old_h[~mask]
            pd.concat([old_h, row], ignore_index=True).to_csv(hist_csv, index=False, encoding="utf-8-sig")
        else:
            row.to_csv(hist_csv, index=False, encoding="utf-8-sig")
        print(f"[StockML V3.0 Saved] JSON -> {json_path} | CSV -> {hist_csv}")

    return payload


def log_execution_fill(
    ticker: str,
    side: str,
    qty: float,
    fill_price: float,
    expected_price: float,
    sleeve: str = "JP_V3",
    note: str = "",
) -> Path:
    """リアルタイム自動売買の約定結果と実測スリッページ(bps)を永続記録する。"""
    out_dir = resolve_live_v3_dir()
    fill_csv = out_dir / "live_trade_fills_v3.csv"
    sign = 1.0 if side.upper() == "BUY" else -1.0
    slip_bps = sign * (fill_price - expected_price) / max(expected_price, 1e-8) * 10000.0
    row = pd.DataFrame([{
        "timestamp_jst": datetime.now(JST).strftime("%Y-%m-%d %H:%M:%S JST"),
        "sleeve": sleeve,
        "ticker": ticker,
        "side": side.upper(),
        "qty": qty,
        "expected_price": expected_price,
        "fill_price": fill_price,
        "slippage_bps": round(slip_bps, 2),
        "note": note,
    }])
    if fill_csv.exists():
        pd.concat([pd.read_csv(fill_csv), row], ignore_index=True).to_csv(fill_csv, index=False, encoding="utf-8-sig")
    else:
        row.to_csv(fill_csv, index=False, encoding="utf-8-sig")
    return fill_csv
