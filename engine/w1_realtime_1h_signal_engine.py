# -*- coding: utf-8 -*-
"""
W1 本番リアルタイム1時間足シグナル ＆ 推奨ロット自動出力エンジン (Phase LXII 確定仕様)
===========================================================================================================================
仕様 (リークゼロ・選択バイアスゼロ・完全一律シンプル共通ルール):
  - Sleeve 1 [FamA: 70%]  1時間足初動爆発モメンタム (完全一律ルール・個別カスタムなし)
      * FX柱 (1/3):     USD/JPY (JPY=X)
      * 貴金属柱 (1/3): Gold    (GC=F)
      * 暗号柱 (1/3):   ETH-USD + BTC-USD (Maker指値執行前提・Range >= 2.0 ATR 限定)
      * ルール: |z|>1.8 でエントリー / 実体>=0.5 & 爆発度 & EMA20-50整合サイズ /
                +2.5ATRで50%分割利確 / EMA20割れ or 24hで全決済 / 負け後4時間クールダウン
  - Sleeve 2 [Overnight Drift: 15%] 米国株・金 夜間アノマリー (SPY, QQQ, GLD)
      * Close > SMA200 なら米国引け(MOC)買い → 翌寄り(MOO)決済
  - Sleeve 3 [RSI2: 15%] 米国株短期押し目反発 (SPY, QQQ, IWM)
      * Close > SMA200 かつ 2日RSI < 15 で翌日買い / Close > SMA5 で決済

安全装置 (Live Protection):
  1. 未確定の形成中1時間足バーを自動除外 (確定足のみ使用 → リペイント・先読みゼロ)。
  2. デフォルト目標ボラは安全始動の 30% (Phase LXII黄金本命 50% へは --target-vol 0.50 で切替)。
  3. 実行のたびに JSON スナップショット & CSV ペーパートレード記録ログを自動保存。

使い方:
  python w1_realtime_1h_signal_engine.py --capital-jpy 1000000 --target-vol 0.30
  python w1_realtime_1h_signal_engine.py --capital-jpy 3000000 --target-vol 0.50 --out-dir ./w1_live_logs
"""

import os
import json
import math
import argparse
import warnings
import urllib.request
from datetime import datetime, timezone

import numpy as np
import pandas as pd
import yfinance as yf

warnings.filterwarnings("ignore")


def fetch_ohlc_closed(ticker: str, period: str, interval: str, drop_forming_bar: bool = True) -> pd.DataFrame:
    """Yahoo FinanceからOHLCVを取得し、形成中の未確定バーを除外して確定足のみ返す。"""
    df = yf.download(ticker, period=period, interval=interval, auto_adjust=True, progress=False, threads=False)
    if df is None or len(df) == 0:
        raise RuntimeError(f"データ取得失敗: {ticker} ({interval})")
    if isinstance(df.columns, pd.MultiIndex):
        df.columns = df.columns.get_level_values(0)
    if getattr(df.index, "tz", None) is not None:
        df.index = df.index.tz_convert("UTC").tz_localize(None)
    cols = ["Open", "High", "Low", "Close"]
    if "Volume" in df.columns:
        cols.append("Volume")
    df = df[cols].dropna().astype(float)
    if "Volume" not in df.columns:
        df["Volume"] = 0.0
    df = df[~df.index.duplicated(keep="last")].sort_index()

    if drop_forming_bar and interval == "1h" and len(df) > 2:
        now_utc = datetime.now(timezone.utc).replace(tzinfo=None)
        last_ts = df.index[-1]
        if (now_utc - last_ts).total_seconds() < 3600:
            df = df.iloc[:-1]
    return df


def compute_color_density_20(df: pd.DataFrame, burst_min: float = 0.0) -> dict:
    """Phase CIV / CVII 確定仕様: 色密度16+水平線4=20次元状態ベクトル & W2 72h壁 & W1ブレイク候補抽出 (ゼロリーク)。"""
    idx = df.index
    O, H, L, C, V = (df[k].values.astype(float) for k in ("Open", "High", "Low", "Close", "Volume"))
    n = len(C)
    sC = pd.Series(C, index=idx)
    ema20 = sC.ewm(span=20, adjust=False).mean().values
    ema50 = sC.ewm(span=50, adjust=False).mean().values
    prev_c = np.empty(n, dtype=float)
    prev_c[0] = C[0]
    prev_c[1:] = C[:-1]
    tr = np.maximum(H - L, np.maximum(np.abs(H - prev_c), np.abs(L - prev_c)))
    s_tr = pd.Series(tr, index=idx)
    atr6 = s_tr.rolling(6, min_periods=3).mean().clip(lower=1e-8).values
    atr20 = s_tr.rolling(20, min_periods=10).mean().clip(lower=1e-8).values
    atr60 = s_tr.rolling(60, min_periods=20).mean().clip(lower=1e-8).values
    sqz_pre = pd.Series(atr6 / (atr60 + 1e-10), index=idx).shift(1).fillna(1.0).values

    s_r = sC.pct_change().fillna(0.0)
    up_sv = (s_r.clip(lower=0.0) ** 2).rolling(24, min_periods=10).mean()
    dn_sv = (s_r.clip(upper=0.0) ** 2).rolling(24, min_periods=10).mean()
    sv_ratio = np.log((up_sv + 1e-12) / (dn_sv + 1e-12)).clip(-2.0, 2.0).fillna(0.0).values

    z = (C - ema20) / (atr20 + 1e-8)
    rng = np.maximum(H - L, 1e-8)
    rng_a = rng / atr20
    upper_wick = (H - np.maximum(O, C)) / rng
    lower_wick = (np.minimum(O, C) - L) / rng

    color_sign = np.where(C > O, 1.0, np.where(C < O, -1.0, 0.0))
    prev_cs = np.empty(n, dtype=float)
    prev_cs[0] = 0.0
    prev_cs[1:] = color_sign[:-1]
    signed_body = (C - O) / rng
    s_sb = pd.Series(signed_body, index=idx)
    s_rng = pd.Series(rng, index=idx)
    s_co = pd.Series(C - O, index=idx)
    body_dens_8 = (s_co.rolling(8, min_periods=3).sum() / s_rng.rolling(8, min_periods=3).sum().clip(lower=1e-8)).clip(-1.0, 1.0).fillna(0.0).values
    body_dens_24 = (s_co.rolling(24, min_periods=6).sum() / s_rng.rolling(24, min_periods=6).sum().clip(lower=1e-8)).clip(-1.0, 1.0).fillna(0.0).values
    same_prev = pd.Series((color_sign == prev_cs).astype(float), index=idx)
    color_sticky_12 = (same_prev.rolling(12, min_periods=4).mean().fillna(0.5).values - 0.5) * 2.0
    color_ema3 = s_sb.ewm(span=3, adjust=False).mean().values
    color_ema12 = s_sb.ewm(span=12, adjust=False).mean().values

    streak = np.zeros(n, dtype=float)
    for i in range(n):
        if i == 0 or color_sign[i] == 0.0:
            streak[i] = color_sign[i]
        elif color_sign[i] == color_sign[i - 1]:
            streak[i] = streak[i - 1] + color_sign[i]
        else:
            streak[i] = color_sign[i]
    streak_norm = np.clip(streak / 6.0, -1.0, 1.0)

    eps = 1e-10
    rs_sig = np.sqrt(np.maximum(
        np.log(np.maximum(H, eps) / np.maximum(C, eps)) * np.log(np.maximum(H, eps) / np.maximum(O, eps)) +
        np.log(np.maximum(L, eps) / np.maximum(C, eps)) * np.log(np.maximum(L, eps) / np.maximum(O, eps)),
        0.0,
    ))
    log_r = np.log(np.maximum(C, eps) / np.maximum(prev_c, eps))
    log_r[0] = 0.0
    bp = pd.Series(np.abs(log_r), index=idx).shift(1) * pd.Series(np.abs(log_r), index=idx).shift(2)
    bv20 = (math.pi / 2.0) * bp.rolling(19, min_periods=10).mean().clip(lower=1e-12)
    bv_sig = np.sqrt(bv20).fillna(pd.Series(rs_sig, index=idx).expanding(1).median().clip(lower=1e-6)).values
    jump_j = np.clip(rs_sig / (bv_sig + 1e-8), 0.0, 8.0)

    lam = np.zeros(n, dtype=float)
    mu0, alpha, beta = 0.10, 0.15, 0.25
    decay = math.exp(-beta)
    cur_l = mu0
    for i in range(1, n):
        cur_l = mu0 + decay * (cur_l - mu0) + alpha * (1.0 if jump_j[i - 1] > 1.8 else 0.0)
        lam[i] = cur_l

    has_vol = float(np.mean(V[:min(50, n)] > 0)) > 0.5
    v_ser = np.log(np.maximum(V, 0.0) + 1.0) if has_vol else np.log(np.maximum(rng_a, 0.05))
    dx = np.diff(np.log(np.maximum(C, eps)), prepend=np.log(max(C[0], eps)))
    dv = np.diff(v_ser, prepend=v_ser[0])
    dx_p, dv_p = np.roll(dx, 1), np.roll(dv, 1)
    dx_p[0], dv_p[0] = 0.0, 0.0
    s_levy = pd.Series(0.5 * (dx * dv_p - dv * dx_p), index=idx).rolling(16, min_periods=8).sum().fillna(0.0)
    levy_z = (s_levy / s_levy.rolling(100, min_periods=20).std().clip(lower=1e-8)).clip(-4.0, 4.0).fillna(0.0).values

    # 水平線ジオメトリ4次元 (H6b) + 72hリジェクション壁 (W2)
    esc24 = np.zeros(n, dtype=float)
    coil24 = np.zeros(n, dtype=float)
    flips24 = np.zeros(n, dtype=float)
    poc_dist = np.zeros(n, dtype=float)
    w72_hi = np.zeros(n, dtype=bool)
    w72_lo = np.zeros(n, dtype=bool)
    for i in range(75, n):
        lw24, hw24 = L[i - 24:i], H[i - 24:i]
        esc24[i] = float(np.sum((lw24 <= C[i]) & (C[i] <= hw24)))
        ref24 = ema20[i - 1]
        coil24[i] = float(np.sum((lw24 <= ref24) & (ref24 <= hw24)))
        sgn = np.sign(C[i - 24:i] - ref24)
        flips24[i] = float(np.sum(sgn[1:] * sgn[:-1] < 0))
        lw48, hw48 = L[i - 48:i], H[i - 48:i]
        lo48, hi48 = float(np.min(lw48)), float(np.max(hw48))
        if hi48 > lo48 + 1e-10:
            edges = np.linspace(lo48, hi48, 11)
            mids = 0.5 * (edges[:-1] + edges[1:])
            hits = np.sum((lw48[:, None] <= mids[None, :]) & (mids[None, :] <= hw48[:, None]), axis=0)
            poc_dist[i] = (C[i] - mids[int(np.argmax(hits))]) / (atr20[i] + 1e-8)

        a = atr20[i]
        wh72 = float(np.max(H[i - 72:i - 2]))
        wl72 = float(np.min(L[i - 72:i - 2]))
        if int(np.sum((H[i - 72:i - 1] >= wh72 - 0.4 * a) & (C[i - 72:i - 1] <= wh72))) >= 2 and C[i] > wh72 and C[i - 1] <= wh72:
            w72_hi[i] = True
        if int(np.sum((L[i - 72:i - 1] <= wl72 + 0.4 * a) & (C[i - 72:i - 1] >= wl72))) >= 2 and C[i] < wl72 and C[i - 1] >= wl72:
            w72_lo[i] = True

    state_20 = np.nan_to_num(np.stack([
        color_sign, signed_body, streak_norm, body_dens_8, body_dens_24,
        color_sticky_12, color_ema3, color_ema12,
        np.clip(z, -5.0, 5.0), np.clip(rng_a, 0.0, 5.0),
        np.clip((ema20 - ema50) / (atr20 + 1e-8), -5.0, 5.0),
        lam, levy_z, sv_ratio, np.clip(sqz_pre, 0.2, 3.0), upper_wick - lower_wick,
        coil24 / 24.0, esc24 / 24.0, flips24 / 12.0, np.clip(poc_dist, -5.0, 5.0),
    ], axis=1), nan=0.0).astype(np.float32)

    atr_pct = np.clip(atr20 / np.maximum(C, 1e-8), 1e-5, None)
    y_norm = np.clip(((sC.shift(-8) / sC - 1.0).values) / atr_pct, -4.0, 4.0)
    go_l = (z > 1.8) & (rng_a >= burst_min)
    go_s = (z < -1.8) & (rng_a >= burst_min)
    return {
        "idx": idx, "state_20": state_20, "y_norm": y_norm,
        "go_l": go_l, "go_s": go_s, "w72_hi": w72_hi, "w72_lo": w72_lo,
    }


def compute_color_logit_pwin_map(dfs_1h: dict, specs_1h: list) -> tuple:
    """全4資産横断で48h Purged Embargo付き20次元Logit (H6b: 色密度16+水平線4) を学習し、(pwin_map, wall_map) を返す。"""
    try:
        from sklearn.linear_model import LogisticRegression
        from sklearn.preprocessing import StandardScaler
    except Exception as e:
        print(f"[Warn] sklearn未導入のため20次元Logitスキップ: {e}")
        return {}, {}

    ev_st, ev_y, ev_ts, ev_ast = [], [], [], []
    latest_st, latest_ts, latest_ast = [], [], []
    wall_map = {}
    for nm, _, bmin, _ in specs_1h:
        d = compute_color_density_20(dfs_1h[nm], bmin)
        wall_map[nm] = (
            pd.Series(d["w72_hi"], index=d["idx"]),
            pd.Series(d["w72_lo"], index=d["idx"]),
        )
        st, idx, y_n, go_l, go_s = d["state_20"], d["idx"], d["y_norm"], d["go_l"], d["go_s"]
        for i in np.where(go_l | go_s)[0]:
            if i < 100:
                continue
            d_dir = 1.0 if go_l[i] else -1.0
            s_i = st[i].copy()
            s_i[:9] *= d_dir
            s_i[19] *= d_dir
            ev_st.append(s_i)
            ev_y.append(d_dir * y_n[i])
            ev_ts.append(idx[i])
            ev_ast.append(nm)
        # 最新確定バー (ポジション有無に関わらず監視用にスコア算出)
        d_last = 1.0 if go_l[-1] else (-1.0 if go_s[-1] else 1.0)
        s_last = st[-1].copy()
        s_last[:9] *= d_last
        s_last[19] *= d_last
        latest_st.append(s_last)
        latest_ts.append(idx[-1])
        latest_ast.append(nm)

    if len(ev_st) < 120:
        return {}, wall_map
    ev_st = np.array(ev_st, dtype=np.float32)
    ev_y = np.array(ev_y, dtype=np.float32)
    ev_ts = pd.DatetimeIndex(ev_ts)
    ev_ast = np.array(ev_ast)

    pwin = np.full(len(ev_ts), 0.5, dtype=float)
    start_wf = ev_ts.min() + pd.Timedelta(days=90)
    cuts = pd.date_range(start=start_wf, end=ev_ts.max(), freq="21D")
    last_mdl, last_sc = None, None
    for k, c_start in enumerate(cuts):
        c_end = cuts[k + 1] if k + 1 < len(cuts) else ev_ts.max() + pd.Timedelta(hours=1)
        embargo = c_start - pd.Timedelta(hours=48)
        tr_m = (ev_ts < embargo) & (~np.isnan(ev_y))
        te_m = (ev_ts >= c_start) & (ev_ts < c_end)
        if tr_m.sum() < 100 or te_m.sum() == 0:
            continue
        sc = StandardScaler()
        mdl = LogisticRegression(C=0.05, max_iter=300)
        mdl.fit(sc.fit_transform(ev_st[tr_m]), (ev_y[tr_m] > 0).astype(int))
        pwin[te_m] = mdl.predict_proba(sc.transform(ev_st[te_m]))[:, 1]
        last_mdl, last_sc = mdl, sc

    # 最新バー用に直近48h以前全データでフィット
    max_ts = max(latest_ts)
    tr_final = (ev_ts < max_ts - pd.Timedelta(hours=48)) & (~np.isnan(ev_y))
    if tr_final.sum() >= 100:
        last_sc = StandardScaler()
        last_mdl = LogisticRegression(C=0.05, max_iter=300)
        last_mdl.fit(last_sc.fit_transform(ev_st[tr_final]), (ev_y[tr_final] > 0).astype(int))

    out = {}
    for idx_a, (nm, _, _, _) in enumerate(specs_1h):
        m = (ev_ast == nm)
        s = pd.Series(pwin[m], index=ev_ts[m])
        s = s[~s.index.duplicated(keep="last")]
        if last_mdl is not None:
            pw_now = float(last_mdl.predict_proba(last_sc.transform(latest_st[idx_a:idx_a + 1]))[0, 1])
            s.loc[latest_ts[idx_a]] = pw_now
        out[nm] = s.sort_index()
    return out, wall_map


def compute_1h_state(df: pd.DataFrame, burst_only_min: float = 0.0, cooldown_bars: int = 4,
                     use_w11_physics: bool = True, pwin_ser: pd.Series = None,
                     w72_pair: tuple = None, no_rollover_utc21: bool = False) -> dict:
    """
    Phase LXIV 昇格確定版 W1.1 (案C: ホークス余震強度 λ_i ＋ 離散レヴィ面積 A_XV 搭載)。
    use_w11_physics=False で旧純粋 W1.0 (シャドウ比較用) を完全再現。
    """
    idx = df.index
    O = df["Open"].values.astype(float)
    H = df["High"].values.astype(float)
    L = df["Low"].values.astype(float)
    C = df["Close"].values.astype(float)
    V = df["Volume"].values.astype(float) if "Volume" in df.columns else np.zeros(len(C))
    n = len(C)
    sC = pd.Series(C, index=idx)

    ema20 = sC.ewm(span=20, adjust=False).mean().values
    ema50 = sC.ewm(span=50, adjust=False).mean().values
    prev_c = np.roll(C, 1)
    prev_c[0] = C[0]
    tr = np.maximum(H - L, np.maximum(np.abs(H - prev_c), np.abs(L - prev_c)))
    atr20 = pd.Series(tr, index=idx).rolling(20, min_periods=10).mean().clip(lower=1e-8).values
    z = (C - ema20) / (atr20 + 1e-8)
    rng = np.maximum(H - L, 1e-8)
    rng_a = rng / atr20
    body_r = np.abs(C - O) / rng

    # W1.1 物理特徴量 (Rogers-Satchell + BV20 -> ホークス強度 λ_i ＆ 離散レヴィ面積 A_XV / 完全因果)
    eps = 1e-10
    rs_var = np.maximum(
        np.log(np.maximum(H, eps) / np.maximum(C, eps)) * np.log(np.maximum(H, eps) / np.maximum(O, eps))
        + np.log(np.maximum(L, eps) / np.maximum(C, eps)) * np.log(np.maximum(L, eps) / np.maximum(O, eps)),
        0.0,
    )
    rs_sig = np.sqrt(rs_var)
    log_r = np.log(np.maximum(C, eps) / np.maximum(prev_c, eps))
    log_r[0] = 0.0
    abs_r = np.abs(log_r)
    bp_prod = pd.Series(abs_r, index=idx).shift(1) * pd.Series(abs_r, index=idx).shift(2)
    bv20 = (math.pi / 2.0) * bp_prod.rolling(19, min_periods=10).mean().clip(lower=1e-12)
    bv_fallback = pd.Series(rs_sig, index=idx).expanding(min_periods=1).median().clip(lower=1e-6)
    bv_sig = np.sqrt(bv20).fillna(bv_fallback).values
    jump_j = np.clip(rs_sig / (bv_sig + 1e-8), 0.0, 8.0)

    lam = np.zeros(n, dtype=float)
    mu0, alpha, beta = 0.10, 0.15, 0.25
    decay = math.exp(-beta)
    cur_l = mu0
    for i in range(1, n):
        cur_l = mu0 + decay * (cur_l - mu0) + alpha * (1.0 if jump_j[i - 1] > 1.8 else 0.0)
        lam[i] = cur_l

    has_vol = float(np.mean(V[:min(50, n)] > 0)) > 0.5
    v_series = np.log(np.maximum(V, 0.0) + 1.0) if has_vol else np.log(np.maximum(rng_a, 0.05))
    dx = np.diff(np.log(np.maximum(C, eps)), prepend=np.log(max(C[0], eps)))
    dv = np.diff(v_series, prepend=v_series[0])
    dx_prev = np.roll(dx, 1)
    dv_prev = np.roll(dv, 1)
    dx_prev[0], dv_prev[0] = 0.0, 0.0
    levy_inc = 0.5 * (dx * dv_prev - dv * dx_prev)
    s_levy = pd.Series(levy_inc, index=idx).rolling(16, min_periods=8).sum().fillna(0.0)
    levy_sd = s_levy.rolling(100, min_periods=20).std().clip(lower=1e-8)
    levy_z = (s_levy / levy_sd).clip(-4.0, 4.0).fillna(0.0).values

    pos = np.zeros(n, dtype=float)
    cur, size, rem_frac, entry_px, entry_atr, hold, cd = 0.0, 0.0, 0.0, 0.0, 0.0, 0, 0
    entry_ts = None
    tp_hit = False
    last_event = "NONE"

    pw_arr = pwin_ser.reindex(idx).fillna(0.5).values if pwin_ser is not None else np.full(n, 0.5)
    if w72_pair is not None:
        w72_hi_arr = w72_pair[0].reindex(idx).fillna(False).values
        w72_lo_arr = w72_pair[1].reindex(idx).fillna(False).values
    else:
        w72_hi_arr = np.zeros(n, dtype=bool)
        w72_lo_arr = np.zeros(n, dtype=bool)
    hrs_arr = idx.hour.values

    for i in range(60, n):
        if cd > 0:
            cd -= 1
        if cur == 0.0:
            if no_rollover_utc21 and hrs_arr[i] >= 21:
                last_event = "ROLLOVER_SKIP"
            elif cd == 0:
                go_l = (z[i] > 1.8) and (rng_a[i] >= burst_only_min)
                go_s = (z[i] < -1.8) and (rng_a[i] >= burst_only_min)
                if go_l or go_s:
                    cur = 1.0 if go_l else -1.0
                    hold = 1
                    rem_frac = 1.0
                    entry_px = C[i]
                    entry_atr = atr20[i]
                    entry_ts = idx[i]
                    tp_hit = False
                    bw = 1.25 if body_r[i] >= 0.50 else 0.70
                    sc = float(np.clip((rng_a[i] / 1.5) * bw, 0.40, 2.00))
                    aligned = (cur > 0 and ema20[i] > ema50[i]) or (cur < 0 and ema20[i] < ema50[i])
                    sc *= (1.25 if aligned else 0.60)
                    if use_w11_physics:
                        if 0.15 <= lam[i] <= 0.45:
                            sc *= 1.15
                        elif lam[i] > 0.65:
                            sc *= 0.75
                        if cur * levy_z[i] > 0.5:
                            sc *= 1.15
                        elif cur * levy_z[i] < -0.5:
                            sc *= 0.80
                        pw_i = float(pw_arr[i])
                        ml_m = 1.25 if pw_i >= 0.55 else (0.65 if pw_i < 0.46 else 1.00)
                        sc *= ml_m
                        if (cur > 0 and w72_hi_arr[i]) or (cur < 0 and w72_lo_arr[i]):
                            sc *= 1.35
                    size = sc
                    last_event = "NEW_LONG" if cur > 0 else "NEW_SHORT"
                else:
                    last_event = "FLAT"
            else:
                last_event = f"COOLDOWN({cd}h)"
        else:
            hold += 1
            if rem_frac > 0.6:
                if (cur > 0 and H[i] >= entry_px + 2.5 * entry_atr) or (cur < 0 and L[i] <= entry_px - 2.5 * entry_atr):
                    rem_frac = 0.50
                    tp_hit = True
            if (cur > 0 and C[i] < ema20[i]) or (cur < 0 and C[i] > ema20[i]) or hold >= 24:
                if cooldown_bars > 0 and cur * (C[i] - entry_px) < 0.0:
                    cd = cooldown_bars
                cur, size, rem_frac, hold = 0.0, 0.0, 0.0, 0
                entry_ts = None
                tp_hit = False
                last_event = "EXIT_NOW"
            else:
                last_event = "HOLD_TP50" if tp_hit else "HOLD_FULL"
        pos[i] = cur * size * rem_frac

    # 過去60営業日の実現ボラティリティ (戦略単体1xベース) を算出
    r = sC.pct_change().fillna(0.0)
    p_ser = pd.Series(pos, index=idx)
    strat_r = p_ser.shift(1).fillna(0.0) * r
    dr = (1.0 + strat_r).resample("1D").prod() - 1.0
    dr = dr[dr.index.dayofweek < 5]
    ann_vol_60d = float(dr.tail(60).std() * np.sqrt(252.0)) if len(dr) >= 20 else 0.15
    ann_vol_60d = max(ann_vol_60d, 0.06)

    tp_price = (entry_px + 2.5 * entry_atr) if cur > 0 else ((entry_px - 2.5 * entry_atr) if cur < 0 else None)
    side_str = "LONG" if cur > 0 else ("SHORT" if cur < 0 else "FLAT")

    return {
        "last_bar_utc": idx[-1].strftime("%Y-%m-%d %H:%M UTC"),
        "close": float(C[-1]),
        "ema20": float(ema20[-1]),
        "ema50": float(ema50[-1]),
        "atr20": float(atr20[-1]),
        "z": float(z[-1]),
        "rng_atr": float(rng_a[-1]),
        "body_r": float(body_r[-1]),
        "side": side_str,
        "status": last_event,
        "raw_weight": float(pos[-1]),
        "entry_px": float(entry_px) if cur != 0 else None,
        "entry_utc": entry_ts.strftime("%Y-%m-%d %H:%M UTC") if entry_ts is not None else None,
        "hold_hours": int(hold),
        "tp_price": float(tp_price) if tp_price is not None else None,
        "tp_hit": bool(tp_hit),
        "exit_ema20": float(ema20[-1]),
        "cooldown_left_h": int(cd),
        "strat_vol_60d": ann_vol_60d,
        "hawkes_lam": float(lam[-1]),
        "levy_z": float(levy_z[-1]),
        "color_logit_pwin": round(float(pw_arr[-1]), 4),
        "color_logit_mult": 1.25 if pw_arr[-1] >= 0.55 else (0.65 if pw_arr[-1] < 0.46 else 1.00),
    }


def compute_daily_sleeves() -> dict:
    """Sleeve 2 (Overnight Drift) と Sleeve 3 (RSI2 押し目反発) の最新日足シグナルを計算。"""
    on_res = {}
    for tk in ["SPY", "QQQ", "GLD"]:
        df = fetch_ohlc_closed(tk, "2y", "1d", drop_forming_bar=False)
        c = df["Close"]
        sma200 = c.rolling(200, min_periods=100).mean()
        active = bool(c.iloc[-1] > sma200.iloc[-1])
        r_on = (df["Open"] / c.shift(1).clip(lower=1e-6) - 1.0).fillna(0.0)
        sig_prev = (c > sma200).astype(float).shift(1).fillna(0.0)
        vol60 = max(float((sig_prev * r_on).tail(60).std() * np.sqrt(252.0)), 0.06)
        on_res[tk] = {
            "date": df.index[-1].strftime("%Y-%m-%d"),
            "close": float(c.iloc[-1]),
            "sma200": float(sma200.iloc[-1]),
            "signal": "MOC_BUY -> NEXT_MOO_SELL" if active else "CASH",
            "active": active,
            "vol60": vol60,
        }

    rsi_res = {}
    for tk in ["SPY", "QQQ", "IWM"]:
        df = fetch_ohlc_closed(tk, "2y", "1d", drop_forming_bar=False)
        c = df["Close"]
        sma200 = c.rolling(200, min_periods=100).mean()
        sma5 = c.rolling(5, min_periods=5).mean()
        diff = c.diff()
        up = diff.clip(lower=0.0).rolling(2).mean()
        dn = (-diff.clip(upper=0.0)).rolling(2).mean().clip(lower=1e-8)
        rsi2 = 100.0 - 100.0 / (1.0 + up / dn)

        cur = 0.0
        pos_arr = np.zeros(len(c))
        for i in range(200, len(c)):
            if cur == 0.0:
                if c.iloc[i] > sma200.iloc[i] and rsi2.iloc[i] < 15.0:
                    cur = 1.0
            else:
                if c.iloc[i] > sma5.iloc[i]:
                    cur = 0.0
            pos_arr[i] = cur
        dr = pd.Series(pos_arr, index=c.index).shift(1).fillna(0.0) * c.pct_change().fillna(0.0)
        vol60 = max(float(dr.tail(60).std() * np.sqrt(252.0)), 0.06)
        rsi_res[tk] = {
            "date": df.index[-1].strftime("%Y-%m-%d"),
            "close": float(c.iloc[-1]),
            "sma5": float(sma5.iloc[-1]),
            "sma200": float(sma200.iloc[-1]),
            "rsi2": float(rsi2.iloc[-1]),
            "signal": "LONG" if cur > 0 else "CASH",
            "active": bool(cur > 0),
            "vol60": vol60,
        }
    return {
        "overnight": on_res,
        "rsi2": rsi_res,
        "fx_macro": compute_fx_macro_and_screening(on_res),
        "crypto_c1b": compute_crypto_c1b_daily(),
        "fx_screening": compute_fx_screening_1h(),
    }


def compute_crypto_c1b_daily() -> dict:
    """Phase CXII/CXVIII: 7銘柄Crypto ドル中立クロスセクション相対強弱 (7/14/30d, EWM span=3)。"""
    watch = [
        ("BTC", "BTC-USD"), ("ETH", "ETH-USD"), ("BNB", "BNB-USD"),
        ("LTC", "LTC-USD"), ("XRP", "XRP-USD"), ("ADA", "ADA-USD"), ("SOL", "SOL-USD"),
    ]
    closes, vols = {}, {}
    for nm, tk in watch:
        try:
            df = fetch_ohlc_closed(tk, "90d", "1d", drop_forming_bar=False)
            if len(df) >= 40:
                closes[nm] = df["Close"]
        except Exception as e:
            print(f"[Warn] C1b取得失敗 {nm}: {e}")
    if len(closes) < 4:
        return {}

    c_df = pd.DataFrame(closes).dropna()
    if len(c_df) < 40:
        return {}
    r_df = c_df.pct_change()
    vol_df = (r_df.rolling(20, min_periods=10).std() * math.sqrt(252.0)).clip(lower=0.15)
    score = sum(
        c_df.pct_change(lb) / (r_df.rolling(lb, min_periods=max(5, lb // 2)).std().clip(lower=0.003) + 1e-8)
        for lb in (7, 14, 30)
    ) / 3.0
    rel = score.sub(score.mean(axis=1), axis=0)
    raw = (rel / 2.0).clip(-1.5, 1.5).fillna(0.0)
    sm = raw.ewm(span=3, adjust=False).mean()
    neutral = sm.sub(sm.mean(axis=1), axis=0)
    pos_df = (neutral * (0.60 / vol_df).clip(upper=1.5)).div(math.sqrt(len(closes))).fillna(0.0)
    port_r = (pos_df.shift(1).fillna(0.0) * r_df.fillna(0.0)).sum(axis=1)
    port_vol60 = max(float(port_r.tail(60).std() * math.sqrt(252.0)), 0.06)

    out = {}
    last_dt = c_df.index[-1].strftime("%Y-%m-%d")
    for nm in closes.keys():
        w = float(pos_df[nm].iloc[-1])
        px = float(c_df[nm].iloc[-1])
        out[nm] = {
            "date": last_dt,
            "close": px,
            "raw_weight": w,
            "side": "LONG" if w > 0.02 else ("SHORT" if w < -0.02 else "FLAT"),
            "active": abs(w) > 0.02,
            "vol60": port_vol60,
        }
    return out


def compute_fx_macro_and_screening(on_res: dict) -> dict:
    """Phase 90-91 10Y+OOS合格2本: GBP/JPY(SPY 20d D+1追従) & AUD/JPY(日足タートル20d/10d)。"""
    res = {}
    # 1. GBP/JPY <- SPY 20d 厳格D+1追従
    try:
        df_gj = fetch_ohlc_closed("GBPJPY=X", "1y", "1d", drop_forming_bar=False)
        df_spy = fetch_ohlc_closed("SPY", "1y", "1d", drop_forming_bar=False)
        spy_s = df_spy["Close"].shift(1).reindex(df_gj.index).ffill()
        sig_s = np.sign(spy_s.pct_change(20).fillna(0.0))
        cur_sig = float(sig_s.iloc[-1]) if len(sig_s) else 0.0
        dr = sig_s.shift(1).fillna(0.0) * df_gj["Close"].pct_change().fillna(0.0)
        vol60 = max(float(dr.tail(60).std() * np.sqrt(252.0)), 0.06)
        res["GBPJPY_SPY"] = {
            "date": df_gj.index[-1].strftime("%Y-%m-%d"),
            "close": float(df_gj["Close"].iloc[-1]),
            "spy_ret20": float(spy_s.pct_change(20).iloc[-1]) if pd.notna(spy_s.pct_change(20).iloc[-1]) else 0.0,
            "side": "LONG" if cur_sig > 0 else ("SHORT" if cur_sig < 0 else "CASH"),
            "dir": cur_sig,
            "active": abs(cur_sig) > 0.5,
            "vol60": vol60,
        }
    except Exception as e:
        print(f"[Warn] GBPJPY_SPY取得失敗: {e}")

    # 2. AUD/JPY 日足タートル (20d高安値ブレイク + 10d / 2ATR20手仕舞い)
    try:
        df_aj = fetch_ohlc_closed("AUDJPY=X", "1y", "1d", drop_forming_bar=False)
        H, L, C = df_aj["High"].values, df_aj["Low"].values, df_aj["Close"].values
        sH, sL = pd.Series(H, index=df_aj.index), pd.Series(L, index=df_aj.index)
        hi20 = sH.rolling(20).max().shift(1).values
        lo20 = sL.rolling(20).min().shift(1).values
        hi10 = sH.rolling(10).max().shift(1).values
        lo10 = sL.rolling(10).min().shift(1).values
        prev_c = np.roll(C, 1)
        prev_c[0] = C[0]
        tr = np.maximum(H - L, np.maximum(np.abs(H - prev_c), np.abs(L - prev_c)))
        atr20 = pd.Series(tr, index=df_aj.index).rolling(20, min_periods=10).mean().values
        pos_arr = np.zeros(len(C))
        cur, epx, eatr = 0.0, 0.0, 0.0
        for i in range(25, len(C)):
            if cur == 0.0:
                if C[i] > hi20[i]:
                    cur, epx, eatr = 1.0, C[i], atr20[i]
                elif C[i] < lo20[i]:
                    cur, epx, eatr = -1.0, C[i], atr20[i]
            else:
                if cur > 0 and (C[i] < lo10[i] or C[i] <= epx - 2.0 * eatr):
                    cur = 0.0
                elif cur < 0 and (C[i] > hi10[i] or C[i] >= epx + 2.0 * eatr):
                    cur = 0.0
            pos_arr[i] = cur
        dr = pd.Series(pos_arr, index=df_aj.index).shift(1).fillna(0.0) * df_aj["Close"].pct_change().fillna(0.0)
        vol60 = max(float(dr.tail(60).std() * np.sqrt(252.0)), 0.06)
        res["AUDJPY_TURTLE"] = {
            "date": df_aj.index[-1].strftime("%Y-%m-%d"),
            "close": float(C[-1]),
            "hi20": float(hi20[-1]) if pd.notna(hi20[-1]) else float(C[-1]),
            "lo20": float(lo20[-1]) if pd.notna(lo20[-1]) else float(C[-1]),
            "side": "LONG" if cur > 0 else ("SHORT" if cur < 0 else "CASH"),
            "dir": float(cur),
            "active": abs(cur) > 0.5,
            "vol60": vol60,
        }
    except Exception as e:
        print(f"[Warn] AUDJPY_TURTLE取得失敗: {e}")

    return res


def compute_fx_screening_1h() -> dict:
    """他通貨 1h スクリーニング参考監視 (売買対象外 / 状態モニタ専用)。"""
    screen = {}
    watch = [
        ("EUR/USD", "EURUSD=X"),
        ("GBP/USD", "GBPUSD=X"),
        ("AUD/USD", "AUDUSD=X"),
        ("USD/CHF", "CHF=X"),
        ("USD/CAD", "CAD=X"),
        ("EUR/JPY", "EURJPY=X"),
        ("GBP/JPY", "GBPJPY=X"),
        ("AUD/JPY", "AUDJPY=X"),
    ]
    for nm, tk in watch:
        try:
            df = fetch_ohlc_closed(tk, "30d", "1h", drop_forming_bar=True)
            c = df["Close"]
            h, l = df["High"], df["Low"]
            ema20 = c.ewm(span=20, adjust=False).mean()
            ema50 = c.ewm(span=50, adjust=False).mean()
            tr = np.maximum(h - l, np.maximum((h - c.shift(1)).abs(), (l - c.shift(1)).abs()))
            atr20 = tr.rolling(20, min_periods=10).mean().clip(lower=1e-8)
            z = float(((c - ema20) / atr20).iloc[-1])
            rng_a = float(((h - l) / atr20).iloc[-1])
            trend = "UP" if float(ema20.iloc[-1]) > float(ema50.iloc[-1]) else "DOWN"
            screen[nm] = {
                "last_bar_utc": df.index[-1].strftime("%Y-%m-%d %H:%M UTC"),
                "close": float(c.iloc[-1]),
                "z": round(z, 2) if math.isfinite(z) else 0.0,
                "rng_atr": round(rng_a, 2) if math.isfinite(rng_a) else 0.0,
                "trend": trend,
            }
        except Exception as e:
            print(f"[Warn] スクリーニング取得失敗 {nm}: {e}")
    return screen


def format_lot_recommendation(asset_key: str, notional_jpy: float, px: float, usdjpy: float) -> str:
    if abs(notional_jpy) < 1.0:
        return "0 (待機)"
    notional_usd = notional_jpy / max(usdjpy, 1.0)
    if asset_key == "USD/JPY":
        units_usd = abs(notional_usd)
        lots_10k = units_usd / 10000.0
        return f"{units_usd:,.0f} USD ({lots_10k:.2f}万通貨)"
    elif asset_key == "Gold":
        oz = abs(notional_usd) / max(px, 1e-6)
        mgc = oz / 10.0  # マイクロ金先物 MGC = 10oz
        return f"{oz:.2f} oz (マイクロ先物MGC 約{mgc:.2f}枚)"
    elif asset_key in ("ETH", "BTC"):
        coins = abs(notional_usd) / max(px, 1e-6)
        return f"{coins:.4f} {asset_key} (※必ずMaker指値/Post-Only)"
    elif asset_key in ("GBP/JPY", "AUD/JPY"):
        base_ccy = asset_key.split("/")[0]
        units = abs(notional_jpy) / max(px, 1e-6)
        lots_10k = units / 10000.0
        return f"{units:,.0f} {base_ccy} ({lots_10k:.2f}万通貨)"
    else:
        shares = abs(notional_usd) / max(px, 1e-6)
        return f"{shares:.2f} 株"


def run_live_engine(capital_jpy: float, target_vol: float, out_dir: str = None, use_w11_physics: bool = True) -> dict:
    now_utc = datetime.now(timezone.utc)
    eng_ver = "B3_Final_300 (H6b+W2+S1+C1b_4)" if use_w11_physics else "W1.0 (Shadow Pure)"
    print("=" * 120)
    print(f" [{eng_ver} 本番リアルタイム・シグナルエンジン] 実行時刻: {now_utc.strftime('%Y-%m-%d %H:%M:%S UTC')}")
    print(f" 運用元本: JPY {capital_jpy:,.0f} | 目標年率ボラ: {target_vol*100:.0f}% (推奨: 初期30% / 黄金本命50%)")
    print("=" * 120)

    # 1. FamA 4銘柄の1h確定足データ取得・シグナル算出
    specs_1h = [
        ("USD/JPY", "JPY=X", 0.0, 1.0 / 3.0),
        ("Gold", "GC=F", 0.0, 1.0 / 3.0),
        ("ETH", "ETH-USD", 2.0, 1.0 / 6.0),
        ("BTC", "BTC-USD", 2.0, 1.0 / 6.0),
    ]
    dfs_1h = {nm: fetch_ohlc_closed(tk, "730d", "1h", drop_forming_bar=True) for nm, tk, _, _ in specs_1h}
    if use_w11_physics:
        pwin_map, wall_map = compute_color_logit_pwin_map(dfs_1h, specs_1h)
    else:
        pwin_map, wall_map = {}, {}

    fam_a_w = 0.50 if use_w11_physics else 0.70
    ov_w = 0.135 if use_w11_physics else 0.15
    rsi_w = 0.135 if use_w11_physics else 0.15
    fx_each_w = 0.04 if use_w11_physics else 0.025
    c1b_w = 0.075 if use_w11_physics else 0.0

    fam_a_out = {}
    usdjpy_px = 155.0
    for nm, tk, bmin, class_w in specs_1h:
        df = dfs_1h[nm]
        no_roll = bool(use_w11_physics and nm in ("USD/JPY", "Gold"))
        st = compute_1h_state(df, burst_only_min=bmin, cooldown_bars=4, use_w11_physics=use_w11_physics,
                              pwin_ser=pwin_map.get(nm), w72_pair=wall_map.get(nm), no_rollover_utc21=no_roll)
        if nm == "USD/JPY":
            usdjpy_px = st["close"]
        vol_scale = float(np.clip(target_vol / st["strat_vol_60d"], 0.30, 3.00))
        alloc_mult = fam_a_w * class_w * vol_scale * 1.25
        notional_jpy = capital_jpy * alloc_mult * st["raw_weight"]
        st["notional_jpy"] = float(notional_jpy)
        st["lot_text"] = format_lot_recommendation(nm, notional_jpy, st["close"], usdjpy_px)
        fam_a_out[nm] = st

    # 2. 日足スリーブ
    daily_out = compute_daily_sleeves()

    print("\n" + "-" * 120)
    print(f" [Sleeve 1: FamA ({fam_a_w*100:.0f}%) — 1時間足 初動爆発エンジン (H6b 20d+W2壁+S1 21-23UTC遮断)]")
    print("-" * 120)
    total_gross_jpy = 0.0
    for nm, st in fam_a_out.items():
        total_gross_jpy += abs(st["notional_jpy"])
        tp_s = f"{st['tp_price']:.3f}" if st["tp_price"] is not None else "-"
        ent_s = f"{st['entry_px']:.3f} ({st['hold_hours']}h)" if st["entry_px"] is not None else "-"
        print(
            f"  {nm:<8s} | {st['last_bar_utc']} | 終値 {st['close']:9.3f} | z={st['z']:+5.2f} R/ATR={st['rng_atr']:4.2f} | "
            f"状態: {st['status']:<12s} ({st['side']:<5s}) | 建値: {ent_s:<16s} | +2.5ATR利確: {tp_s:<10s} | EMA20撤退: {st['exit_ema20']:.3f}"
        )
        print(
            f"           -> 推奨名目: JPY {st['notional_jpy']:+11,.0f} | 推奨ロット: {st['lot_text']} (60日戦略ボラ {st['strat_vol_60d']*100:.1f}%)"
        )

    print("\n" + "-" * 120)
    print(f" [Sleeve 2: Overnight Drift ({ov_w*100:.1f}%) — 米国引け(MOC)買い -> 翌寄り(MOO)決済]")
    print("-" * 120)
    for tk, info in daily_out["overnight"].items():
        v_sc = float(np.clip(target_vol / info["vol60"], 0.30, 2.50))
        njpy = (capital_jpy * ov_w * (1.0 / 3.0) * v_sc) if info["active"] else 0.0
        total_gross_jpy += abs(njpy)
        info["notional_jpy"] = float(njpy)
        lot_s = format_lot_recommendation(tk, njpy, info["close"], usdjpy_px)
        print(
            f"  {tk:<6s} ({info['date']}) | 終値 {info['close']:7.2f} / SMA200 {info['sma200']:7.2f} | "
            f"判定: {info['signal']:<24s} | 推奨: JPY {njpy:9,.0f} ({lot_s})"
        )

    print("\n" + "-" * 120)
    print(f" [Sleeve 3: RSI2 押し目反発 ({rsi_w*100:.1f}%) — Close>SMA200 & RSI2<15 買い / Close>SMA5 決済]")
    print("-" * 120)
    for tk, info in daily_out["rsi2"].items():
        v_sc = float(np.clip(target_vol / info["vol60"], 0.30, 2.50))
        njpy = (capital_jpy * rsi_w * (1.0 / 3.0) * v_sc) if info["active"] else 0.0
        total_gross_jpy += abs(njpy)
        info["notional_jpy"] = float(njpy)
        lot_s = format_lot_recommendation(tk, njpy, info["close"], usdjpy_px)
        print(
            f"  {tk:<6s} ({info['date']}) | 終値 {info['close']:7.2f} / SMA5 {info['sma5']:7.2f} / RSI2 {info['rsi2']:5.1f} | "
            f"判定: {info['signal']:<6s} | 推奨: JPY {njpy:9,.0f} ({lot_s})"
        )

    print("\n" + "-" * 120)
    print(f" [Sleeve 4: FX Macro ({fx_each_w*200:.0f}%: M2配分) — GBP/JPY(SPY20d) {fx_each_w*100:.1f}% + AUD/JPY(タートル) {fx_each_w*100:.1f}%]")
    print("-" * 120)
    for fk, info in daily_out.get("fx_macro", {}).items():
        v_sc = float(np.clip(target_vol / info["vol60"], 0.30, 2.50))
        njpy = (capital_jpy * fx_each_w * v_sc * info["dir"]) if info["active"] else 0.0
        total_gross_jpy += abs(njpy)
        info["notional_jpy"] = float(njpy)
        pair_lbl = "GBP/JPY" if "GBPJPY" in fk else "AUD/JPY"
        lot_s = format_lot_recommendation(pair_lbl, njpy, info["close"], usdjpy_px)
        print(
            f"  {fk:<14s} ({info['date']}) | 終値 {info['close']:7.2f} | 判定: {info['side']:<5s} | "
            f"推奨: JPY {njpy:+9,.0f} ({lot_s})"
        )

    if c1b_w > 0:
        print("\n" + "-" * 120)
        print(f" [Sleeve 5: C1b_4 ({c1b_w*100:.1f}%) — 7銘柄Crypto ドル中立クロスセクション相対強弱 (7/14/30d)]")
        print("-" * 120)
        for ck, info in daily_out.get("crypto_c1b", {}).items():
            v_sc = float(np.clip(target_vol / info["vol60"], 0.30, 2.50))
            njpy = capital_jpy * c1b_w * v_sc * info["raw_weight"]
            total_gross_jpy += abs(njpy)
            info["notional_jpy"] = float(njpy)
            print(
                f"  {ck:<6s} ({info['date']}) | 終値 {info['close']:9.3f} | 比率={info['raw_weight']:+5.2f} ({info['side']:<5s}) | "
                f"推奨: JPY {njpy:+9,.0f}"
            )

    print("\n" + "-" * 120)
    print(" [FX Watchlist (参考スクリーニングのみ / 売買対象外)]")
    print("-" * 120)
    for nm, sc_info in daily_out.get("fx_screening", {}).items():
        print(
            f"  {nm:<8s} | {sc_info['last_bar_utc']} | 終値 {sc_info['close']:9.4f} | "
            f"z={sc_info['z']:+5.2f} | R/ATR={sc_info['rng_atr']:4.2f} | {sc_info['trend']}"
        )

    gross_lev = total_gross_jpy / max(capital_jpy, 1.0)
    print("\n" + "=" * 120)
    print(f" [ポートフォリオ総括] 合計グロス名目: JPY {total_gross_jpy:,.0f} (実効レバレッジ: {gross_lev:.2f}x) | 参照USD/JPY: {usdjpy_px:.2f}")
    print(" [Event Guard 注意] 米CPI・米雇用統計・FOMC・日銀会合の『発表1時間前〜15分後』は新規見送り・建値防衛を厳守。")
    print("=" * 120)

    payload = {
        "engine_version": eng_ver,
        "generated_utc": now_utc.strftime("%Y-%m-%dT%H:%M:%SZ"),
        "capital_jpy": capital_jpy,
        "target_vol": target_vol,
        "usdjpy_rate": usdjpy_px,
        "gross_notional_jpy": total_gross_jpy,
        "gross_leverage": gross_lev,
        "fam_a_1h": fam_a_out,
        "daily_sleeves": daily_out,
    }

    if out_dir:
        os.makedirs(out_dir, exist_ok=True)
        json_path = os.path.join(out_dir, "w1_latest_signals.json")
        with open(json_path, "w", encoding="utf-8") as f:
            json.dump(payload, f, ensure_ascii=False, indent=2)

        # ペーパートレード記録用CSV追記
        csv_path = os.path.join(out_dir, "w1_signal_history.csv")
        row = {
            "timestamp_utc": payload["generated_utc"],
            "capital_jpy": capital_jpy,
            "target_vol": target_vol,
            "gross_lev": round(gross_lev, 3),
        }
        for nm, st in fam_a_out.items():
            row[f"{nm}_side"] = st["side"]
            row[f"{nm}_jpy"] = round(st["notional_jpy"], 0)
            row[f"{nm}_px"] = round(st["close"], 4)
        df_row = pd.DataFrame([row])
        df_row.to_csv(csv_path, mode="a", header=not os.path.exists(csv_path), index=False, encoding="utf-8")
        print(f"[Saved] {json_path} & {csv_path}")

    return payload


def notify_discord(text: str) -> None:
    url = os.environ.get("DISCORD_WEBHOOK_URL", "").strip()
    if not url:
        return
    try:
        body = json.dumps({"content": text[:1900]}).encode("utf-8")
        req = urllib.request.Request(url, data=body, headers={"Content-Type": "application/json", "User-Agent": "W1-Bot"})
        urllib.request.urlopen(req, timeout=10)
    except Exception as e:
        print(f"[Notify] Discord送信失敗: {e}")


def paper_auto_trade(payload: dict, out_dir: str, initial_capital: float) -> dict:
    """
    自動ペーパー売買: 前回保有(円名目)×価格変化で損益を確定 → 最新推奨名目へ自動リバランス。
    状態は w1_paper_state.json、約定は w1_paper_trades.csv、資産推移は w1_paper_equity.csv に記録。
    コスト: FX 0.35bp / Gold 1.2bp / 暗号 2bp / ETF 2bp (片道=往復の半分)。
    """
    os.makedirs(out_dir, exist_ok=True)
    st_path = os.path.join(out_dir, "w1_paper_state.json")
    state = {"initial_capital_jpy": initial_capital, "equity_jpy": initial_capital, "positions": {}, "last_px": {}}
    if os.path.exists(st_path):
        with open(st_path, "r", encoding="utf-8") as f:
            state = json.load(f)
    base_cap = float(state.get("initial_capital_jpy", state.get("equity_jpy", initial_capital)))

    cost_bps = {"USD/JPY": 0.35, "Gold": 1.2, "ETH": 2.0, "BTC": 2.0,
                "FX_MACRO_GBPJPY_SPY": 0.50, "FX_MACRO_AUDJPY_TURTLE": 0.50}
    targets, prices = {}, {}
    for nm, s in payload["fam_a_1h"].items():
        targets[nm] = s["notional_jpy"]
        prices[nm] = s["close"]
    for grp in ("overnight", "rsi2", "fx_macro"):
        for tk, s in payload["daily_sleeves"].get(grp, {}).items():
            key = f"{grp.upper()}_{tk}"
            targets[key] = s.get("notional_jpy", 0.0)
            prices[key] = s["close"]

    # 1) 前回保有の損益確定
    pnl = 0.0
    for k, n_jpy in state["positions"].items():
        p0 = state["last_px"].get(k)
        p1 = prices.get(k)
        if p0 and p1:
            pnl += n_jpy * (p1 / p0 - 1.0)
    equity = state["equity_jpy"] + pnl

    # 2) 現在資産比でターゲットを再スケールしてリバランス
    scale = equity / max(initial_capital, 1.0)
    trades, cost = [], 0.0
    new_pos = {}
    for k, tgt in targets.items():
        tgt_s = tgt * scale
        cur = state["positions"].get(k, 0.0)
        d = tgt_s - cur
        if abs(d) > 1.0:
            c_bp = cost_bps.get(k, 2.0) * 0.5
            cost += abs(d) * c_bp * 1e-4
            trades.append({"timestamp_utc": payload["generated_utc"], "instrument": k,
                           "from_jpy": round(cur), "to_jpy": round(tgt_s), "delta_jpy": round(d),
                           "price": prices.get(k)})
        if abs(tgt_s) > 1.0:
            new_pos[k] = tgt_s
    equity -= cost

    state = {"initial_capital_jpy": base_cap, "equity_jpy": equity, "positions": new_pos, "last_px": prices,
             "updated_utc": payload["generated_utc"]}
    with open(st_path, "w", encoding="utf-8") as f:
        json.dump(state, f, ensure_ascii=False, indent=2)

    if trades:
        tp = os.path.join(out_dir, "w1_paper_trades.csv")
        pd.DataFrame(trades).to_csv(tp, mode="a", header=not os.path.exists(tp), index=False, encoding="utf-8")
    ep = os.path.join(out_dir, "w1_paper_equity.csv")
    pd.DataFrame([{"timestamp_utc": payload["generated_utc"], "equity_jpy": round(equity),
                   "pnl_jpy": round(pnl), "cost_jpy": round(cost),
                   "return_total": round(equity / initial_capital - 1.0, 6)}]).to_csv(
        ep, mode="a", header=not os.path.exists(ep), index=False, encoding="utf-8")

    print(f"[Paper] 損益 {pnl:+,.0f}円 / コスト {cost:,.0f}円 / 資産 {equity:,.0f}円 / 約定 {len(trades)}件")
    return {"equity": equity, "pnl": pnl, "trades": trades}


def main():
    parser = argparse.ArgumentParser(description="W1 本番リアルタイム1時間足シグナル＆推奨ロット自動出力エンジン")
    parser.add_argument("--capital-jpy", type=float, default=1_000_000.0, help="運用元本(円) 例: 1000000")
    parser.add_argument("--target-vol", type=float, default=0.30, help="目標年率ボラ (0.30=初期安全 / 0.50=黄金本命)")
    parser.add_argument("--out-dir", type=str, default="w1_live_logs", help="JSON/CSVログ出力ディレクトリ")
    parser.add_argument("--web-json", type=str, default="", help="Webアプリ表示用の統合JSON出力先 (例: docs/data/w1_live.json)")
    parser.add_argument("--paper", action="store_true", help="自動ペーパー売買(状態保存・損益記録)を実行")
    parser.add_argument("--notify", action="store_true", help="DISCORD_WEBHOOK_URL があれば通知")
    parser.add_argument("--no-physics", action="store_true", help="旧純粋W1.0(ホークス+レヴィOFF)シャドウ比較モード")
    args = parser.parse_args()
    payload = run_live_engine(args.capital_jpy, args.target_vol, args.out_dir, use_w11_physics=(not args.no_physics))

    res = None
    if args.paper:
        res = paper_auto_trade(payload, args.out_dir, args.capital_jpy)

    if args.web_json:
        os.makedirs(os.path.dirname(os.path.abspath(args.web_json)), exist_ok=True)
        st_path = os.path.join(args.out_dir, "w1_paper_state.json")
        paper_state = json.load(open(st_path, encoding="utf-8")) if os.path.exists(st_path) else {}
        eq_curve = []
        ep_path = os.path.join(args.out_dir, "w1_paper_equity.csv")
        if os.path.exists(ep_path):
            try:
                edf = pd.read_csv(ep_path).tail(360)
                for _, er in edf.iterrows():
                    eq_curve.append({
                        "t": str(er["timestamp_utc"]),
                        "eq": round(float(er["equity_jpy"])),
                        "ret": round(float(er["return_total"]) * 100.0, 3),
                    })
            except Exception:
                eq_curve = []
        recent_trades = []
        tp_path = os.path.join(args.out_dir, "w1_paper_trades.csv")
        if os.path.exists(tp_path):
            try:
                tdf = pd.read_csv(tp_path).tail(80).iloc[::-1]
                for _, tr in tdf.iterrows():
                    px_v = float(tr["price"]) if pd.notna(tr["price"]) else 0.0
                    recent_trades.append({
                        "t": str(tr["timestamp_utc"]),
                        "inst": str(tr["instrument"]),
                        "from": round(float(tr["from_jpy"])),
                        "to": round(float(tr["to_jpy"])),
                        "delta": round(float(tr["delta_jpy"])),
                        "px": round(px_v, 3) if px_v < 1000 else round(px_v, 2),
                    })
            except Exception:
                recent_trades = []
        web_payload = {
            "engine_version": payload["engine_version"],
            "generated_utc": payload["generated_utc"],
            "capital_jpy": payload["capital_jpy"],
            "target_vol": payload["target_vol"],
            "usdjpy_rate": payload["usdjpy_rate"],
            "gross_notional_jpy": payload["gross_notional_jpy"],
            "gross_leverage": payload["gross_leverage"],
            "fam_a_1h": payload["fam_a_1h"],
            "daily_sleeves": payload["daily_sleeves"],
            "paper_state": paper_state,
            "equity_curve": eq_curve,
            "recent_trades": recent_trades,
        }
        with open(args.web_json, "w", encoding="utf-8") as f:
            json.dump(web_payload, f, ensure_ascii=False, indent=2, allow_nan=False)
        print(f"[Web JSON Saved] {args.web_json}")

    if args.notify:
        lines = [f"**W1 1h シグナル** {payload['generated_utc']} (目標ボラ{args.target_vol*100:.0f}%, レバ{payload['gross_leverage']:.2f}x)"]
        for nm, s in payload["fam_a_1h"].items():
            lines.append(f"{nm}: {s['status']} {s['side']} | {s['notional_jpy']:+,.0f}円 | {s['lot_text']}")
        if res is not None:
            lines.append(f"Paper資産: {res['equity']:,.0f}円 (今回損益 {res['pnl']:+,.0f}円, 約定{len(res['trades'])}件)")
        # 新規・決済イベントがあった時のみ通知 (毎時スパム防止)
        events = [s["status"] for s in payload["fam_a_1h"].values()]
        if any(e in ("NEW_LONG", "NEW_SHORT", "EXIT_NOW") for e in events) or datetime.now(timezone.utc).hour == 22:
            notify_discord("\n".join(lines))


if __name__ == "__main__":
    main()
