# ==============================================================================
# Crossandra V3.0 物理装甲・CTA_NE6_VT12・厳選14本因果HRP・MOT・FX V3ルール3本
#   - 学習ゼロ 4軸物理・マクロ装甲 (SPD多様体 / クープマンEDMD / Hurst H_VR / FRED NFCI)
#   - 第4の柱 CTA_NE6_VT12 (年率12%逆ボラ上限制御・円高時JPY現金退避)
#   - 第3エンジン 厳選14本スモールエッジ 因果Rolling 252日線形HRP ＆ ETFネッティング
#   - 最外殻 MOT相関崩壊ブレーキ (v_act / v_sum) ＆ TargetVol 18%
#   - FX V3.0 学習ゼロ3ルール (G10_Carry_Credit / 月末機関実需 / CFTC COT極端逆張り)
# ==============================================================================

from __future__ import annotations

import warnings
from datetime import datetime, timedelta
from typing import Dict, Tuple

import numpy as np
import pandas as pd
import yfinance as yf
from scipy.cluster.hierarchy import leaves_list, linkage
from scipy.spatial.distance import squareform

warnings.filterwarnings("ignore")

V3_TICKERS = [
    "SPY", "^N225", "HYG", "LQD", "^VIX", "^VIX3M", "^IRX", "JPY=X",
    "AUDJPY=X", "GBPJPY=X", "MXNJPY=X",
    "GLD", "SLV", "DBC", "USO", "TLT", "IEF", "SHY",
    "EFA", "EEM", "EWJ", "EWH", "VNQ", "DVY", "BRK-B", "IWM",
    "XLK", "XLF", "XLE", "XLV", "XLI", "XLP", "XLU",
]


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


def compute_spd_armor(px: pd.DataFrame) -> Tuple[float, float]:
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
    return round(z_now, 3), round(w_spd, 3)


def compute_koopman_armor(px: pd.DataFrame) -> Tuple[float, float, float]:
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
    return round(osc_p, 3), round(trn_p, 3), round(w_koop, 3)


def compute_hurst_vr_armor(price_s: pd.Series, win: int = 90) -> Tuple[float, float]:
    """分散比ベース ハースト指数 H_VR (90日窓・H < 0.50 の平均回帰レンジで連続減衰)"""
    lp = np.log(price_s.clip(lower=1e-4)).values[-win:]
    lags = np.array([2, 5, 10, 20])
    log_l = np.log(lags)
    x_c = log_l - log_l.mean()
    vars_q = np.array([np.var(lp[q:] - lp[:-q]) + 1e-12 for q in lags])
    y = 0.5 * np.log(vars_q)
    h_hat = float(np.clip(np.sum(x_c * (y - y.mean())) / np.sum(x_c ** 2), 0.10, 0.90))
    w_hurst = float(np.clip(1.0 - 2.2 * max(0.50 - h_hat, 0.0), 0.30, 1.0))
    return round(h_hat, 3), round(w_hurst, 3)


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


def compute_14sleeve_hrp_and_mot(m: pd.DataFrame) -> Dict:
    """厳選14本（円無ヘッジ11本＋為替ヘッジ3本）因果Rolling 252日HRP・ETFネッティング・MOT"""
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
        w_last = w_raw.where(mask).ffill().iloc[-1]
        cur_lev = float(lev.iloc[-1])
        w_dict = {col: float(val * cur_lev) for col, val in w_last.items() if abs(val) > 1e-4}
        return (ret * lev).fillna(0.0), w_dict

    sleeves: Dict[str, pd.Series] = {}
    sleeve_holdings: Dict[str, Dict[str, float]] = {}

    # 1) E9_G10_Carry
    fx_cols = [c for c in ["JPY=X", "AUDJPY=X", "GBPJPY=X", "MXNJPY=X"] if c in m.columns]
    cr = m["HYG"] / m["LQD"]
    cr_z = (cr - cr.rolling(60).mean()) / cr.rolling(60).std().clip(lower=1e-6)
    e9_on = (cr_z > -1.0).astype(float)
    r_fx_c = m[fx_cols].pct_change().fillna(0.0).mean(axis=1) + (0.025 / 252.0)
    sleeves["E9_G10_Carry"] = (e9_on.shift(1).fillna(1.0) * r_fx_c).fillna(0.0)
    sleeve_holdings["E9_G10_Carry"] = {"USD/JPY": float(e9_on.iloc[-1])}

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

    # 7) F10_SPD_Swap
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

    # ETF別合算ネッティング
    net_alloc: Dict[str, float] = {}
    usd_hedge_frac = 0.0
    for sl_name, sl_w in hrp_w.items():
        h_dict = sleeve_holdings.get(sl_name, {})
        for tk, tk_w in h_dict.items():
            net_alloc[tk] = net_alloc.get(tk, 0.0) + float(sl_w) * float(tk_w)
            if "Hedged" in sl_name and tk != "USD/JPY":
                usd_hedge_frac += float(sl_w) * float(tk_w)
    tot_w = sum(net_alloc.values())
    if tot_w > 1.0:
        net_alloc = {k: v / tot_w for k, v in net_alloc.items()}
        usd_hedge_frac /= tot_w
    net_alloc = {k: round(v, 4) for k, v in sorted(net_alloc.items(), key=lambda kv: kv[1], reverse=True) if v >= 0.005}

    # MOT相関崩壊ブレーキ
    eng = pd.DataFrame({
        "CoreProxy": r_j["SPY"],
        "FXProxy": m["JPY=X"].pct_change().fillna(0.0),
        "HRP14": hrp_ret,
    })
    v_sum = float(eng.iloc[-20:].std().sum())
    v_act = float(eng.sum(axis=1).iloc[-20:].std())
    mot_collapse = float(v_act / max(v_sum, 1e-6))
    w_mot = float(np.clip(1.0 - 1.2 * np.clip(mot_collapse - 0.72, 0.0, 0.25), 0.70, 1.0))
    port_rv20 = float(eng.mean(axis=1).iloc[-20:].std() * np.sqrt(252.0))
    tv18_mult = float(np.clip(0.18 / max(port_rv20 * 2.0, 0.06), 0.50, 1.20))

    return {
        "hrp14_weights": {k: round(float(v), 4) for k, v in hrp_w.sort_values(ascending=False).items()},
        "hrp14_net_alloc": net_alloc,
        "hrp14_usd_hedge_frac": round(float(usd_hedge_frac), 4),
        "hrp14_vol20_pct": round(float(hrp_ret.iloc[-20:].std() * np.sqrt(252.0) * 100.0), 2),
        "mot_collapse": round(mot_collapse, 3),
        "w_mot": round(w_mot, 3),
        "tv18_mult": round(tv18_mult, 2),
        "extra_prices_usd": {tk: round(float(m[tk].iloc[-1]), 2) for tk in etfs if tk in m.columns},
    }


def compute_fx_v3_rules(m: pd.DataFrame, credit_z: float) -> Dict:
    """FX Crossandra V3.0 学習ゼロ3ルール: G10_Carry_Credit / 月末実需 / COT極端"""
    # 1) G10_Carry_Credit: クレジット警戒(Credit_Z < -1.0)時はキャリー縮小
    g10_carry_sig = 0.0 if credit_z < -1.0 else (0.5 if credit_z < -0.5 else 1.0)

    # 2) 月末機関リバランス実需フロー (SPY vs EWJ 月初来リターン差 → 月末5営業日)
    idx = m.index
    last_dt = idx[-1]
    month_mask = (idx.year == last_dt.year) & (idx.month == last_dt.month)
    m_sub = m.loc[month_mask]
    # 月末5営業日前後判定 (23日以降を月末リバランス窓とする)
    in_eom_window = last_dt.day >= 23
    eom_sig = 0.0
    spy_ewj_mtd = 0.0
    if len(m_sub) >= 2 and "SPY" in m.columns and "EWJ" in m.columns:
        r_spy_mtd = float(m_sub["SPY"].iloc[-1] / m_sub["SPY"].iloc[0] - 1.0)
        r_ewj_mtd = float(m_sub["EWJ"].iloc[-1] / m_sub["EWJ"].iloc[0] - 1.0)
        spy_ewj_mtd = r_spy_mtd - r_ewj_mtd
        if in_eom_window and abs(spy_ewj_mtd) > 0.01:
            # 米国株優位(+) → 年金リバランスでUSD売り/JPY買い(-)
            eom_sig = float(np.clip(-spy_ewj_mtd / 0.04, -1.0, 1.0))

    # 3) CFTC COT 極端ポジション逆張り (無料取得失敗時は中立 0.0 フォールバック)
    cot_z = 0.0
    cot_sig = 0.0
    cot_status = "中立 (待機)"
    try:
        # CFTC公式無料CSVから直近JPY先物Netを軽量チェック（失敗時は安全に0.0）
        cot_url = "https://publicreporting.cftc.gov/resource/6dca-aqww.json?market_and_exchange_names=JAPANESE%20YEN%20-%20CHICAGO%20MERCANTILE%20EXCHANGE&$order=report_date_as_yyyy_mm_dd%20DESC&$limit=60"
        import requests
        r = requests.get(cot_url, timeout=8)
        if r.status_code == 200:
            rows = r.json()
            nets = []
            for row in rows:
                lg = float(row.get("noncomm_positions_long_all", 0))
                sh = float(row.get("noncomm_positions_short_all", 0))
                nets.append(lg - sh)
            if len(nets) >= 20:
                arr = np.array(nets[::-1], dtype=float)
                cot_z = float((arr[-1] - arr.mean()) / max(arr.std(), 1.0))
                if cot_z < -1.5:
                    cot_sig = -1.0  # 極端な円売り過熱 → 円高巻き戻し(USD/JPYショート)
                    cot_status = f"発動 (円売り過熱 Z={cot_z:+.2f})"
                else:
                    cot_status = f"平常 (Z={cot_z:+.2f})"
    except Exception:
        cot_status = "中立 (オフライン)"

    return {
        "g10_carry_sig": round(g10_carry_sig, 2),
        "eom_in_window": in_eom_window,
        "spy_ewj_mtd_pct": round(spy_ewj_mtd * 100.0, 2),
        "eom_sig": round(eom_sig, 2),
        "cot_z": round(cot_z, 2),
        "cot_sig": round(cot_sig, 2),
        "cot_status": cot_status,
    }


def run_v3_macro_bundle() -> Dict:
    """4軸物理装甲・CTA_NE6_VT12・厳選14本因果HRP・MOT・FX V3ルール3本を一括計算"""
    start_dt = (datetime.now() - timedelta(days=750)).strftime("%Y-%m-%d")
    raw = yf.download(V3_TICKERS, start=start_dt, auto_adjust=True, progress=False, threads=False)
    close = raw["Close"].copy() if isinstance(raw.columns, pd.MultiIndex) else raw.copy()
    if getattr(close.index, "tz", None) is not None:
        close.index = close.index.tz_localize(None)
    for t in V3_TICKERS:
        if t not in close.columns or close[t].dropna().empty:
            try:
                r_one = yf.download(t, start=start_dt, auto_adjust=True, progress=False, threads=False)
                s_one = r_one["Close"].squeeze() if isinstance(r_one.columns, pd.MultiIndex) else r_one["Close"]
                if getattr(s_one.index, "tz", None) is not None:
                    s_one.index = s_one.index.tz_localize(None)
                if not s_one.dropna().empty:
                    close[t] = s_one
            except Exception:
                continue
    m = close.ffill().dropna(subset=["SPY", "TLT", "HYG", "GLD", "JPY=X"]).ffill().bfill()

    # 従来2軸装甲 (参考併記)
    cr = m["HYG"] / m["LQD"]
    cz_now = float(((cr - cr.rolling(60).mean()) / cr.rolling(60).std().clip(lower=1e-8)).iloc[-1])
    w_cred = float(np.clip(1.0 + 0.25 * min(cz_now + 0.5, 0.0), 0.35, 1.0))
    v_ratio = float(m["^VIX"].iloc[-1] / max(m["^VIX3M"].iloc[-1], 1.0)) if "^VIX3M" in m.columns else 0.90
    w_vix = float(np.clip(1.0 - 2.0 * max(v_ratio - 1.0, 0.0), 0.35, 1.0))
    w_armor_2axis = round(min(w_cred, w_vix), 3)

    # ★確定4軸物理・マクロ装甲
    spd_z, w_spd = compute_spd_armor(m)
    koop_osc, koop_trn, w_koop = compute_koopman_armor(m)
    hurst_spy, w_hurst_vr = compute_hurst_vr_armor(m["SPY"], win=90)

    nfci = _fetch_fred_series("NFCI", m.index).shift(5).fillna(0.0)
    stlf = _fetch_fred_series("STLFSI4", m.index).shift(5).fillna(0.0)
    stress_s = 0.5 * nfci + 0.5 * stlf
    stress_now = float(stress_s.iloc[-1])
    stress_chg = float(stress_s.iloc[-1] - stress_s.iloc[-21]) if len(stress_s) > 21 else 0.0
    w_nfci = float(np.clip(1.0 - 0.35 * max(stress_now, 0.0) - 0.50 * max(stress_chg - 0.15, 0.0), 0.25, 1.0))

    w_us_3phys = round(float(np.clip((w_spd + w_koop + w_hurst_vr) / 3.0, 0.25, 1.0)), 3)
    w_us_final = round(float(np.clip((w_spd + w_koop + w_hurst_vr + w_nfci) / 4.0, 0.25, 1.0)), 3)

    # 日本株 ^N225 ER_20
    er_n225 = float(abs(m["^N225"].iloc[-1] - m["^N225"].iloc[-21]) / (m["^N225"].diff().abs().iloc[-20:].sum() + 1e-8))
    w_er_n225 = round(float(np.clip(0.65 + 1.2 * er_n225, 0.65, 1.0)), 3)

    # 第4の柱 CTA_NE6_VT12
    cta_risk = ["GLD", "SLV", "DBC", "TLT", "IEF"]
    p_jpy = m[cta_risk + ["SHY"]].multiply(m["JPY=X"], axis=0)
    mom60 = p_jpy.iloc[-1] / p_jpy.iloc[-61] - 1.0
    vol20 = p_jpy.pct_change().rolling(20).std().iloc[-1] * np.sqrt(252.0)
    fx_mom60 = float(m["JPY=X"].iloc[-1] / m["JPY=X"].iloc[-61] - 1.0)
    pos_assets = mom60[cta_risk][mom60[cta_risk] > 0.0].nlargest(2)
    cta_weights: Dict[str, float] = {}
    for a in pos_assets.index:
        v_a = float(vol20[a]) if np.isfinite(vol20[a]) else 0.15
        cta_weights[a] = round(float(min(0.50, 0.50 * (0.12 / max(v_a, 0.08)))), 4)
    rem = max(0.0, 1.0 - sum(cta_weights.values()))
    if rem > 1e-4:
        cta_weights["SHY" if fx_mom60 > 0 else "JPY_CASH"] = round(rem, 4)

    hrp_mot = compute_14sleeve_hrp_and_mot(m)
    fx_v3_rules = compute_fx_v3_rules(m, cz_now)

    return {
        "data_date": str(m.index[-1].date()),
        "armors": {
            "credit_z": round(cz_now, 2), "w_cred": round(w_cred, 3),
            "vix_ratio": round(v_ratio, 3), "w_vix": round(w_vix, 3),
            "w_armor_2axis": w_armor_2axis,
            "spd_z": spd_z, "w_spd": w_spd,
            "koop_osc": koop_osc, "koop_trn": koop_trn, "w_koop": w_koop,
            "hurst_spy": hurst_spy, "w_hurst_vr": w_hurst_vr,
            "fed_stress": round(stress_now, 2), "w_nfci": round(w_nfci, 3),
            "w_us_3phys": w_us_3phys, "w_us_final": w_us_final,
            "er_n225": round(er_n225, 3), "w_er_n225": w_er_n225,
            "mot_collapse": hrp_mot["mot_collapse"], "w_mot": hrp_mot["w_mot"],
            "tv18_mult": hrp_mot["tv18_mult"],
        },
        "cta_vt12": {
            "mom60": {k: round(float(mom60[k]) * 100.0, 2) for k in cta_risk},
            "fx_mom60_pct": round(fx_mom60 * 100.0, 2),
            "weights": cta_weights,
        },
        "hrp14": {
            "sleeve_weights": hrp_mot["hrp14_weights"],
            "net_alloc": hrp_mot["hrp14_net_alloc"],
            "usd_hedge_frac": hrp_mot["hrp14_usd_hedge_frac"],
            "vol20_pct": hrp_mot["hrp14_vol20_pct"],
        },
        "fx_v3_rules": fx_v3_rules,
        "extra_prices_usd": hrp_mot["extra_prices_usd"],
    }
