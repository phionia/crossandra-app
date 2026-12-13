# ==============================================================================
# 日曜ワンクリック統合実戦ダッシュボード V3.0
# [StockML 本番1軍 × Stage2単独昇格 R-04(L=3)米国株単層装甲 × 厳選14本因果HRP × Crossandra V3.0/V3.5]
#
# 【2026-12-08 V2.0 -> V3.0 正式昇格アップグレード (Phase I〜VII 全310+試行の頂点)】
#   - 米国株2柱の装甲を「旧4層平均×MOT重ね掛け(Bode水床効果で2026劣後)」から、
#     Stage 2 2026未見1発突破・単独昇格の『R-04(L=3, λJ=2.5) 標準化2変数 Persistence-IG-SSM』
#     の【米国株単層適用】へ刷新 (GM4 16-25 SR+1.13->+1.25 / 2026 SR+0.34->+0.36 DD-17.0%->-15.2% / 19Y +0.80->+0.91)。
#   - 2027+ ペーパー監視パネル (非侵襲・実発注未干渉) を併記:
#     ① Q-06b マクロ先行3指標 (DBC/GLD × HYG/LQD × DGS10-2) 推奨株比率
#     ② M6-C v2 Sheaf 直交フラストレーション警戒値
#     ③ SF-EDET-KELLY v2.0 稼働監視アラート
# ==============================================================================

from __future__ import annotations

import json
import sys
import warnings
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Dict, List, Tuple

import numpy as np
import pandas as pd
import yfinance as yf
from scipy.cluster.hierarchy import leaves_list, linkage
from scipy.spatial.distance import squareform

warnings.filterwarnings("ignore", category=FutureWarning)
warnings.filterwarnings("ignore", category=UserWarning, module="yfinance")
JST = timezone(timedelta(hours=9))


def _resolve_stock_root() -> Path:
    colab_drive = Path("/content/drive/MyDrive")
    root = (colab_drive / "StockML_Lab") if colab_drive.exists() else Path("./StockML_Lab")
    (root / "masters").mkdir(parents=True, exist_ok=True)
    return root


STOCK_LAB_ROOT = _resolve_stock_root()
LIVE_LOG_CSV = STOCK_LAB_ROOT / "masters" / "live_paper_signal_log.csv"


# ==============================================================================
# 0. 共通ユーティリティ (FRED取得・因果HRP・物理装甲計算)
# ==============================================================================
def _fetch_fred_series(series_id: str, index: pd.DatetimeIndex) -> pd.Series:
    url = f"https://fred.stlouisfed.org/graph/fredgraph.csv?id={series_id}"
    try:
        df = pd.read_csv(url)
        dt = pd.to_datetime(df.iloc[:, 0], errors="coerce")
        val = pd.to_numeric(df.iloc[:, 1], errors="coerce")
        s = pd.Series(val.values, index=dt).dropna()
        return s.reindex(index).ffill()
    except Exception:
        return pd.Series(np.nan, index=index)


def _deadband_series(w_s: pd.Series, band: float = 0.08) -> pd.Series:
    a = np.asarray(w_s.values, dtype=np.float64)
    o = np.empty_like(a)
    c = a[0] if len(a) else 1.0
    for i in range(len(a)):
        if np.isfinite(a[i]) and abs(a[i] - c) >= band:
            c = a[i]
        o[i] = c
    return pd.Series(o, index=w_s.index)


def _compute_r04_l3_armor(price_s: pd.Series, floor: float = 0.35, lam_j: float = 2.5, L_p: int = 3) -> Tuple[float, float]:
    """
    ★ Stage 2 単独昇格 (PROMOTE): R-04 標準化2変数 Persistence-IG-SSM (L=3, λJ=2.5, DB=0.08)
    学習ゼロ・VIX不要・切断不変性 0.00e+00。最新日の (p_pers_crisis, w_r04_l3) を返す。
    """
    r_s = price_s.pct_change().fillna(0.0)
    rv20 = (r_s.rolling(20, min_periods=10).std() * np.sqrt(252.0)).fillna(0.15)
    o1 = (r_s / r_s.rolling(60, min_periods=20).std().clip(lower=0.004).fillna(0.012)).clip(-4.0, 4.0).fillna(0.0).values
    o2 = ((rv20 - rv20.rolling(252, min_periods=60).mean()) / rv20.rolling(252, min_periods=60).std().clip(lower=0.015)).clip(-3.0, 4.0).fillna(0.0).values
    obs2 = np.column_stack([o1, o2])
    C2 = np.array([[+0.15, -0.5], [-0.45, +1.8]])
    V = np.zeros(2)
    pis = np.zeros((len(r_s), 2))
    for t in range(len(r_s)):
        ell = np.minimum(np.sum((obs2[t][None, :] - C2) ** 2, axis=1), 9.0)
        Vn = np.array([
            ell[k] + min(V[0] + (lam_j if k != 0 else 0.0), V[1] + (lam_j if k != 1 else 0.0))
            for k in range(2)
        ])
        V = Vn - Vn.min()
        ex = np.exp(-V / 2.0)
        pis[t] = ex / ex.sum()
    p_p = np.array([0.0 if t < L_p else float(np.min(pis[t - L_p + 1:t + 1, 1])) for t in range(len(r_s))])
    w_s = _deadband_series(pd.Series(np.clip(1.0 - (1.0 - floor) * p_p, floor, 1.0), index=r_s.index), 0.08)
    return float(p_p[-1]), float(w_s.iloc[-1])


def _compute_sheaf_frustration(px: pd.DataFrame) -> float:
    """2027+ ペーパー監視用: M6-C v2 符号付き正規化 Sheaf Harary フラストレーション λ_min(Δ_F^norm)"""
    cols = [c for c in ["SPY", "EFA", "EEM", "EWJ", "TLT", "IEF", "HYG", "LQD", "GLD", "DBC", "XLK", "XLF", "XLU"] if c in px.columns]
    if len(cols) < 6 or len(px) < 65:
        return 0.0
    win = px[cols].pct_change().replace([np.inf, -np.inf], 0.0).fillna(0.0).iloc[-60:].values
    corr = np.nan_to_num(np.corrcoef(win.T), nan=0.0)
    np.fill_diagonal(corr, 1.0)
    ac = np.abs(corr)
    np.fill_diagonal(ac, 0.0)
    A = np.maximum(0.0, np.tanh(ac / 0.4) - np.tanh(0.25 / 0.4))
    W_s = A * np.sign(corr)
    deg = A.sum(1)
    inv_sd = np.where(deg > 1e-8, 1.0 / np.sqrt(np.maximum(deg, 1e-8)), 0.0)
    L_norm = np.eye(len(cols)) - (inv_sd[:, None] * W_s * inv_sd[None, :])
    return float(np.clip(np.linalg.eigvalsh(L_norm)[0], 0.0, 1.0))


def _compute_spd_armor(px: pd.DataFrame) -> Tuple[float, float]:
    """情報幾何学 SPD多様体 5資産 [SPY, TLT, HYG, GLD, JPY=X] 20日 vs 252日 リーマン距離"""
    cols = ["SPY", "TLT", "HYG", "GLD", "JPY=X"]
    r = px[cols].pct_change().replace([np.inf, -np.inf], 0.0).fillna(0.0)
    n = len(r)
    dists = np.full(n, np.nan)
    eps = 1e-6 * np.eye(len(cols))
    for i in range(252, n):
        s20 = np.cov(r.iloc[i - 20:i].values.T) + eps
        s252 = np.cov(r.iloc[i - 252:i].values.T) + eps
        try:
            eig = np.linalg.eigvalsh(np.linalg.solve(s252, s20))
            eig = np.clip(eig, 1e-8, None)
            dists[i] = float(np.sqrt(np.sum(np.log(eig) ** 2)))
        except np.linalg.LinAlgError:
            pass
    ds = pd.Series(dists, index=px.index).ffill()
    z_s = (ds - ds.rolling(252, min_periods=60).mean()) / ds.rolling(252, min_periods=60).std().clip(lower=1e-4)
    z_now = float(z_s.iloc[-1]) if np.isfinite(z_s.iloc[-1]) else 0.0
    w_spd = float(np.clip(1.0 - 0.25 * max(z_now - 1.0, 0.0), 0.35, 1.0))
    return z_now, w_spd


def _compute_koopman_armor(px: pd.DataFrame) -> Tuple[float, float, float]:
    """クープマン作用素 Rolling Ridge-EDMD 2軸装甲 (振動×相転移・60日窓)"""
    r_spy = px["SPY"].pct_change().fillna(0.0)
    feat = pd.DataFrame({
        "r1": r_spy,
        "r5": px["SPY"].pct_change(5).fillna(0.0),
        "r20": px["SPY"].pct_change(20).fillna(0.0),
        "v10": (r_spy.rolling(10).std() * np.sqrt(252.0)).fillna(0.15),
        "cred": (px["HYG"] / px["TLT"]).pct_change(10).fillna(0.0),
    }, index=px.index)
    mu = feat.rolling(60, min_periods=20).mean()
    sd = feat.rolling(60, min_periods=20).std().clip(lower=1e-5)
    z = ((feat - mu) / sd).clip(-3.0, 3.0).fillna(0.0).values
    n = len(z)
    psi = np.hstack([np.ones((n, 1)), z, np.tanh(z), z ** 2])
    eye_m = 2.0 * np.eye(psi.shape[1])

    osc_arr = np.full(n, np.nan)
    trn_arr = np.full(n, np.nan)
    # 過去320営業日を5営業日刻み＋最終日で評価（高速かつ252日分位を正確に確保）
    eval_pts = list(range(max(65, n - 320), n - 1, 5)) + [n - 1]
    for i in eval_pts:
        X = psi[i - 60:i - 1]
        Y = psi[i - 59:i]
        try:
            K = np.linalg.solve(X.T @ X + eye_m, X.T @ Y)
            eig = np.linalg.eigvals(K)
            mag = np.abs(eig)
            osc_m = (mag > 0.35) & (mag < 1.05) & (np.abs(eig.imag) > 0.05)
            osc_arr[i] = float(np.mean(np.abs(eig.imag[osc_m]))) if osc_m.any() else 0.0
            neg_r = float(np.sum(np.maximum(0.0, -eig.real)))
            gap = float(1.0 - np.sort(mag)[-2]) if len(mag) >= 2 else 0.0
            trn_arr[i] = neg_r + max(0.0, gap)
        except np.linalg.LinAlgError:
            pass
    osc_s = pd.Series(osc_arr, index=px.index).ffill().fillna(0.0)
    trn_s = pd.Series(trn_arr, index=px.index).ffill().fillna(0.0)
    osc_p = float(osc_s.rolling(252, min_periods=60).rank(pct=True).iloc[-1])
    trn_p = float(trn_s.rolling(252, min_periods=60).rank(pct=True).iloc[-1])
    w_koop = float(np.clip(
        (1.0 - 0.55 * max(osc_p - 0.5, 0.0) * 2.0) * (1.0 - 0.65 * max(trn_p - 0.5, 0.0) * 2.0),
        0.20, 1.0,
    ))
    return osc_p, trn_p, w_koop


def _compute_hurst_vr_armor(price_s: pd.Series, win: int = 90) -> Tuple[float, float]:
    """分散比ベース ハースト指数 H_VR (90日窓・H < 0.50 の平均回帰レンジで連続減衰)"""
    lp = np.log(price_s.clip(lower=1e-4)).values[-win:]
    lags = np.array([2, 5, 10, 20])
    log_l = np.log(lags)
    x_c = log_l - log_l.mean()
    vars_q = np.array([np.var(lp[q:] - lp[:-q]) + 1e-12 for q in lags])
    y = 0.5 * np.log(vars_q)
    h_hat = float(np.clip(np.sum(x_c * (y - y.mean())) / np.sum(x_c ** 2), 0.10, 0.90))
    w_hurst = float(np.clip(1.0 - 2.2 * max(0.50 - h_hat, 0.0), 0.30, 1.0))
    return h_hat, w_hurst


def _hrp_weights_from_df(ret_win: pd.DataFrame) -> pd.Series:
    cols = list(ret_win.columns)
    n = len(cols)
    if n <= 1:
        return pd.Series(np.ones(n) / max(n, 1), index=cols)
    cov = ret_win.cov().values
    corr = np.clip(ret_win.corr().fillna(0.0).values, -1.0, 1.0)
    np.fill_diagonal(corr, 1.0)
    dist = np.sqrt(np.maximum(0.0, 0.5 * (1.0 - corr)))
    np.fill_diagonal(dist, 0.0)
    dist = 0.5 * (dist + dist.T)
    order = list(leaves_list(linkage(squareform(dist, checks=False), method="single")))
    w = np.ones(n, dtype=float)
    clusters = [order]
    while clusters:
        nxt = []
        for cl in clusters:
            if len(cl) <= 1:
                continue
            mid = len(cl) // 2
            for s_cl in (cl[:mid], cl[mid:]):
                if len(s_cl) > 1:
                    nxt.append(s_cl)
            c0, c1 = cl[:mid], cl[mid:]

            def _cvar(ix):
                sc = cov[np.ix_(ix, ix)]
                iv = 1.0 / np.clip(np.diag(sc), 1e-10, None)
                iv /= iv.sum()
                return float(iv @ sc @ iv)

            v0, v1 = _cvar(c0), _cvar(c1)
            a = 1.0 - v0 / max(v0 + v1, 1e-12)
            w[c0] *= a
            w[c1] *= (1.0 - a)
        clusters = nxt
    w /= max(w.sum(), 1e-12)
    return pd.Series(w, index=cols)


# ==============================================================================
# 1. 厳選14本スモールエッジ 因果Rolling 252日HRP ＆ MOT相関崩壊ブレーキ
# ==============================================================================
def compute_14sleeve_hrp_and_mot(m: pd.DataFrame) -> Dict:
    """厳選14本（円無ヘッジ11本＋為替ヘッジ3本）の最新日次リターン・HRP配分・MOT崩壊比を計算"""
    idx = m.index
    is_m = pd.Series(idx.to_period("M"), index=idx).ne(pd.Series(idx.to_period("M"), index=idx).shift(1)).fillna(True)
    iso_w = idx.isocalendar().week.to_numpy()
    is_w = pd.Series(iso_w, index=idx).ne(pd.Series(iso_w, index=idx).shift(1)).fillna(True)

    irx = m["^IRX"].clip(0.0, 10.0).fillna(0.0) / 100.0 if "^IRX" in m.columns else pd.Series(0.04, index=idx)
    h_cost = (irx / 252.0).shift(1).fillna(0.0)

    etfs = [
        "SPY", "EFA", "EEM", "EWJ", "EWH", "TLT", "IEF", "SHY", "GLD", "SLV", "DBC", "USO",
        "VNQ", "DVY", "BRK-B", "IWM", "LQD", "HYG", "XLK", "XLF", "XLE", "XLV", "XLI", "XLP", "XLU",
    ]
    p_u = m[etfs]
    r_u = p_u.pct_change().replace([np.inf, -np.inf], 0.0).fillna(0.0)
    r_h = r_u.sub(h_cost, axis=0)
    p_j = p_u.multiply(m["JPY=X"], axis=0)
    r_j = p_j.pct_change().replace([np.inf, -np.inf], 0.0).fillna(0.0)
    v_j20 = (r_j.rolling(20, min_periods=10).std() * np.sqrt(252.0)).clip(lower=0.04)
    v_u20 = (r_u.rolling(20, min_periods=10).std() * np.sqrt(252.0)).clip(lower=0.04)

    def _run_w(w_raw: pd.DataFrame, r_mat: pd.DataFrame, mask: pd.Series, tv: float = 0.12) -> Tuple[pd.Series, Dict[str, float]]:
        ws = w_raw.where(mask).ffill().shift(1).fillna(0.0)
        ret = (ws * r_mat[w_raw.columns]).sum(axis=1) - ws.diff().abs().sum(axis=1).fillna(0.0) * 0.0005
        rv = (ret.rolling(20, min_periods=10).std() * np.sqrt(252.0)).shift(1).clip(lower=0.03)
        lev = (tv / rv).clip(0.2, 1.5).fillna(1.0)
        # 最新時点の未シフト確定ウェイト（翌営業日の発注ターゲット）
        w_last = w_raw.where(mask).ffill().iloc[-1]
        cur_lev = float(lev.iloc[-1])
        w_dict = {col: float(val * cur_lev) for col, val in w_last.items() if abs(val) > 1e-4}
        return (ret * lev).fillna(0.0), w_dict

    sleeves: Dict[str, pd.Series] = {}
    sleeve_holdings: Dict[str, Dict[str, float]] = {}

    # 1) E9_G10_Carry (高金利通貨バスケット対円・クレジットフィルター付プロキシ)
    fx_cols = [c for c in ["JPY=X", "AUDJPY=X", "GBPJPY=X", "MXNJPY=X"] if c in m.columns]
    cr_z = ((m["HYG"] / m["LQD"]) - (m["HYG"] / m["LQD"]).rolling(60).mean()) / (m["HYG"] / m["LQD"]).rolling(60).std().clip(lower=1e-6)
    e9_on = (cr_z > -1.0).astype(float)
    r_fx_c = m[fx_cols].pct_change().fillna(0.0).mean(axis=1) + (0.025 / 252.0)
    sleeves["E9_G10_Carry"] = (e9_on.shift(1).fillna(1.0) * r_fx_c).fillna(0.0)
    sleeve_holdings["E9_G10_Carry"] = {"FX_G10_CARRY": float(e9_on.iloc[-1])}

    # 2) F3_GEM_DualMom
    m120_spy, m120_efa = p_u["SPY"].pct_change(120), p_u["EFA"].pct_change(120)
    w_f3 = pd.DataFrame(0.0, index=idx, columns=["SPY", "EFA", "IEF"])
    w_f3["SPY"] = np.where((m120_spy > 0) & (m120_spy >= m120_efa), 1.0, 0.0)
    w_f3["EFA"] = np.where((m120_efa > 0) & (m120_efa > m120_spy), 1.0, 0.0)
    w_f3["IEF"] = 1.0 - w_f3["SPY"] - w_f3["EFA"]
    sleeves["F3_GEM_DualMom"], sleeve_holdings["F3_GEM_DualMom"] = _run_w(w_f3, r_j, is_m, 0.12)

    # 3) F4_Commod_Trend
    cmd = ["GLD", "SLV", "DBC", "USO"]
    ok_f4 = (p_u[cmd].pct_change(60) > 0) | (p_u[cmd].pct_change(120) > 0)
    raw_f4 = (1.0 / v_j20[cmd]).where(ok_f4, 0.0)
    w_f4 = raw_f4.div(raw_f4.sum(axis=1).clip(lower=1.0), axis=0)
    w_f4["SHY"] = (1.0 - w_f4.sum(axis=1)).clip(lower=0.0)
    sleeves["F4_Commod_Trend"], sleeve_holdings["F4_Commod_Trend"] = _run_w(w_f4, r_j, is_m, 0.12)

    # 4) F5_Def3_MA200
    d3 = ["XLU", "XLP", "XLV"]
    ok_f5 = p_u[d3] > p_u[d3].rolling(200, min_periods=60).mean()
    raw_f5 = (1.0 / v_j20[d3]).where(ok_f5, 0.0)
    w_f5 = raw_f5.div(raw_f5.sum(axis=1).clip(lower=1.0), axis=0)
    w_f5["SHY"] = (1.0 - w_f5.sum(axis=1)).clip(lower=0.0)
    sleeves["F5_Def3_MA200"], sleeve_holdings["F5_Def3_MA200"] = _run_w(w_f5, r_j, is_m, 0.12)

    # 5) F8_REIT_DualMom
    ok_f8 = p_u["VNQ"].pct_change(120) > 0
    w_f8 = pd.DataFrame({"VNQ": np.where(ok_f8, 1.0, 0.0), "IEF": np.where(ok_f8, 0.0, 1.0)}, index=idx)
    sleeves["F8_REIT_DualMom"], sleeve_holdings["F8_REIT_DualMom"] = _run_w(w_f8, r_j, is_m, 0.12)

    # 6) F9_Asia_EM_Mom
    ae = ["EEM", "EWJ", "EWH"]
    ok_f9 = p_u[ae] > p_u[ae].rolling(120, min_periods=40).mean()
    raw_f9 = (1.0 / v_j20[ae]).where(ok_f9, 0.0)
    w_f9 = raw_f9.div(raw_f9.sum(axis=1).clip(lower=1.0), axis=0)
    w_f9["SHY"] = (1.0 - w_f9.sum(axis=1)).clip(lower=0.0)
    sleeves["F9_Asia_EM_Mom"], sleeve_holdings["F9_Asia_EM_Mom"] = _run_w(w_f9, r_j, is_m, 0.12)

    # 7) F10_SPD_Swap (SPY/TLT/GLD リスクパリティ)
    rp3 = ["SPY", "TLT", "GLD"]
    w_f10 = (1.0 / v_j20[rp3]).div((1.0 / v_j20[rp3]).sum(axis=1), axis=0)
    sleeves["F10_SPD_Swap"], sleeve_holdings["F10_SPD_Swap"] = _run_w(w_f10, r_j, is_w, 0.12)

    # 8) G5_Gold_Silver_RV
    gs = np.log((p_u["GLD"] / p_u["SLV"]).clip(lower=1e-4))
    z_gs = ((gs - gs.rolling(120, min_periods=40).mean()) / gs.rolling(120, min_periods=40).std().clip(lower=1e-4)).fillna(0.0)
    pm_i = 0.5 * (p_u["GLD"] / p_u["GLD"].iloc[0]) + 0.5 * (p_u["SLV"] / p_u["SLV"].iloc[0])
    pm_ok = pm_i > pm_i.rolling(120, min_periods=40).mean()
    w_g5 = pd.DataFrame(0.0, index=idx, columns=["GLD", "SLV", "SHY"])
    w_g5["GLD"] = np.where(pm_ok, np.where(z_gs < -0.5, 0.70, np.where(z_gs > 0.5, 0.30, 0.50)), 0.0)
    w_g5["SLV"] = np.where(pm_ok, 1.0 - w_g5["GLD"], 0.0)
    w_g5["SHY"] = np.where(pm_ok, 0.0, 1.0)
    sleeves["G5_Gold_Silver_RV"], sleeve_holdings["G5_Gold_Silver_RV"] = _run_w(w_g5, r_j, is_m, 0.12)

    # 9) G7_Sector_AntiCorr
    sec = ["XLK", "XLF", "XLE", "XLV", "XLI", "XLP", "XLU", "TLT", "GLD"]
    c_spy = r_j[sec].rolling(60, min_periods=20).corr(r_j["SPY"]).clip(0.0, 1.0).fillna(0.5)
    raw_g7 = 1.0 / (v_j20[sec] * (1.0 + c_spy))
    w_g7 = raw_g7.div(raw_g7.sum(axis=1).clip(lower=1e-6), axis=0)
    sleeves["G7_Sector_AntiCorr"], sleeve_holdings["G7_Sector_AntiCorr"] = _run_w(w_g7, r_j, is_w, 0.12)

    # 10) G8_Cyclical_Barometer
    cyc = (((p_u["XLI"] / p_u["GLD"]).pct_change(60) > 0).astype(int) +
           ((p_u["DBC"] / p_u["GLD"]).pct_change(60) > 0).astype(int)) >= 1
    w_g8 = pd.DataFrame(0.0, index=idx, columns=["XLI", "XLE", "IWM", "TLT", "GLD", "XLP"])
    for c in ["XLI", "XLE", "IWM"]:
        w_g8[c] = np.where(cyc, 1.0 / 3.0, 0.0)
    for c in ["TLT", "GLD", "XLP"]:
        w_g8[c] = np.where(cyc, 0.0, 1.0 / 3.0)
    sleeves["G8_Cyclical_Barometer"], sleeve_holdings["G8_Cyclical_Barometer"] = _run_w(w_g8, r_j, is_m, 0.12)

    # 11) G10_Downside_Income
    inc = ["DVY", "XLU", "XLP", "VNQ", "LQD", "GLD"]
    sv = np.sqrt((r_j[inc].clip(upper=0.0) ** 2).rolling(60, min_periods=20).mean() * 252.0).clip(lower=0.04)
    ok_g10 = p_u[inc] > p_u[inc].rolling(150, min_periods=60).mean()
    raw_g10 = (1.0 / sv).where(ok_g10, 0.0)
    w_g10 = raw_g10.div(raw_g10.sum(axis=1).clip(lower=1.0), axis=0)
    w_g10["SHY"] = (1.0 - w_g10.sum(axis=1)).clip(lower=0.0)
    sleeves["G10_Downside_Income"], sleeve_holdings["G10_Downside_Income"] = _run_w(w_g10, r_j, is_m, 0.10)

    # 12) H2_Hedged_AntiCorr (為替ヘッジ保険)
    c_u = r_u[sec].rolling(60, min_periods=20).corr(r_u["SPY"]).clip(0.0, 1.0).fillna(0.5)
    raw_h2 = 1.0 / (v_u20[sec] * (1.0 + c_u))
    w_h2 = raw_h2.div(raw_h2.sum(axis=1).clip(lower=1e-6), axis=0)
    sleeves["H2_Hedged_AntiCorr"], sleeve_holdings["H2_Hedged_AntiCorr"] = _run_w(w_h2, r_h, is_w, 0.12)

    # 13) H7_Quality_BRK_Hedged (為替ヘッジ保険)
    qu = ["BRK-B", "XLV", "XLP", "XLU", "DVY"]
    ok_h7 = p_u[qu] > p_u[qu].rolling(200, min_periods=60).mean()
    v_q60 = (r_u[qu].rolling(60, min_periods=20).std() * np.sqrt(252.0)).clip(lower=0.05)
    raw_h7 = (1.0 / v_q60).where(ok_h7, 0.0)
    w_h7 = raw_h7.div(raw_h7.sum(axis=1).clip(lower=1.0), axis=0)
    sleeves["H7_Quality_BRK_Hedged"], sleeve_holdings["H7_Quality_BRK_Hedged"] = _run_w(w_h7, r_h, is_m, 0.12)

    # 14) H10_Seasonality_Hedged (為替ヘッジ保険)
    is_win = pd.Series(idx.month.isin([11, 12, 1, 2, 3, 4]), index=idx)
    wu, su = ["SPY", "IWM", "EFA", "XLI"], ["TLT", "GLD", "XLP", "XLV"]
    ww = (1.0 / v_u20[wu]).div((1.0 / v_u20[wu]).sum(axis=1), axis=0)
    ws_ = (1.0 / v_u20[su]).div((1.0 / v_u20[su]).sum(axis=1), axis=0)
    w_h10 = pd.DataFrame(0.0, index=idx, columns=wu + su)
    for c in wu:
        w_h10[c] = np.where(is_win, ww[c], 0.0)
    for c in su:
        w_h10[c] = np.where(~is_win, ws_[c], 0.0)
    sleeves["H10_Seasonality_Hedged"], sleeve_holdings["H10_Seasonality_Hedged"] = _run_w(w_h10, r_h, is_m, 0.10)

    df_14 = pd.DataFrame(sleeves, index=idx).fillna(0.0)
    hrp_w = _hrp_weights_from_df(df_14.iloc[-252:])
    hrp_ret = (df_14 * hrp_w).sum(axis=1)

    # 全14スリーブの中身をETFティッカー別へ合算（ネッティング）＆為替ヘッジ必要額を計算
    net_alloc: Dict[str, float] = {}
    usd_hedge_frac = 0.0
    for sl_name, sl_w in hrp_w.items():
        h_dict = sleeve_holdings.get(sl_name, {})
        for tk, tk_w in h_dict.items():
            net_alloc[tk] = net_alloc.get(tk, 0.0) + float(sl_w) * float(tk_w)
            if "Hedged" in sl_name and tk != "FX_G10_CARRY":
                usd_hedge_frac += float(sl_w) * float(tk_w)
    # 現金余力があれば JPY_CASH として計上
    tot_w = sum(net_alloc.values())
    if tot_w > 1.0:
        net_alloc = {k: v / tot_w for k, v in net_alloc.items()}
        usd_hedge_frac /= tot_w
    elif tot_w < 0.999:
        net_alloc["JPY_CASH(0%)"] = 1.0 - tot_w
    net_alloc = dict(sorted(net_alloc.items(), key=lambda kv: kv[1], reverse=True))

    # MOT相関崩壊ブレーキ: 3エンジン [米国株代理SPY_JPY, 為替代理USDJPY, 14本HRP] の実ボラ/最悪共単調ボラ比
    eng = pd.DataFrame({
        "CoreProxy": r_j["SPY"],
        "FXProxy": m["JPY=X"].pct_change().fillna(0.0),
        "HRP14": hrp_ret,
    })
    v_sum = float(eng.iloc[-20:].std().sum())
    v_act = float(eng.sum(axis=1).iloc[-20:].std())
    mot_collapse = float(v_act / max(v_sum, 1e-6))
    w_mot = float(np.clip(1.0 - 1.2 * np.clip(mot_collapse - 0.72, 0.0, 0.25), 0.70, 1.0))

    # 外殻 TargetVol 18% スケーラー (3エンジン合成の20日実現ボラ)
    port_rv20 = float(eng.mean(axis=1).iloc[-20:].std() * np.sqrt(252.0))
    tv18_mult = float(np.clip(0.18 / max(port_rv20 * 2.0, 0.06), 0.50, 1.20))

    return {
        "hrp14_weights": hrp_w.sort_values(ascending=False).to_dict(),
        "hrp14_net_alloc": net_alloc,
        "hrp14_usd_hedge_frac": float(usd_hedge_frac),
        "hrp14_vol20": float(hrp_ret.iloc[-20:].std() * np.sqrt(252.0)),
        "mot_collapse": mot_collapse,
        "w_mot": w_mot,
        "tv18_mult": tv18_mult,
    }


# ==============================================================================
# 2. 全マクロ装甲・CTA_NE6_VT12・14本HRP・MOT統合計算
# ==============================================================================
def compute_macro_armors_and_cta() -> Dict:
    tickers = [
        "SPY", "^N225", "HYG", "LQD", "^VIX", "^VIX3M", "^IRX", "JPY=X",
        "AUDJPY=X", "GBPJPY=X", "MXNJPY=X",
        "GLD", "SLV", "DBC", "USO", "TLT", "IEF", "SHY",
        "EFA", "EEM", "EWJ", "EWH", "VNQ", "DVY", "BRK-B", "IWM",
        "XLK", "XLF", "XLE", "XLV", "XLI", "XLP", "XLU",
    ]
    start_dt = (datetime.now() - timedelta(days=750)).strftime("%Y-%m-%d")
    raw = yf.download(tickers, start=start_dt, auto_adjust=True, progress=False, threads=False)["Close"]
    if getattr(raw.index, "tz", None) is not None:
        raw.index = raw.index.tz_localize(None)
    m = raw.ffill().dropna(subset=["SPY", "TLT", "HYG", "GLD", "JPY=X"])
    # 厳格因果: bfill禁止（先頭欠損は未来価格逆流を防ぎNaN維持）
    last_dt = str(m.index[-1].date())

    # (A) 従来2軸装甲 (参考・ログ継続用)
    cr = m["HYG"] / m["LQD"]
    cz_now = float(((cr - cr.rolling(60).mean()) / cr.rolling(60).std().clip(lower=1e-8)).iloc[-1])
    w_cred = float(np.clip(1.0 + 0.25 * min(cz_now + 0.5, 0.0), 0.35, 1.0))
    v_ratio = float(m["^VIX"].iloc[-1] / max(m["^VIX3M"].iloc[-1], 1.0))
    w_vix = float(np.clip(1.0 - 2.0 * max(v_ratio - 1.0, 0.0), 0.35, 1.0))
    w_armor_2axis = min(w_cred, w_vix)

    # (B0) ★★★ V3.0 本番確定・単独昇格 R-04(L=3) Persistence-IG-SSM (米国株単層適用)
    r04_p_crisis, w_r04_l3 = _compute_r04_l3_armor(m["SPY"], floor=0.35, lam_j=2.5, L_p=3)
    w_r04_jp_mild = float(0.70 + 0.30 * (w_r04_l3 - 0.35) / 0.65)

    # (B1) 2027+ ペーパー監視用 (非侵襲): Q-06b マクロ先行3指標 ＆ M6-C v2 Sheafフラストレーション
    dgs10 = _fetch_fred_series("DGS10", m.index).shift(1).fillna(4.0)
    dgs2 = _fetch_fred_series("DGS2", m.index).shift(1).fillna(4.0)
    q06_gr = int(((m["DBC"] / m["GLD"]).pct_change(40).iloc[-1] > 0.0)) if len(m) > 45 else 1
    q06_cr = int(((m["HYG"] / m["LQD"]).pct_change(20).iloc[-1] > 0.0)) if len(m) > 25 else 1
    q06_yc = int((dgs10.iloc[-1] - dgs2.iloc[-1]) > -0.20)
    q06_eq_target = float(0.35 + 0.55 * (q06_gr + q06_cr + q06_yc) / 3.0)
    sheaf_frust = _compute_sheaf_frustration(m)

    # (B2) 旧4軸物理・マクロ装甲 (参考・ログ互換維持用)
    spd_z, w_spd = _compute_spd_armor(m)
    koop_osc, koop_trn, w_koop = _compute_koopman_armor(m)
    hurst_spy, w_hurst_vr = _compute_hurst_vr_armor(m["SPY"], win=90)

    nfci = _fetch_fred_series("NFCI", m.index).shift(5).fillna(0.0)
    stlf = _fetch_fred_series("STLFSI4", m.index).shift(5).fillna(0.0)
    stress_s = 0.5 * nfci + 0.5 * stlf
    stress_now = float(stress_s.iloc[-1])
    stress_chg = float(stress_s.iloc[-1] - stress_s.iloc[-21]) if len(stress_s) > 21 else 0.0
    w_nfci = float(np.clip(1.0 - 0.35 * max(stress_now, 0.0) - 0.50 * max(stress_chg - 0.15, 0.0), 0.25, 1.0))

    w_us_3phys = float(np.clip((w_spd + w_koop + w_hurst_vr) / 3.0, 0.25, 1.0))
    w_us_old4 = float(np.clip((w_spd + w_koop + w_hurst_vr + w_nfci) / 4.0, 0.25, 1.0))
    w_us_final = w_r04_l3  # ★ V3.0 正式昇格: 米国株は R-04(L=3) 単層を本番適用!

    # 日本株レンジブレーキ (ER_20 & Hurst_VR)
    er_n225 = float(abs(m["^N225"].iloc[-1] - m["^N225"].iloc[-21]) / (m["^N225"].diff().abs().iloc[-20:].sum() + 1e-8))
    w_er_n225 = float(np.clip(0.65 + 1.2 * er_n225, 0.65, 1.0))

    # (C) 第4の柱: CTA_NE6_VT12
    cta_risk = ["GLD", "SLV", "DBC", "TLT", "IEF"]
    p_jpy = m[cta_risk + ["SHY"]].multiply(m["JPY=X"], axis=0)
    mom60 = p_jpy.iloc[-1] / p_jpy.iloc[-61] - 1.0
    vol20 = p_jpy.pct_change().rolling(20).std().iloc[-1] * np.sqrt(252.0)
    fx_mom60 = float(m["JPY=X"].iloc[-1] / m["JPY=X"].iloc[-61] - 1.0)
    pos_assets = mom60[cta_risk][mom60[cta_risk] > 0.0].nlargest(2)
    cta_weights: Dict[str, float] = {}
    for a in pos_assets.index:
        v_a = float(vol20[a]) if np.isfinite(vol20[a]) else 0.15
        cta_weights[a] = float(min(0.50, 0.50 * (0.12 / max(v_a, 0.08))))
    rem = 1.0 - sum(cta_weights.values())
    if rem > 1e-6:
        cta_weights["SHY" if fx_mom60 > 0 else "JPY_CASH(0%)"] = rem

    # (D) 厳選14本因果HRP ＆ MOT相関崩壊ブレーキ
    hrp_mot = compute_14sleeve_hrp_and_mot(m)

    return {
        "data_date": last_dt,
        "usdjpy": float(m["JPY=X"].iloc[-1]),
        "credit_z": cz_now, "w_cred": w_cred,
        "vix_ratio": v_ratio, "w_vix": w_vix, "w_armor_2axis": w_armor_2axis,
        "spd_z": spd_z, "w_spd": w_spd,
        "koop_osc": koop_osc, "koop_trn": koop_trn, "w_koop": w_koop,
        "hurst_spy": hurst_spy, "w_hurst_vr": w_hurst_vr,
        "fed_stress": stress_now, "w_nfci": w_nfci,
        "r04_p_crisis": r04_p_crisis, "w_r04_l3": w_r04_l3, "w_r04_jp_mild": w_r04_jp_mild,
        "q06_signals": (q06_gr, q06_cr, q06_yc), "q06_eq_target": q06_eq_target,
        "sheaf_frust": sheaf_frust,
        "w_us_3phys": w_us_3phys, "w_us_old4": w_us_old4, "w_us_final": w_us_final,
        "er_n225": er_n225, "w_er_n225": w_er_n225,
        "fx_mom60": fx_mom60,
        "cta_mom60": {k: float(mom60[k]) for k in cta_risk},
        "cta_weights": cta_weights,
        **hrp_mot,
    }


def load_latest_top_tickers(parquet_path: Path, score_col: str, date_col: str, top_k: int = 10) -> List[str]:
    if not parquet_path.exists():
        return []
    df = pd.read_parquet(parquet_path)
    if score_col not in df.columns or date_col not in df.columns:
        return []
    last_val = df[date_col].max()
    sub = df[df[date_col] == last_val].nlargest(top_k, score_col)
    return [str(t) for t in sub["ticker"].tolist()]


def run_sunday_live_dashboard(
    stock_capital_jpy: float = 5_000_000,
    small_edge_capital_jpy: float = 2_000_000,
    fx_capital_jpy: float = 3_000_000,
    fx_mode: str = "V3_FULL",
    run_fx: bool = True,
    save_log: bool = True,
) -> Dict:
    now_jst = datetime.now(JST).strftime("%Y-%m-%d %H:%M JST")
    mac = compute_macro_armors_and_cta()

    # ★ V3.0 確定配分: 米国株2柱のみへ Stage 2 単独昇格 R-04(L=3) を単層適用 (MOT二重掛けによる過剰減衰を撤廃!)
    w_p1_eff = 0.35 * mac["w_r04_l3"]
    w_p2_eff = 0.30 * mac["w_r04_l3"]
    w_p3_eff = 0.15 * mac["w_er_n225"]
    w_p4_eff = 0.20
    w_cash_buffer = max(0.0, 1.0 - (w_p1_eff + w_p2_eff + w_p3_eff + w_p4_eff))
    eff_small_jpy = small_edge_capital_jpy

    top_p1 = load_latest_top_tickers(
        STOCK_LAB_ROOT / "runs/20261204_019_US_V7_US_AllTimeChamp_DL55_Mom30_Ret15/oos_predictions.parquet",
        "score", "entry_date", top_k=10,
    )
    top_p2 = load_latest_top_tickers(
        STOCK_LAB_ROOT / "masters/us_midpead_clean_champion_oos.parquet",
        "score", "qtr", top_k=20,
    )
    top_p3 = load_latest_top_tickers(
        STOCK_LAB_ROOT / "masters/t4_2h_marathon/expB_jp_micro_ae_st_oos.parquet",
        "score_blend", "entry_date", top_k=10,
    )
    top_p5 = load_latest_top_tickers(
        STOCK_LAB_ROOT / "masters/jp_pead_rd2_quad_oos.parquet",
        "JP_Tri_Blend", "qtr", top_k=20,
    )

    print("=" * 94)
    print(f" 統合日曜実戦ダッシュボード V3.0 [Stage2単独昇格 R-04(L=3)米国株単層 × 14本因果HRP] ({now_jst})")
    print(f" 市場データ最終日: {mac['data_date']} | USD/JPY: {mac['usdjpy']:.2f} 円")
    print("=" * 94)
    print("【1. ★本番昇格装甲 R-04(L=3) ＆ 2027+ペーパー監視センサー】")
    print(f"  ★ [本番米国株単層] R-04(L=3) IG-SSM: 3日持続危機確率 = {mac['r04_p_crisis']:.3f} -> w_r04_l3 = {mac['w_r04_l3']:.2f} (日本株マイルド参考: {mac['w_r04_jp_mild']:.2f})")
    print(f"  [参考・旧4軸平均]  w_us_old4 = {mac['w_us_old4']:.2f} (SPD:{mac['w_spd']:.2f} / Koop:{mac['w_koop']:.2f} / H_VR:{mac['w_hurst_vr']:.2f} / NFCI:{mac['w_nfci']:.2f} / 2軸:{mac['w_armor_2axis']:.2f})")
    print(f"  [参考・MOT/ER]     MOT崩壊比 = {mac['mot_collapse']:.3f} (参考w_mot={mac['w_mot']:.2f}・V3.0非適用) | 日本株 ER_20 = {mac['er_n225']:.3f} -> w_er_n225 = {mac['w_er_n225']:.2f}")
    q_gr, q_cr, q_yc = mac["q06_signals"]
    print(f"  [2027+ペーパー監視] Q-06bマクロ先行(成長{q_gr}/信用{q_cr}/金利{q_yc}) -> 推奨株比 {mac['q06_eq_target']*100:.0f}% | M6-C Sheafフラストレーション λ_min = {mac['sheaf_frust']:.3f}")

    print(f"\n【2. 株式4本柱 本番1軍 今週の実効エクスポージャー (株式コア資金: {stock_capital_jpy:,.0f} 円)】")
    print(f"  第1の柱 US_023A (基本35%)          : {w_p1_eff*100:5.1f}% ({stock_capital_jpy*w_p1_eff:10,.0f} 円)")
    print(f"  第2の柱 US_Mid 23特徴1軍 (基本30%) : {w_p2_eff*100:5.1f}% ({stock_capital_jpy*w_p2_eff:10,.0f} 円)")
    print(f"  第3の柱 JP大型/第5の柱 (基本15%)   : {w_p3_eff*100:5.1f}% ({stock_capital_jpy*w_p3_eff:10,.0f} 円)")
    print(f"  第4の柱 CTA_NE6_VT12 (基本20%)     : {w_p4_eff*100:5.1f}% ({stock_capital_jpy*w_p4_eff:10,.0f} 円)")
    print(f"  装甲退避キャッシュ (円現金/MMF)    : {w_cash_buffer*100:5.1f}% ({stock_capital_jpy*w_cash_buffer:10,.0f} 円)")

    print("\n【3. 第4の柱 CTA_NE6_VT12 今週の発注比率】")
    m_str = " | ".join(f"{k}:{v*100:+.1f}%" for k, v in mac["cta_mom60"].items())
    print(f"  60日モメンタム: {m_str} | USDJPY60d:{mac['fx_mom60']*100:+.1f}%")
    for asset, w in mac["cta_weights"].items():
        amt = stock_capital_jpy * w_p4_eff * w
        print(f"  -> {asset:<14}: CTA枠の {w*100:5.1f}% (全体 {w_p4_eff*w*100:4.1f}% / {amt:10,.0f} 円)")

    print(f"\n【4. 第3のエンジン: 厳選14本スモールエッジ 因果252日HRP (実効枠: {eff_small_jpy:,.0f} 円 / 20日Vol: {mac['hrp14_vol20']*100:.1f}%)】")
    for sl_name, sw in mac["hrp14_weights"].items():
        print(f"  -> {sl_name:<24s}: {sw*100:5.1f}% ({eff_small_jpy*sw:9,.0f} 円)")

    # 前回ログから合算ETF比率を読み込んで ±2.0% デッドバンド判定
    prev_net: Dict[str, float] = {}
    if LIVE_LOG_CSV.exists():
        try:
            old_df = pd.read_csv(LIVE_LOG_CSV)
            if "net_etf_alloc_json" in old_df.columns and old_df["net_etf_alloc_json"].dropna().shape[0] > 0:
                prev_net = json.loads(str(old_df["net_etf_alloc_json"].dropna().iloc[-1]))
        except Exception:
            prev_net = {}

    deadband = 0.02
    print(f"\n【4.5 14本HRP → 証券口座用 ETF/FXティッカー別 合算発注票 (前回比 ±{deadband*100:.0f}%未満は据置)】")
    all_tks = list(mac["hrp14_net_alloc"].keys())
    for k_old in prev_net:
        if k_old not in all_tks and prev_net[k_old] >= 0.01:
            all_tks.append(k_old)
    for tk in all_tks:
        cur_w = float(mac["hrp14_net_alloc"].get(tk, 0.0))
        old_w = float(prev_net.get(tk, 0.0))
        diff_w = cur_w - old_w
        if cur_w < 0.005 and abs(diff_w) < deadband:
            continue
        if not prev_net:
            action = "初回構築"
        elif abs(diff_w) < deadband:
            action = "据置(DB内)"
        else:
            action = f"{'BUY ' if diff_w > 0 else 'SELL'}({diff_w*100:+4.1f}%)"
        print(f"  -> {tk:<16s}: {cur_w*100:5.1f}% ({eff_small_jpy*cur_w:9,.0f} 円) | 前回比 {diff_w*100:+5.1f}% -> {action}")
    hedge_jpy = eff_small_jpy * mac["hrp14_usd_hedge_frac"]
    print(f"  ※ 為替ヘッジ保険(H2/H7/H10)相当 USD/JPY売ヘッジ目安: {mac['hrp14_usd_hedge_frac']*100:4.1f}% ({hedge_jpy:,.0f} 円分)")

    print("\n【5. 各柱の最新アーカイブ上位銘柄 (参考)】")
    if top_p1: print(f"  第1の柱 US_019 Top10     : {', '.join(top_p1[:10])}")
    if top_p2: print(f"  第2の柱 US_Mid 23特徴1軍 : {', '.join(top_p2[:10])} ...")
    if top_p3: print(f"  第3の柱 JP大型 Top10     : {', '.join(top_p3[:10])}")
    if top_p5: print(f"  第5の柱 JP_PEAD TriBlend : {', '.join(top_p5[:10])} ...")
    print("=" * 94)

    fx_res = None
    if run_fx:
        for p_cand in [
            Path(__file__).resolve().parent,
            Path("/content/drive/MyDrive/Crossandra_FX_Lab"),
            Path("/content/drive/MyDrive/StockML_Lab"),
            Path("/content"),
        ]:
            if p_cand.exists() and str(p_cand) not in sys.path:
                sys.path.insert(0, str(p_cand))
        try:
            try:
                from engine.crossandra_v3 import run_crossandra_v3_signal
            except ImportError:
                from crossandra_v3 import run_crossandra_v3_signal
            fx_res = run_crossandra_v3_signal(capital_jpy=fx_capital_jpy, mode=fx_mode, save_log=save_log)
        except Exception as e:
            print(f"[FX V3.0 スキップ] {e}")

    top3_hrp = ", ".join(f"{k}:{v*100:.1f}%" for k, v in list(mac["hrp14_weights"].items())[:3])
    row = {
        "timestamp_jst": now_jst,
        "data_date": mac["data_date"],
        "usdjpy": round(mac["usdjpy"], 3),
        "credit_z": round(mac["credit_z"], 3),
        "vix_ratio": round(mac["vix_ratio"], 3),
        "w_armor_2axis": round(mac["w_armor_2axis"], 3),
        "w_spd": round(mac["w_spd"], 3),
        "w_koop": round(mac["w_koop"], 3),
        "hurst_spy": round(mac["hurst_spy"], 3),
        "w_hurst_vr": round(mac["w_hurst_vr"], 3),
        "w_nfci": round(mac["w_nfci"], 3),
        "r04_p_crisis": round(mac["r04_p_crisis"], 4),
        "w_r04_l3": round(mac["w_r04_l3"], 3),
        "q06_eq_target": round(mac["q06_eq_target"], 3),
        "sheaf_frust": round(mac["sheaf_frust"], 4),
        "w_us_final": round(mac["w_us_final"], 3),
        "mot_collapse": round(mac["mot_collapse"], 3),
        "w_mot": round(mac["w_mot"], 3),
        "w_p1_eff": round(w_p1_eff, 4),
        "w_p2_eff": round(w_p2_eff, 4),
        "w_p3_eff": round(w_p3_eff, 4),
        "w_p4_eff": round(w_p4_eff, 4),
        "w_cash_buffer": round(w_cash_buffer, 4),
        "cta_alloc": str(mac["cta_weights"]),
        "hrp14_top3": top3_hrp,
        "net_etf_alloc_json": json.dumps({k: round(v, 4) for k, v in mac["hrp14_net_alloc"].items() if v >= 0.005}),
        "fx_usdjpy_net_pos": round(fx_res["usdjpy_net_pos"], 3) if fx_res else np.nan,
    }
    if save_log:
        row_df = pd.DataFrame([row])
        if LIVE_LOG_CSV.exists():
            old = pd.read_csv(LIVE_LOG_CSV)
            pd.concat([old, row_df], ignore_index=True).to_csv(LIVE_LOG_CSV, index=False, encoding="utf-8-sig")
        else:
            row_df.to_csv(LIVE_LOG_CSV, index=False, encoding="utf-8-sig")
        print(f"[ライブログ追記完了] -> {LIVE_LOG_CSV}")

    return {"macro": mac, "fx": fx_res, "summary": row}


if __name__ == "__main__":
    run_sunday_live_dashboard()
