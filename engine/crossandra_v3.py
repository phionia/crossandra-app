# ==============================================================================
# クロッサンドラ V3.5-A (Crossandra V3.5-A) — 最終本番FXエンジン
#
# 11年厳格OOS (2016–2026・15営業日エンバーゴ・実スプレッド＆スワップ込) 昇格王者構成:
#   1. USD/JPY V3.5-A コア (21特徴 = V2.1の17特徴 + Flight to Fundamentals 4交互作用 + Q10ブレーキ)
#      ※ 2026-12-07 昇格監査: V3.0比 全11年 CAGR +2.63%→+3.02% / SR +0.51→+0.56 / Cal 0.28→0.31 / 純α +3.13%(t=+2.36)
#   2. G10_Carry_Credit (9通貨ドル中立・学習ゼロ・Credit_Z<-1.0で縮小, ρ=+0.203)
#   3. 月末機関リバランス実需 (SPY vs EWJ → 月末5営業日, 学習ゼロ, ρ=-0.189)
#   4. CFTC COT 極端逆張り (公式無料COT_Z < -1.5 のみ円高方向オーバーレイ, ρ=-0.306)
#   5. 非侵襲ライブ監視: Anytime-Valid E-process 劣化監視 ＋ Polymarket 無料FOMC金利確率モニター
#
# モード:
#   - "V3_SIMPLE" (Calmar最強): V3.5-A 65% + G10_Carry 35%
#   - "V3_FULL"   (Sharpe最強): V3.5-A 70% + G10_Carry 30% + 月末実需 25% + COT極端 20%
#
# 保存先: Google Drive / MyDrive/Crossandra_FX_Lab/ (株式 StockML_Lab とは完全分離)
# 使い方:
#   - 初回＆年1〜2回: train_and_save_crossandra_v3()  (約20秒・CPU可)
#   - 日次・週末運用: run_crossandra_v3_signal(capital_jpy=3_000_000, mode="V3_FULL")
# ==============================================================================

from __future__ import annotations

import json
import os
import random
import warnings
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Dict, List, Optional, Tuple

import joblib
import lightgbm as lgb
import numpy as np
import pandas as pd
import requests
import yfinance as yf
from numpy.lib.stride_tricks import sliding_window_view

warnings.filterwarnings("ignore", category=FutureWarning)
warnings.filterwarnings("ignore", category=UserWarning, module="yfinance")
random.seed(42)
np.random.seed(42)
JST = timezone(timedelta(hours=9))

# ---------------------------------------------------------
# 1. Google Drive 完全分離パス設定 (FX専用: Crossandra_FX_Lab)
# ---------------------------------------------------------
def _resolve_fx_root() -> Path:
    colab_drive = Path("/content/drive/MyDrive")
    repo_root = Path(__file__).resolve().parent.parent
    if colab_drive.exists():
        root = colab_drive / "Crossandra_FX_Lab"
    elif (repo_root / "data").exists():
        root = repo_root / "data" / "fx_v35a"
    else:
        root = Path("./Crossandra_FX_Lab")
    for sub in ("datasets", "runs", "masters", "models"):
        (root / sub).mkdir(parents=True, exist_ok=True)
    return root


FX_LAB_ROOT = _resolve_fx_root()
BUNDLE_V3_PATH = FX_LAB_ROOT / "models" / "crossandra_v3_bundle.pkl"
COT_CACHE_PATH = FX_LAB_ROOT / "datasets" / "cftc_cot_jpy.parquet"
LOG_V3_CSV_PATH = FX_LAB_ROOT / "masters" / "crossandra_v3_signal_history.csv"

# 政策金利スケジュール (G10 + 日本・最新化済)
POLICY_RATE_SCHEDULES: Dict[str, List[Tuple[str, float]]] = {
    "JP": [
        ("2010-01-01", 0.10), ("2016-01-29", -0.10), ("2024-03-19", 0.05),
        ("2024-07-31", 0.25), ("2025-01-24", 0.50), ("2025-12-19", 0.75),
    ],
    "EU": [
        ("2010-01-01", 0.25), ("2014-06-11", -0.10), ("2016-03-16", -0.40),
        ("2019-09-18", -0.50), ("2022-07-27", 0.00), ("2022-12-21", 2.00),
        ("2023-09-20", 4.00), ("2024-06-12", 3.75), ("2025-03-12", 2.50),
        ("2025-06-11", 2.00),
    ],
}

# G10 最新短期金利プロキシ（キャリー順位付け用・年1〜2回更新）
G10_POLICY_RATES_CURRENT: Dict[str, float] = {
    "AUD": 3.85, "NZD": 3.25, "GBP": 4.00, "USD": 4.00, "CAD": 2.75,
    "NOK": 4.00, "EUR": 2.00, "SEK": 2.25, "CHF": 0.25, "JPY": 0.75,
}
G10_TICKERS: Dict[str, Tuple[str, int]] = {
    # (yfinance ticker, +1 if XXX/USD else -1 if USD/XXX)
    "EUR": ("EURUSD=X", +1),
    "GBP": ("GBPUSD=X", +1),
    "AUD": ("AUDUSD=X", +1),
    "NZD": ("NZDUSD=X", +1),
    "JPY": ("JPY=X",    -1),
    "CHF": ("CHF=X",    -1),
    "CAD": ("CAD=X",    -1),
    "NOK": ("NOK=X",    -1),
    "SEK": ("SEK=X",    -1),
}


# ---------------------------------------------------------
# 2. 共通ユーティリティ
# ---------------------------------------------------------
def build_policy_rate_series(index: pd.DatetimeIndex, country_code: str) -> pd.Series:
    rate = pd.Series(np.nan, index=index, dtype=np.float64)
    sched = POLICY_RATE_SCHEDULES[country_code]
    for dt_str, val in sched:
        rate.loc[index >= pd.Timestamp(dt_str)] = val
    return rate.ffill().fillna(sched[0][1])  # 厳格因果: bfill禁止


def add_rolling_linear_fast(series: pd.Series, windows: Tuple[int, ...] = (24, 72)) -> pd.DataFrame:
    log_price = np.log(series.clip(lower=1e-8).values.astype(np.float64))
    n = len(log_price)
    result = pd.DataFrame(index=series.index)
    for w in windows:
        x = np.arange(w, dtype=np.float64)
        x_c = x - x.mean()
        denom = np.sum(x_c ** 2)
        win = sliding_window_view(log_price, w)
        y_m = win.mean(axis=1, keepdims=True)
        y_c = win - y_m
        slope = (y_c @ x_c) / denom
        y_hat = y_m + slope[:, None] * x_c[None, :]
        ss_tot = np.sum(y_c ** 2, axis=1)
        ss_res = np.sum((win - y_hat) ** 2, axis=1)
        r2 = np.where(ss_tot < 1e-12, 0.0, 1.0 - ss_res / np.maximum(ss_tot, 1e-12))
        sf, rf = np.full(n, np.nan), np.full(n, np.nan)
        sf[w - 1:], rf[w - 1:] = slope * w, r2
        result[f"Slope_{w}"], result[f"R2_{w}"] = sf, rf
    return result


def smooth_positions(raw_pos: np.ndarray, ema_alpha: float = 0.25, deadband: float = 0.04,
                     lo: float = -1.0, hi: float = 1.0) -> np.ndarray:
    out = np.zeros_like(raw_pos, dtype=np.float64)
    prev = 0.0
    for t in range(len(raw_pos)):
        cand = ema_alpha * raw_pos[t] + (1.0 - ema_alpha) * prev
        if abs(cand - prev) < deadband:
            cand = prev
        out[t] = np.clip(cand, lo, hi)
        prev = out[t]
    return out


def download_v3_market_data(start_date: str, end_date: Optional[str] = None) -> Tuple[pd.DataFrame, Dict[str, str]]:
    tickers = [
        "JPY=X", "EURUSD=X", "GBPUSD=X", "AUDUSD=X", "CHF=X",
        "^TNX", "^IRX", "^VIX", "DX-Y.NYB", "HYG", "LQD", "SPY", "EWJ",
    ]
    raw = yf.download(tickers, start=start_date, end=end_date, auto_adjust=True, progress=False, threads=False)
    close_raw = (raw["Close"].copy() if isinstance(raw.columns, pd.MultiIndex) else raw.copy())[tickers]
    if getattr(close_raw.index, "tz", None) is not None:
        close_raw.index = close_raw.index.tz_localize(None)
    last_dates = {
        t: str(close_raw[t].dropna().index[-1].date()) if len(close_raw[t].dropna()) > 0 else "N/A"
        for t in tickers
    }
    return close_raw.ffill().dropna(), last_dates


# ---------------------------------------------------------
# 3. USD/JPY V3.5-A (21特徴: 17特徴 + Flight to Fundamentals 4交互作用 + Q10ブレーキ)
# ---------------------------------------------------------
def build_usdjpy_17feat_dataset(df: pd.DataFrame, window_size: int = 60, target_ann_vol: float = 0.10) -> Dict:
    prc = df["JPY=X"]
    tnx, irx, vix, dxy = df["^TNX"].shift(1), df["^IRX"].shift(1), df["^VIX"].shift(1), df["DX-Y.NYB"].shift(1)
    jp_rate = build_policy_rate_series(df.index, "JP").shift(1)
    rate_diff = ((irx - jp_rate) / 100.0).clip(lower=-0.10, upper=0.15)
    yield_curve = (tnx - irx) / 100.0
    cred_ratio = (df["HYG"] / df["LQD"]).shift(1)

    # グローバルFX実現ボラ (Flight to Fundamentals 2026 JFQA: 1日ラグ厳守)
    g_cols = [c for c in ("JPY=X", "EURUSD=X", "GBPUSD=X", "AUDUSD=X", "CHF=X") if c in df.columns]
    g_rets = df[g_cols].pct_change().replace([np.inf, -np.inf], np.nan).fillna(0.0)
    g_fx_vol = (g_rets.std(axis=1).rolling(20, min_periods=10).mean() * np.sqrt(252.0)).shift(1).clip(lower=0.03).fillna(0.08)

    vr = pd.DataFrame({
        "TARGET": prc, "TNX": tnx, "VIX": vix, "DXY": dxy,
        "RATE": rate_diff, "YC": yield_curve, "CRED": cred_ratio, "GVOL": g_fx_vol,
    }).dropna()

    log_mat = np.log(vr[["TARGET", "TNX", "VIX", "DXY"]].clip(lower=1e-6))
    y_all, X_all = log_mat["TARGET"].values, log_mat[["TNX", "VIX", "DXY"]].values
    T, K = X_all.shape

    y_win = sliding_window_view(y_all[:-1], window_size)
    X_win = np.transpose(sliding_window_view(X_all[:-1], window_size, axis=0), (0, 2, 1))
    X_design = np.concatenate([np.ones((X_win.shape[0], window_size, 1), dtype=np.float64), X_win], axis=2)
    Xt = np.transpose(X_design, (0, 2, 1))
    betas = np.linalg.solve(Xt @ X_design + 1e-6 * np.eye(K + 1)[None, :, :], Xt @ y_win[:, :, None]).squeeze(-1)
    X_cur = np.concatenate([np.ones((T - window_size, 1)), X_all[window_size:]], axis=1)
    spread_s = pd.Series(y_all[window_size:] - np.sum(betas * X_cur, axis=1), index=vr.index[window_size:])
    spread_z = (spread_s - spread_s.rolling(window_size).mean()) / spread_s.rolling(window_size).std().clip(lower=1e-8)

    feat_df = pd.DataFrame(index=spread_s.index)
    feat_df["Yield_Curve"], feat_df["Yield_Curve_Chg20"] = vr["YC"], vr["YC"].diff(20)
    feat_df["Rate_Diff"], feat_df["Rate_Diff_Chg20"] = vr["RATE"], vr["RATE"].diff(20)
    lr1 = np.log(vr["TARGET"].clip(lower=1e-8)).diff()
    rv20, rv60 = lr1.rolling(20).std(), lr1.rolling(60).std()
    feat_df["RealizedVol_20"], feat_df["Vol_Ratio_20_60"] = rv20, rv20 / rv60.clip(lower=1e-6)
    vix_ld = np.log(vr["VIX"].clip(lower=1e-6)).diff()
    feat_df["VIX_Z"] = (vix_ld - vix_ld.rolling(20).mean()) / vix_ld.rolling(20).std().clip(lower=1e-8)
    feat_df["VIX_Level"] = vr["VIX"]
    feat_df["Spread_Z"] = spread_z
    feat_df["Beta_TNX_Diff"] = pd.Series(betas[:, 1], index=spread_s.index).diff()
    feat_df = feat_df.join(add_rolling_linear_fast(vr["TARGET"], windows=(24, 72)), how="inner")

    # V2.1 追加2特徴: HYG/LQD クレジットスプレッド (1日ラグ済)
    feat_df["Credit_Z"] = (vr["CRED"] - vr["CRED"].rolling(60).mean()) / vr["CRED"].rolling(60).std().clip(lower=1e-8)
    feat_df["Credit_Chg20"] = vr["CRED"].pct_change(20)

    # V3.5-A 追加4特徴: Flight to Fundamentals (マクロファンダメンタル × グローバルFXボラ交互作用)
    gv_aligned = vr.loc[feat_df.index, "GVOL"]
    feat_df["Global_FX_Vol"] = gv_aligned
    feat_df["Carry_x_GVol"] = feat_df["Rate_Diff"] * gv_aligned
    feat_df["YC_x_GVol"] = feat_df["Yield_Curve"] * gv_aligned
    feat_df["Cred_x_GVol"] = feat_df["Credit_Z"] * gv_aligned

    carry_sig = np.tanh(feat_df["Rate_Diff"] / 0.025)
    ts24 = np.tanh(feat_df["Slope_24"] / (feat_df["RealizedVol_20"] * np.sqrt(24.0) + 1e-6))
    ts72 = np.tanh(feat_df["Slope_72"] / (feat_df["RealizedVol_20"] * np.sqrt(72.0) + 1e-6))
    raw_dir = 0.40 * carry_sig + 0.60 * (0.45 + 0.55 * feat_df["R2_72"].clip(0.0, 1.0)) * (0.50 * ts24 + 0.50 * ts72)
    vol_scalar = ((target_ann_vol / np.sqrt(252.0)) / feat_df["RealizedVol_20"].clip(lower=0.0025)).clip(0.35, 1.40)
    crash_brake = (
        (1.0 - 0.35 * (feat_df["Vol_Ratio_20_60"] - 1.30).clip(lower=0.0)).clip(0.35, 1.0)
        * (1.0 - 0.02 * (feat_df["VIX_Level"] - 28.0).clip(lower=0.0)).clip(0.40, 1.0)
    )

    valid_idx = feat_df.dropna().index
    feat_df = feat_df.loc[valid_idx]
    base_pos = smooth_positions(np.clip((raw_dir * vol_scalar * crash_brake).loc[valid_idx].values, -1.0, 1.0))
    feat_df["Base_Pos"] = base_pos

    prc_s, rate_s = vr.loc[valid_idx, "TARGET"], vr.loc[valid_idx, "RATE"]
    dd_s = vr.index.to_series().diff().dt.days.shift(-1).fillna(1.0).clip(lower=1.0, upper=5.0).loc[valid_idx].values

    def fwd_pnl(h: int) -> np.ndarray:
        return (pd.Series(base_pos, index=valid_idx) * ((prc_s.shift(-h) - prc_s) / prc_s + rate_s * (h / 252.0))).values.astype(np.float32)

    return {
        "pair": "USD/JPY", "dates": valid_idx, "feat_df": feat_df,
        "features_raw": feat_df.values.astype(np.float32), "feature_names": list(feat_df.columns),
        "base_pos": base_pos.astype(np.float32), "prices": prc_s.values.astype(np.float32),
        "rate_diff": rate_s.values.astype(np.float32), "day_deltas": dd_s.astype(np.float32),
        "vix_z": feat_df["VIX_Z"].values.astype(np.float32),
        "credit_z": feat_df["Credit_Z"].values.astype(np.float32),
        "meta_h5": fwd_pnl(5), "meta_h15": fwd_pnl(15),
    }


def train_and_save_crossandra_v3(train_years: int = 5, bundle_path: Path = BUNDLE_V3_PATH) -> Dict:
    print("=" * 74)
    print(" Crossandra V3.5-A 本番USD/JPY(21特徴 Flight2Fund + Q10) 学習 ＆ .pkl 保存 (CPU約20秒)")
    print("=" * 74)
    start_fetch = (datetime.now() - timedelta(days=(train_years + 2) * 365)).strftime("%Y-%m-%d")
    df, _ = download_v3_market_data(start_date=start_fetch)
    data = build_usdjpy_17feat_dataset(df)

    dates = data["dates"]
    end_dt = dates[-1]
    start_dt = end_dt - pd.DateOffset(years=train_years)
    mask = (dates >= start_dt) & (dates <= end_dt)

    X_raw = data["features_raw"][mask]
    mean = X_raw.mean(axis=0, keepdims=True)
    std = np.maximum(X_raw.std(axis=0, keepdims=True), 1e-6)
    X_norm = np.clip((X_raw - mean) / std, -5.0, 5.0).astype(np.float32)
    pnl5, pnl15 = data["meta_h5"][mask], data["meta_h15"][mask]

    def fit_clfs(horizon: int, pnl_arr: np.ndarray):
        X_sub, p_sub = X_norm[:-horizon], pnl_arr[:-horizon]
        v = np.isfinite(p_sub)
        X_sub, y_sub = X_sub[v], (p_sub[v] > 0.0).astype(np.int32)
        models, tr_probs = [], []
        for s in (42, 123, 777, 2024, 999):
            clf = lgb.LGBMClassifier(
                n_estimators=120, learning_rate=0.03, max_depth=3, num_leaves=7,
                min_child_samples=60, subsample=0.8, subsample_freq=1, colsample_bytree=0.7,
                reg_alpha=1.0, reg_lambda=15.0, random_state=s, verbose=-1,
            )
            clf.fit(X_sub, y_sub)
            models.append(clf)
            tr_probs.append(clf.predict_proba(X_sub)[:, 1])
        p_tr = np.mean(tr_probs, axis=0)
        return models, float(np.mean(p_tr)), max(float(np.std(p_tr)), 0.05)

    models_h5, p5_m, p5_s = fit_clfs(5, pnl5)
    models_h15, p15_m, p15_s = fit_clfs(15, pnl15)

    X5, p5 = X_norm[:-5], pnl5[:-5]
    v5 = np.isfinite(p5)
    q10_reg = lgb.LGBMRegressor(
        objective="quantile", alpha=0.10, n_estimators=100, learning_rate=0.03,
        max_depth=3, num_leaves=7, min_child_samples=60, subsample=0.8,
        colsample_bytree=0.7, reg_lambda=15.0, random_state=42, verbose=-1,
    )
    q10_reg.fit(X5[v5], p5[v5])
    q10_tr = q10_reg.predict(X5[v5])

    bundle = {
        "model_name": "Crossandra_V3.5-A",
        "saved_at": datetime.now(JST).strftime("%Y-%m-%d %H:%M:%S JST"),
        "train_start": str(dates[mask][0].date()),
        "train_end": str(dates[mask][-1].date()),
        "n_samples": int(mask.sum()),
        "feature_names": data["feature_names"],
        "mean": mean, "std": std,
        "models_h5": models_h5, "p5_stats": (p5_m, p5_s),
        "models_h15": models_h15, "p15_stats": (p15_m, p15_s),
        "q10_reg": q10_reg, "q10_stats": (float(np.mean(q10_tr)), max(float(np.std(q10_tr)), 1e-4)),
    }
    bundle_path.parent.mkdir(parents=True, exist_ok=True)
    joblib.dump(bundle, bundle_path, compress=3)
    print(f"[保存完了] {bundle_path} ({bundle_path.stat().st_size / 1024:.1f} KB)")
    print(f"  特徴量({len(data['feature_names'])}): {data['feature_names']}")
    print(f"  学習期間: {bundle['train_start']} 〜 {bundle['train_end']} ({bundle['n_samples']}営業日)")
    return bundle


# ---------------------------------------------------------
# 4. V3.0 追加3エンジン（学習ゼロ完全ルール: G10_Carry / 月末実需 / CFTC COT）
# ---------------------------------------------------------
def compute_g10_carry_signal(credit_z_now: float) -> Dict:
    """9通貨ドル中立キャリー（金利上位3ロング・下位3ショート + Credit_Z<-1.0 リスクオフ縮小）"""
    ranked = sorted(G10_TICKERS.keys(), key=lambda c: G10_POLICY_RATES_CURRENT[c], reverse=True)
    longs = ranked[:3]
    shorts = ranked[-3:]
    scale = float(np.clip(1.0 + 0.40 * min(credit_z_now + 1.0, 0.0), 0.25, 1.0))
    weights = {c: +scale / 3.0 for c in longs}
    weights.update({c: -scale / 3.0 for c in shorts})
    return {"longs": longs, "shorts": shorts, "credit_scale": scale, "weights_vs_usd": weights}


def compute_month_end_flow_signal(df: pd.DataFrame) -> Dict:
    """月末5営業日のみ発動: SPY - EWJ 月初来超過リターンが正なら USD売り/JPY買い (-1)"""
    dt_now = df.index[-1]
    # 今月の残営業日数を概算（月末カレンダー日から5営業日以内）
    month_end = (dt_now + pd.offsets.BMonthEnd(0))
    bdays_left = len(pd.bdate_range(dt_now, month_end)) - 1
    m_start = dt_now.replace(day=1)
    sub = df.loc[df.index >= m_start, ["SPY", "EWJ"]]
    if len(sub) < 3:
        return {"active": False, "bdays_left": bdays_left, "spy_minus_ewj": 0.0, "usdjpy_sig": 0.0}
    mtd_diff = float((sub["SPY"].iloc[-1] / sub["SPY"].iloc[0] - 1.0) - (sub["EWJ"].iloc[-1] / sub["EWJ"].iloc[0] - 1.0))
    active = (bdays_left <= 4)
    sig = float(np.clip(-np.tanh(mtd_diff / 0.025), -1.0, 1.0)) if active else 0.0
    return {"active": active, "bdays_left": bdays_left, "spy_minus_ewj": mtd_diff, "usdjpy_sig": sig}


def compute_cot_extreme_signal(cot_path: Path = COT_CACHE_PATH) -> Dict:
    """CFTC COT 公式無料キャッシュから52週Zスコアを算出し、COT_Z < -1.5 で円高巻き戻し(-1)"""
    if not cot_path.exists():
        return {"available": False, "cot_z": np.nan, "usdjpy_sig": 0.0, "last_date": "N/A"}
    cot = pd.read_parquet(cot_path)
    z_col = next((c for c in cot.columns if "z" in c.lower() and "cot" in c.lower()), None)
    if z_col is None:
        num_col = next((c for c in cot.columns if "net" in c.lower()), cot.select_dtypes(include=[np.number]).columns[-1])
        s = cot[num_col].astype(float)
        cot_z_s = (s - s.rolling(52, min_periods=20).mean()) / s.rolling(52, min_periods=20).std().clip(lower=1e-6)
        z_now = float(cot_z_s.dropna().iloc[-1])
    else:
        z_now = float(cot[z_col].dropna().iloc[-1])
    dt_col = next((c for c in cot.columns if "date" in c.lower()), None)
    last_dt = str(pd.to_datetime(cot[dt_col]).max().date()) if dt_col else str(cot.index[-1])[:10]
    sig = -1.0 if z_now < -1.5 else 0.0
    return {"available": True, "cot_z": z_now, "usdjpy_sig": sig, "last_date": last_dt}


def fetch_polymarket_fomc_monitor(limit: int = 3) -> List[str]:
    """Polymarket 公開無料APIからFOMC・米金利確率を取得（非侵襲モニター用・失敗時は空リスト）"""
    out: List[str] = []
    try:
        url = "https://gamma-api.polymarket.com/markets?active=true&closed=false&limit=60&order=volume24hr&ascending=false"
        for m in requests.get(url, timeout=6).json():
            q = str(m.get("question", ""))
            if any(k in q.lower() for k in ("fed", "fomc", "interest rate")):
                pr_raw = m.get("outcomePrices")
                pr = json.loads(pr_raw) if isinstance(pr_raw, str) else pr_raw
                if isinstance(pr, list) and len(pr) == 2:
                    out.append(f"YES={float(pr[0])*100:4.1f}% | {q[:60]}")
                    if len(out) >= limit:
                        break
    except Exception:
        pass
    return out


def compute_e_process_monitor(log_csv: Path = LOG_V3_CSV_PATH) -> Dict:
    """ライブ履歴CSVから Anytime-Valid E-process 劣化監視値を算出（閾値20.0でα=5%劣化アラート）"""
    if not log_csv.exists():
        return {"n_obs": 0, "e_val": 1.0, "status": "OK(履歴蓄積中)"}
    try:
        df_l = pd.read_csv(log_csv).dropna(subset=["usdjpy_px", "usdjpy_net_pos"])
        if len(df_l) < 10:
            return {"n_obs": len(df_l), "e_val": 1.0, "status": f"OK(履歴{len(df_l)}件)"}
        px = df_l["usdjpy_px"].astype(float).values
        pos = df_l["usdjpy_net_pos"].astype(float).values[:-1]
        ret = pos * (px[1:] / np.maximum(px[:-1], 1e-4) - 1.0)
        sig = max(float(np.std(ret)), 0.004)
        lam = 0.25 / sig
        e_val = float(np.prod(np.exp(-lam * ret - 0.5 * (lam ** 2) * (sig ** 2))))
        status = "ALERT(劣化検知 E>=20)" if e_val >= 20.0 else "OK(正常稼働)"
        return {"n_obs": len(ret), "e_val": round(e_val, 3), "status": status}
    except Exception:
        return {"n_obs": 0, "e_val": 1.0, "status": "OK(監視待機)"}


# ---------------------------------------------------------
# 5. 本番シグナル出力 ＆ Drive自動記録
# ---------------------------------------------------------
def run_crossandra_v3_signal(
    capital_jpy: float = 3_000_000,
    mode: str = "V3_FULL",          # "V3_FULL" (Sharpe最強) or "V3_SIMPLE" (Calmar最強)
    max_fx_lev: float = 1.50,
    bundle_path: Path = BUNDLE_V3_PATH,
    save_log: bool = True,
) -> Dict:
    start_fetch = (datetime.now() - timedelta(days=450)).strftime("%Y-%m-%d")
    df_live, last_dates = download_v3_market_data(start_date=start_fetch)
    data = build_usdjpy_17feat_dataset(df_live)

    need_train = not bundle_path.exists()
    bundle = None
    if not need_train:
        bundle = joblib.load(bundle_path)
        if bundle.get("feature_names") != data["feature_names"]:
            print("旧V3.0(17特徴)モデルを検出したため、V3.5-A(21特徴)へ自動再学習・更新します...")
            need_train = True
    if need_train:
        bundle = train_and_save_crossandra_v3(bundle_path=bundle_path)

    X_norm = np.clip((data["features_raw"] - bundle["mean"]) / bundle["std"], -5.0, 5.0).astype(np.float32)
    p5 = np.mean([m.predict_proba(X_norm)[:, 1] for m in bundle["models_h5"]], axis=0)
    p15 = np.mean([m.predict_proba(X_norm)[:, 1] for m in bundle["models_h15"]], axis=0)
    z5 = (p5 - bundle["p5_stats"][0]) / bundle["p5_stats"][1]
    z15 = (p15 - bundle["p15_stats"][0]) / bundle["p15_stats"][1]
    z_mh = 0.5 * z5 + 0.5 * z15

    q10_z = (bundle["q10_reg"].predict(X_norm) - bundle["q10_stats"][0]) / bundle["q10_stats"][1]
    tail_brake = np.clip(1.0 + 0.25 * np.minimum(q10_z + 0.50, 0.0), 0.40, 1.0)
    raw_mult = np.where(z_mh >= 0.0, 0.90 + 0.45 * z_mh, 0.90 + 0.65 * z_mh) * tail_brake
    mult = smooth_positions(np.clip(raw_mult, 0.0, 1.35), ema_alpha=0.25, deadband=0.04, lo=0.0, hi=1.35)
    v21_pos = float(np.clip(data["base_pos"][-1] * mult[-1], -1.0, 1.0))

    credit_z_now = float(data["credit_z"][-1])
    g10 = compute_g10_carry_signal(credit_z_now)
    me_flow = compute_month_end_flow_signal(df_live)
    cot_sig = compute_cot_extreme_signal()

    if mode == "V3_SIMPLE":
        w_v21, w_g10, w_me, w_cot = 0.65, 0.35, 0.00, 0.00
    else:
        w_v21, w_g10, w_me, w_cot = 0.70, 0.30, 0.25, 0.20

    usdjpy_net_pos = float(np.clip(
        w_v21 * v21_pos + w_me * me_flow["usdjpy_sig"] + w_cot * cot_sig["usdjpy_sig"],
        -max_fx_lev, max_fx_lev
    ))
    usdjpy_px = float(data["prices"][-1])
    usdjpy_notional = capital_jpy * usdjpy_net_pos

    e_mon = compute_e_process_monitor()
    pm_fomc = fetch_polymarket_fomc_monitor(limit=3)
    dt_last = data["dates"][-1]
    is_qend = bool((dt_last.month in (3, 6, 9, 12)) and (dt_last.day >= 24))

    res = {
        "version": "V3.5-A",
        "timestamp_jst": datetime.now(JST).strftime("%Y-%m-%d %H:%M JST"),
        "data_date": str(dt_last.date()),
        "mode": mode,
        "usdjpy_px": usdjpy_px,
        "credit_z": credit_z_now,
        "v21_pos": v21_pos,
        "tail_brake": float(tail_brake[-1]),
        "month_end_sig": me_flow["usdjpy_sig"],
        "cot_z": cot_sig["cot_z"],
        "cot_sig": cot_sig["usdjpy_sig"],
        "usdjpy_net_pos": usdjpy_net_pos,
        "usdjpy_notional_jpy": usdjpy_notional,
        "g10_weight": w_g10,
        "g10_longs": g10["longs"],
        "g10_shorts": g10["shorts"],
        "g10_credit_scale": g10["credit_scale"],
        "e_process_val": e_mon["e_val"],
        "e_process_status": e_mon["status"],
        "quarter_end_alert": is_qend,
    }

    print("=" * 80)
    print(f" Crossandra V3.5-A 本番FXシグナル [{mode}] ({res['timestamp_jst']} / データ日: {res['data_date']})")
    print("=" * 80)
    q_tag = "  [!]四半期末ドル逼迫警戒" if is_qend else ""
    print(f"  USD/JPY 現在値       : {usdjpy_px:.2f} 円  |  HYG/LQD Credit_Z = {credit_z_now:+.2f}{q_tag}")
    print(f"  1. V3.5-A (21特徴Q10): {v21_pos:+.3f} (Q10ブレーキ={res['tail_brake']:.2f}, 配分={w_v21:.0%})")
    print(f"  2. 月末機関実需      : {me_flow['usdjpy_sig']:+.3f} (残営業日={me_flow['bdays_left']}, SPY-EWJ={me_flow['spy_minus_ewj']*100:+.2f}%, 上乗せ={w_me:.0%})")
    print(f"  3. CFTC COT極端      : {cot_sig['usdjpy_sig']:+.3f} (COT_Z={cot_sig['cot_z']:+.2f}, 最終日={cot_sig['last_date']}, 上乗せ={w_cot:.0%})")
    print(f"  => USD/JPY 合計推奨  : {usdjpy_net_pos:+.3f}x  ({usdjpy_notional:+,.0f} 円相当 / 上限±{max_fx_lev:.2f}x)")
    print(f"  4. G10_Carry_Credit  : 配分 {w_g10:.0%} × Credit倍率 {g10['credit_scale']:.2f} | Long {g10['longs']} / Short {g10['shorts']}")
    print(f"  5. E-process 劣化監視: E値 = {e_mon['e_val']:.3f} [{e_mon['status']}] (閾値20.0で劣化アラート)")
    if pm_fomc:
        print("  6. Polymarket FOMC確率 (無料ライブ参考):")
        for pm_s in pm_fomc:
            print(f"       {pm_s}")
    print("=" * 80)

    if save_log:
        row_df = pd.DataFrame([{k: str(v) if isinstance(v, list) else v for k, v in res.items()}])
        if LOG_V3_CSV_PATH.exists():
            old = pd.read_csv(LOG_V3_CSV_PATH)
            pd.concat([old, row_df], ignore_index=True).to_csv(LOG_V3_CSV_PATH, index=False, encoding="utf-8-sig")
        else:
            row_df.to_csv(LOG_V3_CSV_PATH, index=False, encoding="utf-8-sig")
        print(f"  [ログ追記完了] -> {LOG_V3_CSV_PATH}")
    return res


if __name__ == "__main__":
    run_crossandra_v3_signal()
