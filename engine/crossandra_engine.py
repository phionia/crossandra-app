# ==============================================================================
# Crossandra Engine (V2 + Boost V1 統合本番バックエンド)
#   - Google Drive不要・ローカル / GitHub Actions で自動動作
#   - V2 (FX LightGBM + TreeSHAP + GLD/SPY + BTC/ETH 4H + HRP/SIMPLE)
#   - Boost V1 (米国3倍MA200 + クリプト3強4H 現物1.0x)
#   - 実保有(data/holdings.json)との差分から「全決済/一部決済/買い増し/ドテン/維持」を厳密判定
#   - 結果を docs/data/latest.json と data/signal_history.csv へ書き出し
# ==============================================================================

import os
import io
import csv
import json
import math
import time
import random
import warnings
from datetime import datetime, timedelta, timezone
warnings.filterwarnings("ignore")

import joblib
import requests
import numpy as np
import pandas as pd
import yfinance as yf
from numpy.lib.stride_tricks import sliding_window_view
from scipy.cluster.hierarchy import linkage
from scipy.spatial.distance import squareform
import lightgbm as lgb

ROOT_DIR = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
MODEL_PATH = os.path.join(ROOT_DIR, "models", "crossandra_v2_bundle.pkl")
HOLDINGS_PATH = os.path.join(ROOT_DIR, "data", "holdings.json")
HISTORY_CSV_PATH = os.path.join(ROOT_DIR, "data", "signal_history.csv")
WEB_DATA_PATH = os.path.join(ROOT_DIR, "docs", "data", "latest.json")

os.makedirs(os.path.dirname(MODEL_PATH), exist_ok=True)
os.makedirs(os.path.dirname(HOLDINGS_PATH), exist_ok=True)
os.makedirs(os.path.dirname(WEB_DATA_PATH), exist_ok=True)

JST = timezone(timedelta(hours=9))
random.seed(42)
np.random.seed(42)

POLICY_RATE_SCHEDULES = {
    "JP": [
        ("2010-01-01", 0.10), ("2016-02-16", -0.10), ("2024-03-19", 0.05),
        ("2024-07-31", 0.25), ("2025-01-24", 0.50), ("2026-11-24", 1.25),
    ],
    "EU": [
        ("2010-01-01", 0.25), ("2012-07-11", 0.00), ("2014-06-11", -0.10),
        ("2015-12-09", -0.30), ("2016-03-16", -0.40), ("2019-09-18", -0.50),
        ("2022-07-27", 0.00), ("2022-09-14", 0.75), ("2022-12-21", 2.00),
        ("2023-03-22", 3.00), ("2023-09-20", 4.00), ("2024-06-12", 3.75),
        ("2024-10-23", 3.25), ("2025-03-12", 2.50), ("2025-06-11", 2.00),
        ("2026-11-24", 2.50),
    ],
}


def fetch_bis_policy_rate_schedules(start_date="2010-01-01"):
    """BIS(国際決済銀行)公式APIから日本(JP)・ユーロ圏(XM)の日次政策金利を自動取得 (失敗時は内蔵テーブルへフォールバック)"""
    schedules = {k: list(v) for k, v in POLICY_RATE_SCHEDULES.items()}
    fetched_ok = []
    for code, bis_area in (("JP", "JP"), ("EU", "XM")):
        try:
            url = f"https://stats.bis.org/api/v2/data/dataflow/BIS/WS_CBPOL/1.0/D.{bis_area}?startPeriod={start_date}&format=csv"
            r = requests.get(url, headers={"User-Agent": "Mozilla/5.0"}, timeout=15)
            if r.status_code != 200:
                continue
            rows = list(csv.reader(io.StringIO(r.text)))
            if len(rows) < 2:
                continue
            hdr = rows[0]
            t_idx = hdr.index("TIME_PERIOD")
            v_idx = hdr.index("OBS_VALUE")
            parsed = []
            for row in rows[1:]:
                if len(row) <= max(t_idx, v_idx) or not row[v_idx]:
                    continue
                try:
                    parsed.append((row[t_idx], float(row[v_idx])))
                except ValueError:
                    continue
            if not parsed:
                continue
            parsed.sort(key=lambda x: x[0])
            # 変更点のみ抽出してコンパクトなスケジュールへ変換
            compact = []
            last_val = None
            for dt_s, val in parsed:
                if last_val is None or abs(val - last_val) > 1e-6:
                    compact.append((dt_s, val))
                    last_val = val
            if compact:
                schedules[code] = compact
                fetched_ok.append(code)
        except Exception:
            continue
    source = "BIS公式API自動取得" if len(fetched_ok) == 2 else ("BIS一部取得+内蔵" if fetched_ok else "内蔵テーブル")
    return schedules, source

FEATURE_JA_MAP = {
    "Yield_Curve":       ("米イールドカーブ(10Y-3M)",    lambda v: f"{v*100:+.2f}%"),
    "Yield_Curve_Chg20": ("イールドカーブ20日変化",      lambda v: f"{v*100:+.2f}%"),
    "Rate_Diff":         ("政策金利差(キャリー)",        lambda v: f"{v*100:+.2f}%"),
    "Rate_Diff_Chg20":   ("金利差20日変化",              lambda v: f"{v*100:+.2f}%"),
    "RealizedVol_20":    ("20日実現ボラ",                lambda v: f"{v*np.sqrt(252)*100:.1f}%"),
    "Vol_Ratio_20_60":   ("短期/長期ボラ比",             lambda v: f"{v:.2f}x"),
    "VIX_Z":             ("VIX急騰Zスコア",              lambda v: f"{v:+.2f}σ"),
    "VIX_Level":         ("VIX恐怖指数",                 lambda v: f"{v:.1f}"),
    "Spread_Z":          ("金利・DXY比割安/割高",        lambda v: f"{v:+.2f}σ"),
    "Beta_TNX_Diff":     ("米10年債感応度変化",          lambda v: f"{v:+.3f}"),
    "Slope_24":          ("24日トレンド傾き",            lambda v: f"{v*100:+.2f}%"),
    "R2_24":             ("24日直線性R²",                lambda v: f"{v:.2f}"),
    "Slope_72":          ("72日トレンド傾き",            lambda v: f"{v*100:+.2f}%"),
    "R2_72":             ("72日トレンド直線性R²",        lambda v: f"{v:.2f}"),
    "Base_Pos":          ("ベース戦略強度",              lambda v: f"{v:+.2f}"),
    "Credit_Z":          ("米社債クレジットZ(HYG/LQD)",  lambda v: f"{v:+.2f}σ"),
    "Credit_Chg20":      ("社債クレジット20日変化",      lambda v: f"{v*100:+.2f}%"),
}


def load_user_config():
    zero_map = {k: 0.0 for k in ("USD/JPY", "EUR/USD", "GLD", "SPY", "BTC", "ETH", "SOL", "TQQQ", "UPRO", "SHY")}
    default_cfg = {
        "capital_jpy": 3000000, "active_strategy": "v2_hrp", "include_crypto": True,
        "rebalance_threshold": 0.05, "boost_capital_jpy": 100000, "boost_goal_jpy": 500000,
        "boost_mode": "BLEND_50_50", "account_mode": "DEMO",
        "total_savings_jpy": 60000, "locked_reserve_jpy": 150000,
        "monthly_deposit_jpy": 25000, "annual_parttime_jpy": 300000,
        "alert_only_notify": False,
        "holdings": dict(zero_map), "avg_cost": dict(zero_map), "trades": [], "equity_history": [],
        "demo_holdings": dict(zero_map), "demo_avg_cost": dict(zero_map), "demo_trades": [], "demo_equity_history": [],
    }
    if os.path.exists(HOLDINGS_PATH):
        with open(HOLDINGS_PATH, "r", encoding="utf-8") as f:
            loaded = json.load(f)
        for k, v in default_cfg.items():
            if k not in loaded:
                loaded[k] = v
            elif isinstance(v, dict):
                for sk, sv in v.items():
                    loaded[k].setdefault(sk, sv)
        return loaded
    return default_cfg


def build_policy_rate_series(index, country_code, schedules=POLICY_RATE_SCHEDULES):
    rate = pd.Series(np.nan, index=index, dtype=np.float64)
    for dt_str, val in schedules[country_code]:
        rate.loc[index >= dt_str] = val
    return rate.ffill().bfill()


def add_rolling_linear_fast(series, windows=(24, 72)):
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


def smooth_positions(raw_pos, ema_alpha=0.25, deadband=0.04, lo=-1.0, hi=1.0):
    out = np.zeros_like(raw_pos, dtype=np.float64)
    prev = 0.0
    for t in range(len(raw_pos)):
        cand = ema_alpha * raw_pos[t] + (1.0 - ema_alpha) * prev
        if abs(cand - prev) < deadband:
            cand = prev
        out[t] = np.clip(cand, lo, hi)
        prev = out[t]
    return out


def apply_1d_deadband(arr, deadband=0.06):
    out = np.zeros_like(arr, dtype=np.float64)
    cur = 0.0
    for i, target in enumerate(arr):
        t = 0.0 if not np.isfinite(target) else float(target)
        if t < 1e-4 or abs(t - cur) >= deadband:
            cur = t
        out[i] = cur
    return out


def download_daily_all(start_date):
    tickers = ["JPY=X", "EURUSD=X", "GLD", "SPY", "QQQ", "TQQQ", "UPRO", "SHY", "HYG", "LQD", "^TNX", "^IRX", "^VIX", "DX-Y.NYB"]
    raw = yf.download(tickers, start=start_date, auto_adjust=True, progress=False, threads=False)
    close_raw = (raw["Close"].copy() if isinstance(raw.columns, pd.MultiIndex) else raw.copy())
    if getattr(close_raw.index, "tz", None) is not None:
        close_raw.index = close_raw.index.tz_localize(None)
    # 欠損ティッカーがあれば個別リトライ (DX-Y.NYB失敗時はUUPで代替)
    for t in tickers:
        if t not in close_raw.columns or close_raw[t].dropna().empty:
            for cand in ([t, "UUP"] if t == "DX-Y.NYB" else [t]):
                try:
                    time.sleep(0.5)
                    r_one = yf.download(cand, start=start_date, auto_adjust=True, progress=False, threads=False)
                    s_one = r_one["Close"].squeeze() if isinstance(r_one.columns, pd.MultiIndex) else r_one["Close"]
                    if getattr(s_one.index, "tz", None) is not None:
                        s_one.index = s_one.index.tz_localize(None)
                    if not s_one.dropna().empty:
                        close_raw[t] = s_one
                        break
                except Exception:
                    continue
    close_raw = close_raw[tickers]
    last_dates = {t: str(close_raw[t].dropna().index[-1].date()) for t in tickers if len(close_raw[t].dropna()) > 0}
    df = close_raw.ffill().dropna()
    return df, last_dates


def fetch_crypto_4h_live(symbol_bin, symbol_yf, lookback_days=680):
    try:
        url = "https://data-api.binance.vision/api/v3/klines"
        cur_ms = int((pd.Timestamp.now(tz="UTC") - pd.Timedelta(days=lookback_days)).timestamp() * 1000)
        end_ms = int(pd.Timestamp.now(tz="UTC").timestamp() * 1000)
        rows, sess = [], requests.Session()
        sess.headers.update({"User-Agent": "Mozilla/5.0"})
        for _ in range(10):
            if cur_ms >= end_ms:
                break
            r = sess.get(url, params={"symbol": symbol_bin, "interval": "4h", "startTime": cur_ms, "limit": 1000}, timeout=12)
            if r.status_code != 200:
                raise RuntimeError(f"HTTP {r.status_code}")
            batch = r.json()
            if not isinstance(batch, list) or not batch:
                break
            rows.extend(batch)
            last_ms = int(batch[-1][0])
            if last_ms <= cur_ms or len(batch) < 1000:
                break
            cur_ms = last_ms + 4 * 3600 * 1000
            time.sleep(0.04)
        if len(rows) < 250:
            raise RuntimeError("Insufficient bars")
        df = pd.DataFrame(rows, columns=["ot", "Open", "High", "Low", "Close", "Volume", "ct", "q", "tr", "tb", "tq", "ig"])
        df.index = pd.to_datetime(df["ot"], unit="ms", utc=True)
        for col in ("Open", "High", "Low", "Close", "Volume"):
            df[col] = pd.to_numeric(df[col], errors="coerce")
        df = df[["Open", "High", "Low", "Close", "Volume"]].dropna()
        df = df[~df.index.duplicated(keep="last")].sort_index()
        if len(df) > 1 and (pd.Timestamp.now(tz="UTC") - df.index[-1]) < pd.Timedelta(hours=4):
            df = df.iloc[:-1]
        return df, "Binance 4H"
    except Exception:
        raw = yf.download(symbol_yf, period=f"{min(lookback_days, 720)}d", interval="1h", auto_adjust=True, progress=False)
        if isinstance(raw.columns, pd.MultiIndex):
            raw.columns = raw.columns.get_level_values(0)
        if raw.index.tz is None:
            raw.index = raw.index.tz_localize("UTC")
        df = raw.resample("4h").agg({"Open": "first", "High": "max", "Low": "min", "Close": "last", "Volume": "sum"}).dropna()
        return df, "yfinance 4H"


def build_fx_dataset(df, pair_name, ticker, country_code, carry_sign, schedules=POLICY_RATE_SCHEDULES, window_size=60, target_ann_vol=0.10):
    target_prc = df[ticker]
    tnx, irx, vix, dxy = df["^TNX"].shift(1), df["^IRX"].shift(1), df["^VIX"].shift(1), df["DX-Y.NYB"].shift(1)
    other_rate = build_policy_rate_series(df.index, country_code, schedules).shift(1)
    rate_diff = (carry_sign * (irx - other_rate) / 100.0).clip(lower=-0.10, upper=0.15)
    yc = (tnx - irx) / 100.0

    valid_raw = pd.DataFrame({"TARGET": target_prc, "TNX": tnx, "VIX": vix, "DXY": dxy, "RATE": rate_diff, "YC": yc}).dropna()
    log_mat = np.log(valid_raw[["TARGET", "TNX", "VIX", "DXY"]].clip(lower=1e-6))
    y_all, X_all = log_mat["TARGET"].values, log_mat[["TNX", "VIX", "DXY"]].values
    T, K = X_all.shape

    y_win = sliding_window_view(y_all[:-1], window_size)
    X_win = np.transpose(sliding_window_view(X_all[:-1], window_size, axis=0), (0, 2, 1))
    X_design = np.concatenate([np.ones((X_win.shape[0], window_size, 1), dtype=np.float64), X_win], axis=2)
    Xt = np.transpose(X_design, (0, 2, 1))
    betas = np.linalg.solve(Xt @ X_design + 1e-6 * np.eye(K + 1)[None, :, :], Xt @ y_win[:, :, None]).squeeze(-1)
    X_cur = np.concatenate([np.ones((T - window_size, 1)), X_all[window_size:]], axis=1)
    spread = pd.Series(y_all[window_size:] - np.sum(betas * X_cur, axis=1), index=valid_raw.index[window_size:])
    spread_z = (spread - spread.rolling(window_size).mean()) / spread.rolling(window_size).std().clip(lower=1e-8)

    feat_df = pd.DataFrame(index=spread.index)
    feat_df["Yield_Curve"], feat_df["Yield_Curve_Chg20"] = valid_raw["YC"], valid_raw["YC"].diff(20)
    feat_df["Rate_Diff"], feat_df["Rate_Diff_Chg20"] = valid_raw["RATE"], valid_raw["RATE"].diff(20)
    lr = np.log(valid_raw["TARGET"].clip(lower=1e-8)).diff()
    rv20, rv60 = lr.rolling(20).std(), lr.rolling(60).std()
    feat_df["RealizedVol_20"], feat_df["Vol_Ratio_20_60"] = rv20, rv20 / rv60.clip(lower=1e-6)
    vix_ld = np.log(valid_raw["VIX"].clip(lower=1e-6)).diff()
    feat_df["VIX_Z"] = (vix_ld - vix_ld.rolling(20).mean()) / vix_ld.rolling(20).std().clip(lower=1e-8)
    feat_df["VIX_Level"] = valid_raw["VIX"]
    feat_df["Spread_Z"] = spread_z
    feat_df["Beta_TNX_Diff"] = pd.Series(betas[:, 1], index=spread.index).diff()
    feat_df = feat_df.join(add_rolling_linear_fast(valid_raw["TARGET"], windows=(24, 72)), how="inner")

    # V2.1 追加2特徴 (HYG/LQD クレジットスプレッド・.shift(1)完全ゼロリーク)
    hyg_lqd = np.log((df["HYG"].shift(1) / df["LQD"].shift(1).clip(lower=1e-6)).clip(lower=1e-6))
    credit_z = (hyg_lqd - hyg_lqd.rolling(60).mean()) / hyg_lqd.rolling(60).std().clip(lower=1e-6)
    credit_chg20 = hyg_lqd.diff(20)
    feat_df["Credit_Z"] = credit_z.reindex(feat_df.index).ffill().fillna(0.0)
    feat_df["Credit_Chg20"] = credit_chg20.reindex(feat_df.index).ffill().fillna(0.0)

    carry_sig = np.tanh(feat_df["Rate_Diff"] / 0.025)
    tsmom_24 = np.tanh(feat_df["Slope_24"] / (feat_df["RealizedVol_20"] * np.sqrt(24.0) + 1e-6))
    tsmom_72 = np.tanh(feat_df["Slope_72"] / (feat_df["RealizedVol_20"] * np.sqrt(72.0) + 1e-6))
    raw_dir = 0.40 * carry_sig + 0.60 * (0.45 + 0.55 * feat_df["R2_72"].clip(0.0, 1.0)) * (0.50 * tsmom_24 + 0.50 * tsmom_72)
    vol_scalar = ((target_ann_vol / np.sqrt(252.0)) / feat_df["RealizedVol_20"].clip(lower=0.0025)).clip(0.35, 1.40)
    crash_brake = (1.0 - 0.35 * (feat_df["Vol_Ratio_20_60"] - 1.30).clip(lower=0.0)).clip(0.35, 1.0) * (1.0 - 0.02 * (feat_df["VIX_Level"] - 28.0).clip(lower=0.0)).clip(0.40, 1.0)

    valid_idx = feat_df.dropna().index
    feat_df = feat_df.loc[valid_idx]
    base_pos = smooth_positions(np.clip((raw_dir * vol_scalar * crash_brake).loc[valid_idx].values, -1.0, 1.0), ema_alpha=0.25, deadband=0.04)
    feat_df["Base_Pos"] = base_pos

    dd = valid_raw.index.to_series().diff().dt.days.shift(-1).fillna(1.0).clip(1.0, 5.0)
    prc_s, rate_s = valid_raw.loc[valid_idx, "TARGET"], valid_raw.loc[valid_idx, "RATE"]

    def fwd_pnl(h):
        return (pd.Series(base_pos, index=valid_idx) * ((prc_s.shift(-h) - prc_s) / prc_s + rate_s * (h / 252.0))).values.astype(np.float32)

    return {
        "pair": pair_name, "dates": valid_idx, "feat_df": feat_df,
        "features_raw": feat_df.values.astype(np.float32), "feature_names": list(feat_df.columns),
        "base_pos": base_pos.astype(np.float32), "prices": prc_s.values.astype(np.float32),
        "rate_diff": rate_s.values.astype(np.float32), "day_deltas": dd.loc[valid_idx].values.astype(np.float32),
        "vix_z": feat_df["VIX_Z"].values.astype(np.float32), "meta_h5": fwd_pnl(5), "meta_h15": fwd_pnl(15),
    }


def fit_single_pair(pair_data, train_years=5, seeds=(42, 123, 777, 2024, 999)):
    dates = pair_data["dates"]
    end_dt = dates[-1]
    mask = (dates >= end_dt - pd.DateOffset(years=train_years)) & (dates <= end_dt)
    X_raw = pair_data["features_raw"][mask]
    mean, std = X_raw.mean(axis=0, keepdims=True), np.maximum(X_raw.std(axis=0, keepdims=True), 1e-6)
    X_norm = np.clip((X_raw - mean) / std, -5.0, 5.0).astype(np.float32)
    pnl5, pnl15 = pair_data["meta_h5"][mask], pair_data["meta_h15"][mask]

    def train_clfs(h, pnl_arr):
        embargo = max(h, 15)  # 厳格15営業日エンバーゴ
        X_s, p_s = X_norm[:-embargo], pnl_arr[:-embargo]
        v = np.isfinite(p_s)
        X_s, y_s = X_s[v], (p_s[v] > 0.0).astype(np.int32)
        models, tr_ps = [], []
        for s in seeds:
            clf = lgb.LGBMClassifier(
                n_estimators=120, learning_rate=0.03, max_depth=3, num_leaves=7,
                min_child_samples=60, subsample=0.8, subsample_freq=1, colsample_bytree=0.7,
                reg_alpha=1.0, reg_lambda=15.0, random_state=s, verbose=-1
            )
            clf.fit(X_s, y_s)
            models.append(clf)
            tr_ps.append(clf.predict_proba(X_s)[:, 1])
        p_tr = np.mean(tr_ps, axis=0)
        return models, float(np.mean(p_tr)), max(float(np.std(p_tr)), 0.05)

    m5, p5m, p5s = train_clfs(5, pnl5)
    m15, p15m, p15s = train_clfs(15, pnl15)
    X5, p5 = X_norm[:-15], pnl5[:-15]
    v5 = np.isfinite(p5)
    q10 = lgb.LGBMRegressor(
        objective="quantile", alpha=0.10, n_estimators=100, learning_rate=0.03,
        max_depth=3, num_leaves=7, min_child_samples=60, subsample=0.8,
        colsample_bytree=0.7, reg_lambda=15.0, random_state=42, verbose=-1
    )
    q10.fit(X5[v5], p5[v5])
    q_tr = q10.predict(X5[v5])
    return {
        "pair": pair_data["pair"], "train_start": str(dates[mask][0].date()), "train_end": str(dates[mask][-1].date()),
        "feature_names": pair_data["feature_names"], "mean": mean, "std": std,
        "models_h5": m5, "p5_stats": (p5m, p5s), "models_h15": m15, "p15_stats": (p15m, p15s),
        "q10_reg": q10, "q10_stats": (float(np.mean(q_tr)), max(float(np.std(q_tr)), 1e-4)),
    }


def train_and_save_fx_bundle(train_years=5):
    start_fetch = (datetime.now() - timedelta(days=(train_years + 2) * 365)).strftime("%Y-%m-%d")
    df, _ = download_daily_all(start_fetch)
    schedules, rate_src = fetch_bis_policy_rate_schedules(start_date="2010-01-01")
    bundle = {
        "model_name": "Crossandra_V2", "version": "2.2.0",
        "saved_at": datetime.now(JST).strftime("%Y-%m-%d %H:%M JST"),
        "policy_rate_schedules": schedules,
        "policy_rate_source": rate_src,
        "fx_bundles": {
            "USD/JPY": fit_single_pair(build_fx_dataset(df, "USD/JPY", "JPY=X", "JP", +1, schedules), train_years),
            "EUR/USD": fit_single_pair(build_fx_dataset(df, "EUR/USD", "EURUSD=X", "EU", -1, schedules), train_years),
        },
    }
    joblib.dump(bundle, MODEL_PATH, compress=3)
    print(f"[Model Saved] {MODEL_PATH} (Policy Rates: {rate_src})")
    return bundle


def predict_fx_and_shap(pair_data, pair_bundle, use_tail_brake=True):
    X_norm = np.clip((pair_data["features_raw"] - pair_bundle["mean"]) / pair_bundle["std"], -5.0, 5.0).astype(np.float32)
    p5 = np.mean([m.predict_proba(X_norm)[:, 1] for m in pair_bundle["models_h5"]], axis=0)
    p15 = np.mean([m.predict_proba(X_norm)[:, 1] for m in pair_bundle["models_h15"]], axis=0)
    z5 = (p5 - pair_bundle["p5_stats"][0]) / pair_bundle["p5_stats"][1]
    z15 = (p15 - pair_bundle["p15_stats"][0]) / pair_bundle["p15_stats"][1]
    p_mh, z_mh = 0.5 * p5 + 0.5 * p15, 0.5 * z5 + 0.5 * z15
    q10_z = (pair_bundle["q10_reg"].predict(X_norm) - pair_bundle["q10_stats"][0]) / pair_bundle["q10_stats"][1]
    tb = np.clip(1.0 + 0.25 * np.minimum(q10_z + 0.50, 0.0), 0.40, 1.0) if use_tail_brake else np.ones_like(z_mh)
    mult = smooth_positions(np.clip(np.where(z_mh >= 0.0, 0.90 + 0.45 * z_mh, 0.90 + 0.65 * z_mh) * tb, 0.0, 1.35), ema_alpha=0.25, deadband=0.04, lo=0.0, hi=1.35)
    pos = np.clip(pair_data["base_pos"] * mult, -1.0, 1.0)

    prices, rd, dd, vz = pair_data["prices"].astype(np.float64), pair_data["rate_diff"].astype(np.float64), pair_data["day_deltas"].astype(np.float64), pair_data["vix_z"].astype(np.float64)
    n = len(prices) - 1
    pu = pos[:n]
    pp = np.concatenate([[0.0], pu[:-1]])
    ret = pu * ((prices[1:] - prices[:-1]) / prices[:-1]) + pu * (rd[:n] / 365.0) * dd[:n] - np.abs(pu) * (0.002 / 365.0) * dd[:n] - np.abs(pu - pp) * 0.00015 * (1.0 + 0.5 * np.clip(vz[:n], 0.0, 4.0))

    # TreeSHAP 要因分解 (最新日)
    X_last = X_norm[-1:]
    f_names = pair_bundle["feature_names"]
    nf = len(f_names)
    c5 = np.mean([np.asarray(m.booster_.predict(X_last, pred_contrib=True), dtype=np.float64).reshape(-1)[:nf] for m in pair_bundle["models_h5"]], axis=0)
    c15 = np.mean([np.asarray(m.booster_.predict(X_last, pred_contrib=True), dtype=np.float64).reshape(-1)[:nf] for m in pair_bundle["models_h15"]], axis=0)
    contrib = 0.5 * c5 + 0.5 * c15
    raw_row = pair_data["feat_df"].iloc[-1]
    order = np.argsort(contrib)[::-1]
    bull_factors, bear_factors = [], []
    for idx_i in order:
        if contrib[idx_i] > 0.002 and len(bull_factors) < 3:
            ja, fn = FEATURE_JA_MAP.get(f_names[idx_i], (f_names[idx_i], lambda v: f"{v:.3f}"))
            bull_factors.append({"name": ja, "value": fn(float(raw_row[f_names[idx_i]])), "impact": round(float(contrib[idx_i]), 4)})
    for idx_i in order[::-1]:
        if contrib[idx_i] < -0.002 and len(bear_factors) < 3:
            ja, fn = FEATURE_JA_MAP.get(f_names[idx_i], (f_names[idx_i], lambda v: f"{v:.3f}"))
            bear_factors.append({"name": ja, "value": fn(float(raw_row[f_names[idx_i]])), "impact": round(float(contrib[idx_i]), 4)})

    # ベース方向のキャリー vs トレンド内訳 (Colab版完全準拠)
    base_last = float(pair_data["base_pos"][-1])
    final_last = float(pos[-1])
    mult_last = float(mult[-1])
    z_last = float(z_mh[-1])
    tb_last = float(tb[-1])
    carry_c = float(0.40 * np.tanh(raw_row["Rate_Diff"] / 0.025))
    rv20_last = max(float(raw_row["RealizedVol_20"]), 1e-6)
    t24_last = float(np.tanh(raw_row["Slope_24"] / (rv20_last * np.sqrt(24.0))))
    t72_last = float(np.tanh(raw_row["Slope_72"] / (rv20_last * np.sqrt(72.0))))
    trend_c = float(0.60 * (0.45 + 0.55 * np.clip(raw_row["R2_72"], 0.0, 1.0)) * (0.5 * t24_last + 0.5 * t72_last))
    dir_ja = "買い(ロング)" if final_last > 0.01 else ("売り(ショート)" if final_last < -0.01 else "待機(ノーポジ)")
    ai_tone = "強気ブースト" if mult_last >= 1.05 else ("慎重・縮小ブレーキ" if mult_last <= 0.80 else "中立維持")

    idx_all = pair_data["dates"]
    return {
        "ret": pd.Series(ret, index=idx_all[1:]), "pos": pd.Series(pos, index=idx_all),
        "base_pos": pd.Series(pair_data["base_pos"], index=idx_all), "mult": pd.Series(mult, index=idx_all),
        "z_mh": pd.Series(z_mh, index=idx_all), "p_mh": pd.Series(p_mh, index=idx_all),
        "p5": pd.Series(p5, index=idx_all), "p15": pd.Series(p15, index=idx_all),
        "tail_brake": pd.Series(tb, index=idx_all),
        "shap": {"bull": bull_factors, "bear": bear_factors},
        "detail": {
            "dir_ja": dir_ja, "ai_tone": ai_tone,
            "base_pos": round(base_last, 2), "final_pos": round(final_last, 2),
            "mult": round(mult_last, 2), "z_mh": round(z_last, 2),
            "p5_pct": round(float(p5[-1]) * 100.0, 1), "p15_pct": round(float(p15[-1]) * 100.0, 1),
            "p_mh_pct": round(float(p_mh[-1]) * 100.0, 1), "tail_brake": round(tb_last, 2),
            "carry_contrib": round(carry_c, 2), "trend_contrib": round(trend_c, 2),
        },
    }


def build_etf_sleeve(df, ticker, core_weight=0.45, use_vix_brake=False):
    prc = df[ticker].astype(np.float64)
    vix = df["^VIX"].shift(1).ffill()
    lr = np.log(prc / prc.shift(1))
    vr = lr.rolling(20).std() / lr.rolling(60).std().clip(lower=1e-6)
    ma50, ma150 = prc.rolling(50).mean(), prc.rolling(150).mean()
    tsig = 0.5 * (prc > ma50).astype(float) + 0.5 * (prc > ma150).astype(float)
    vb = (1.0 - 0.35 * (vr - 1.35).clip(lower=0.0)).clip(0.30, 1.0)
    xb = (1.0 - 0.02 * (vix - 28.0).clip(lower=0.0)).clip(0.35, 1.0) if use_vix_brake else pd.Series(1.0, index=df.index)
    raw = np.where(tsig == 0.0, np.minimum((core_weight + (1.0 - core_weight) * tsig) * vb * xb, 0.15), (core_weight + (1.0 - core_weight) * tsig) * vb * xb)
    valid = pd.Series(raw, index=df.index).dropna()
    pos = pd.Series(smooth_positions(valid.values, ema_alpha=0.20, deadband=0.05, lo=0.0, hi=1.0), index=valid.index)
    ret = (pos.shift(1) * prc.pct_change().reindex(pos.index) - pos.diff().abs().shift(1) * 0.0003).dropna()
    p_now = float(prc.iloc[-1])
    return {
        "ret": ret, "pos": pos, "price": p_now,
        "ma50": float(ma50.iloc[-1]), "ma150": float(ma150.iloc[-1]),
        "dist_ma50_pct": round((float(ma50.iloc[-1]) / p_now - 1.0) * 100.0, 2),
        "dist_ma150_pct": round((float(ma150.iloc[-1]) / p_now - 1.0) * 100.0, 2),
    }


def compute_crypto_4h(df_4h, target_vol=0.35):
    c, h, l = df_4h["Close"].astype(np.float64), df_4h["High"].astype(np.float64), df_4h["Low"].astype(np.float64)
    vol42 = np.log(c / c.shift(1)).rolling(42).std() * np.sqrt(6 * 365)
    hh42, ll21 = h.shift(1).rolling(42).max().values, l.shift(1).rolling(21).min().values
    hh84, ll42 = h.shift(1).rolling(84).max().values, l.shift(1).rolling(42).min().values
    cv, st1, st2 = c.values, np.zeros(len(c)), np.zeros(len(c))
    s1 = s2 = 0.0
    for i in range(1, len(c)):
        if np.isfinite(hh42[i]) and np.isfinite(ll21[i]):
            if cv[i] > hh42[i]: s1 = 1.0
            elif cv[i] < ll21[i]: s1 = 0.0
        if np.isfinite(hh84[i]) and np.isfinite(ll42[i]):
            if cv[i] > hh84[i]: s2 = 1.0
            elif cv[i] < ll42[i]: s2 = 0.0
        st1[i], st2[i] = s1, s2

    ema = (
        0.30 * (c.ewm(span=18, adjust=False).mean() > c.ewm(span=54, adjust=False).mean()).astype(float).values
        + 0.40 * (c.ewm(span=36, adjust=False).mean() > c.ewm(span=120, adjust=False).mean()).astype(float).values
        + 0.30 * (c.ewm(span=72, adjust=False).mean() > c.ewm(span=240, adjust=False).mean()).astype(float).values
    )
    raw_sig = 0.50 * (0.5 * st1 + 0.5 * st2) + 0.50 * ema
    vol_sc = np.clip(target_vol / np.maximum(vol42.values, 0.18), 0.25, 1.0)
    pos_vol = pd.Series(apply_1d_deadband(raw_sig * vol_sc, deadband=0.06), index=df_4h.index)
    net_4h = (pos_vol.shift(1).fillna(0.0) * c.pct_change() - pos_vol.diff().abs().shift(1).fillna(0.0) * 0.0010).dropna()
    daily_eq = (1.0 + net_4h).resample("1D").prod().cumprod()
    daily_eq.index = daily_eq.index.tz_localize(None)

    p_now = float(c.iloc[-1])
    b7, s35 = float(h.iloc[-42:].max()), float(l.iloc[-21:].min())
    return {
        "df_4h": df_4h, "pos_vol": pos_vol, "daily_eq": daily_eq,
        "hh42_4h": pd.Series(hh42, index=df_4h.index), "ll21_4h": pd.Series(ll21, index=df_4h.index),
        "raw_sig_now": float(raw_sig[-1]), "pos_vol_now": float(pos_vol.iloc[-1]),
        "ema_pct": round(float(ema[-1]) * 100.0, 0),
        "price_usd": p_now, "last_bar_jst": df_4h.index[-1].tz_convert(JST).strftime("%m/%d %H:%M JST"),
        "buy_7d": b7, "stop_3_5d": s35,
        "dist_buy_pct": round((b7 / p_now - 1.0) * 100.0, 2),
        "dist_stop_pct": round((s35 / p_now - 1.0) * 100.0, 2),
        "don_state": f"7d={'ON' if st1[-1]>0 else 'OFF'}/14d={'ON' if st2[-1]>0 else 'OFF'}",
    }


def hrp_weights(ret_win, max_caps=None):
    cov = ret_win.cov()
    corr = ret_win.corr().fillna(0.0).clip(-1.0, 1.0)
    dist = np.sqrt(np.clip(0.5 * (1.0 - corr.values), 0.0, 1.0))
    np.fill_diagonal(dist, 0.0)
    link = linkage(squareform(dist, checks=False), method="single").astype(int)
    sort_ix = pd.Series([link[-1, 0], link[-1, 1]])
    num_items = link[-1, 3]
    while sort_ix.max() >= num_items:
        sort_ix.index = range(0, sort_ix.shape[0] * 2, 2)
        df0 = sort_ix[sort_ix >= num_items]
        i, j = df0.index, df0.values - num_items
        sort_ix[i] = link[j, 0]
        sort_ix = pd.concat([sort_ix, pd.Series(link[j, 1], index=i + 1)]).sort_index()
        sort_ix.index = range(sort_ix.shape[0])
    sort_ix = sort_ix.tolist()
    w = pd.Series(1.0, index=sort_ix, dtype=np.float64)
    clusters = [sort_ix]
    while clusters:
        clusters = [c[s:e] for c in clusters for s, e in ((0, len(c) // 2), (len(c) // 2, len(c))) if len(c) > 1]
        for i in range(0, len(clusters), 2):
            c0, c1 = clusters[i], clusters[i + 1]
            def cvar(items):
                sub = cov.iloc[items, items]
                ivp = 1.0 / np.maximum(np.diag(sub), 1e-10)
                ivp /= ivp.sum()
                return float(ivp @ sub.values @ ivp)
            v0, v1 = cvar(c0), cvar(c1)
            alpha = 1.0 - v0 / max(v0 + v1, 1e-12)
            w[c0] *= alpha; w[c1] *= (1.0 - alpha)
    out = pd.Series(w.values, index=ret_win.columns[w.index]).reindex(ret_win.columns)
    if max_caps:
        for col, cap in max_caps.items():
            if col in out.index:
                out[col] = min(out[col], cap)
    return out / out.sum()


def calc_vol_lev(s, target_vol=0.08, lookback=60, min_lev=0.1, max_lev=2.5):
    rv = s.rolling(lookback, min_periods=20).std() * np.sqrt(252.0)
    fb = float(s.iloc[:60].std() * np.sqrt(252.0)) if len(s) >= 60 else target_vol
    return (target_vol / rv.fillna(max(fb, 0.02)).clip(lower=0.015)).clip(min_lev, max_lev)


def classify_trade_action(cur_w, tgt_w, threshold=0.05):
    """実保有比率 vs 推奨比率から明確な『決済/ドテン/買い増し/維持』を判定"""
    diff = tgt_w - cur_w
    if abs(cur_w) > 0.01 and abs(tgt_w) < 0.01:
        return "CLOSE_ALL", "全決済 (撤退)"
    if cur_w * tgt_w < -0.0005:
        return "REVERSE", "ドテン決済＆反転"
    if abs(diff) < threshold:
        return "HOLD", "維持 (放置OK)"
    if cur_w == 0.0:
        return ("OPEN_LONG", "新規買い") if tgt_w > 0 else ("OPEN_SHORT", "新規売り")
    if abs(tgt_w) < abs(cur_w):
        return "TRIM", "一部決済 (縮小)"
    return "ADD", "買い増し (拡大)" if tgt_w > 0 else "売り増し (拡大)"


def run_daily_pipeline():
    if not os.path.exists(MODEL_PATH):
        bundle = train_and_save_fx_bundle(train_years=5)
    else:
        bundle = joblib.load(MODEL_PATH)
        # 旧15特徴モデルだった場合は自動で17特徴 (HYG/LQD Credit対応 V3.0) へ再学習アップグレード
        if len(bundle.get("fx_bundles", {}).get("USD/JPY", {}).get("feature_names", [])) < 17:
            print("[Auto-Upgrade] 旧15特徴モデルを検出 → V3.0 17特徴(Credit_Z/Chg20対応)へ自動再学習します...")
            bundle = train_and_save_fx_bundle(train_years=5)

    cfg = load_user_config()
    now_jst = datetime.now(JST)
    start_fetch = (datetime.now() - timedelta(days=900)).strftime("%Y-%m-%d")
    df_live, last_dates = download_daily_all(start_fetch)
    schedules, policy_rate_src = fetch_bis_policy_rate_schedules(start_date="2010-01-01")
    jp_rate_now = float(schedules["JP"][-1][1])
    eu_rate_now = float(schedules["EU"][-1][1])

    jpy_data = build_fx_dataset(df_live, "USD/JPY", "JPY=X", "JP", +1, schedules)
    eur_data = build_fx_dataset(df_live, "EUR/USD", "EURUSD=X", "EU", -1, schedules)
    jpy_hrp = predict_fx_and_shap(jpy_data, bundle["fx_bundles"]["USD/JPY"], use_tail_brake=True)
    eur_hrp = predict_fx_and_shap(eur_data, bundle["fx_bundles"]["EUR/USD"], use_tail_brake=True)
    jpy_sim = predict_fx_and_shap(jpy_data, bundle["fx_bundles"]["USD/JPY"], use_tail_brake=False)
    eur_sim = predict_fx_and_shap(eur_data, bundle["fx_bundles"]["EUR/USD"], use_tail_brake=False)

    gld_sl = build_etf_sleeve(df_live, "GLD", core_weight=0.45, use_vix_brake=False)
    spy_sl = build_etf_sleeve(df_live, "SPY", core_weight=0.50, use_vix_brake=True)

    df_btc, src_c = fetch_crypto_4h_live("BTCUSDT", "BTC-USD", 680)
    df_eth, _ = fetch_crypto_4h_live("ETHUSDT", "ETH-USD", 680)
    df_sol, _ = fetch_crypto_4h_live("SOLUSDT", "SOL-USD", 240)
    btc_4h = compute_crypto_4h(df_btc)
    eth_4h = compute_crypto_4h(df_eth)
    sol_4h = compute_crypto_4h(df_sol)

    # V2 スリーブ計算 (HRP & SIMPLE 両方を事前計算してUIで即切替!)
    def build_v2_alloc(j_pred, e_pred, mode_str, inc_crypto):
        idx_b = j_pred["ret"].index.intersection(e_pred["ret"].index).intersection(gld_sl["ret"].index).intersection(spy_sl["ret"].index)
        r_b = btc_4h["daily_eq"].reindex(idx_b, method="ffill").dropna().pct_change().dropna()
        r_e = eth_4h["daily_eq"].reindex(idx_b, method="ffill").dropna().pct_change().dropna()
        idx = idx_b.intersection(r_b.index).intersection(r_e.index) if inc_crypto else idx_b
        r_crp = (0.65 * r_b.reindex(idx).fillna(0.0) + 0.35 * r_e.reindex(idx).fillna(0.0)) if inc_crypto else pd.Series(0.0, index=idx)
        r_fx = 0.85 * j_pred["ret"].reindex(idx) + 0.15 * e_pred["ret"].reindex(idx)

        lf = calc_vol_lev(r_fx, 0.08, max_lev=2.5)
        lg = calc_vol_lev(gld_sl["ret"].reindex(idx), 0.08, max_lev=1.2)
        ls = calc_vol_lev(spy_sl["ret"].reindex(idx), 0.08, max_lev=1.2)
        lc = calc_vol_lev(r_crp, 0.08, min_lev=0.10, max_lev=0.60) if inc_crypto else pd.Series(0.0, index=idx)

        cols = ["FX", "GLD", "SPY", "CRYPTO"] if inc_crypto else ["FX", "GLD", "SPY"]
        sl_df = pd.DataFrame({
            "FX": r_fx * lf.shift(1).bfill(), "GLD": gld_sl["ret"].reindex(idx) * lg.shift(1).bfill(),
            "SPY": spy_sl["ret"].reindex(idx) * ls.shift(1).bfill(), "CRYPTO": r_crp * lc.shift(1).bfill(),
        }, index=idx)[cols]
        w_l = hrp_weights(sl_df.iloc[-126:], {"CRYPTO": 0.18} if inc_crypto else None) if mode_str == "HRP" else pd.Series(
            {"FX": 0.35, "GLD": 0.25, "SPY": 0.25, "CRYPTO": 0.15} if inc_crypto else {"FX": 0.40, "GLD": 0.30, "SPY": 0.30}
        )
        pl_series = calc_vol_lev((sl_df * w_l).sum(axis=1), 0.12, min_lev=0.4, max_lev=3.5)

        def calc_day_alloc(k_idx):
            pl = float(pl_series.iloc[k_idx])
            raw_spot = {
                "GLD": float(gld_sl["pos"].iloc[k_idx]) * float(lg.iloc[k_idx]) * float(w_l["GLD"]) * pl,
                "SPY": float(spy_sl["pos"].iloc[k_idx]) * float(ls.iloc[k_idx]) * float(w_l["SPY"]) * pl,
            }
            if inc_crypto:
                cm = float(lc.iloc[k_idx]) * float(w_l["CRYPTO"]) * pl
                b_pos_k = btc_4h["pos_vol_now"] if k_idx == -1 else float(btc_4h["pos_vol"].resample("1D").last().dropna().iloc[max(-len(btc_4h["pos_vol"]), k_idx)])
                e_pos_k = eth_4h["pos_vol_now"] if k_idx == -1 else float(eth_4h["pos_vol"].resample("1D").last().dropna().iloc[max(-len(eth_4h["pos_vol"]), k_idx)])
                raw_spot["BTC"] = 0.65 * b_pos_k * cm
                raw_spot["ETH"] = 0.35 * e_pos_k * cm
            else:
                raw_spot["BTC"] = 0.0
                raw_spot["ETH"] = 0.0

            sp_sc = min(1.0, 1.0 / max(sum(abs(v) for v in raw_spot.values()), 1e-6))
            alloc_d = {k: round(v * sp_sc, 4) for k, v in raw_spot.items()}
            pj, pe = float(j_pred["pos"].iloc[k_idx]), float(e_pred["pos"].iloc[k_idx])
            fm = float(lf.iloc[k_idx]) * float(w_l["FX"]) * pl
            fs = min(1.0, 1.50 / max((0.85 * abs(pj) + 0.15 * abs(pe)) * fm, 1e-6))
            alloc_d["USD/JPY"] = round(0.85 * pj * fm * fs, 4)
            alloc_d["EUR/USD"] = round(0.15 * pe * fm * fs, 4)
            return alloc_d, pl

        alloc_now, pl_now = calc_day_alloc(-1)
        alloc_prev, _ = calc_day_alloc(-2)
        port_daily_ret = (sl_df * w_l).sum(axis=1) * pl_series.shift(1).bfill()
        return alloc_now, alloc_prev, {k: round(float(v), 4) for k, v in w_l.items()}, round(pl_now, 2), port_daily_ret

    alloc_v2_hrp, prev_v2_hrp, w_hrp_map, lev_v2_hrp, ret_v2_hrp = build_v2_alloc(jpy_hrp, eur_hrp, "HRP", True)
    alloc_v2_hrp_3a, prev_v2_hrp_3a, w_hrp_3a_map, lev_v2_hrp_3a, _ = build_v2_alloc(jpy_hrp, eur_hrp, "HRP", False)
    alloc_v2_sim, prev_v2_sim, w_sim_map, lev_v2_sim, _ = build_v2_alloc(jpy_sim, eur_sim, "SIMPLE", True)

    # Boost V1 計算 (米国3倍MA200 + クリプト3強4H 現物1.0x)
    qqq_s = df_live["QQQ"].astype(np.float64)
    qqq_ma200 = qqq_s.rolling(200).mean()
    qqq_now, ma200_now = float(qqq_s.iloc[-1]), float(qqq_ma200.iloc[-1])
    us3x_on = qqq_now > ma200_now

    def build_boost_alloc(bmode):
        wu = 1.0 if bmode == "US3X_ONLY" else (0.0 if bmode == "CRYPTO_ONLY" else 0.50)
        wc = 1.0 - wu
        a = {"TQQQ": 0.0, "UPRO": 0.0, "BTC": 0.0, "ETH": 0.0, "SOL": 0.0, "SHY": 0.0}
        if wu > 0:
            if us3x_on:
                a["TQQQ"] = round(wu * 0.50, 4)
                a["UPRO"] = round(wu * 0.50, 4)
            else:
                a["SHY"] += wu
        if wc > 0:
            used = 0.0
            for nm, cw, res_c in (("BTC", 0.40, btc_4h), ("ETH", 0.30, eth_4h), ("SOL", 0.30, sol_4h)):
                val = wc * cw * res_c["raw_sig_now"]
                a[nm] = round(val, 4)
                used += val
            a["SHY"] = round(a["SHY"] + max(0.0, wc - used), 4)
        return a

    usdjpy = float(df_live["JPY=X"].iloc[-1])
    eurusd = float(df_live["EURUSD=X"].iloc[-1])
    prices = {
        "USD/JPY": {"usd": round(usdjpy, 3), "jpy_unit": round(usdjpy * 10000.0, 2), "unit": "万通貨"},
        "EUR/USD": {"usd": round(eurusd, 4), "jpy_unit": round(eurusd * usdjpy * 10000.0, 2), "unit": "万通貨"},
        "GLD":     {"usd": round(gld_sl["price"], 2), "jpy_unit": round(gld_sl["price"] * usdjpy, 1), "unit": "株"},
        "SPY":     {"usd": round(spy_sl["price"], 2), "jpy_unit": round(spy_sl["price"] * usdjpy, 1), "unit": "株"},
        "TQQQ":    {"usd": round(float(df_live["TQQQ"].iloc[-1]), 2), "jpy_unit": round(float(df_live["TQQQ"].iloc[-1]) * usdjpy, 1), "unit": "株"},
        "UPRO":    {"usd": round(float(df_live["UPRO"].iloc[-1]), 2), "jpy_unit": round(float(df_live["UPRO"].iloc[-1]) * usdjpy, 1), "unit": "株"},
        "SHY":     {"usd": round(float(df_live["SHY"].iloc[-1]), 2), "jpy_unit": round(float(df_live["SHY"].iloc[-1]) * usdjpy, 1), "unit": "株"},
        "BTC":     {"usd": round(btc_4h["price_usd"], 1), "jpy_unit": round(btc_4h["price_usd"] * usdjpy, 0), "unit": "BTC"},
        "ETH":     {"usd": round(eth_4h["price_usd"], 2), "jpy_unit": round(eth_4h["price_usd"] * usdjpy, 0), "unit": "ETH"},
        "SOL":     {"usd": round(sol_4h["price_usd"], 2), "jpy_unit": round(sol_4h["price_usd"] * usdjpy, 0), "unit": "SOL"},
    }

    # リスク状態判定
    vix_now = float(df_live["^VIX"].iloc[-1])
    tnx_now, irx_now = float(df_live["^TNX"].iloc[-1]), float(df_live["^IRX"].iloc[-1])
    jpy_vr = float(jpy_data["feat_df"]["Vol_Ratio_20_60"].iloc[-1])
    jpy_z = float(jpy_hrp["z_mh"].iloc[-1])
    jpy_tb = float(jpy_hrp["tail_brake"].iloc[-1])

    if vix_now >= 28.0 or jpy_tb < 0.75 or jpy_vr >= 1.50:
        risk_state = {"level": "danger", "label": "警戒モード", "detail": "テールブレーキ／ボラ警戒発動中"}
    elif vix_now >= 20.0 or jpy_z < -0.5 or jpy_vr >= 1.25:
        risk_state = {"level": "warn", "label": "やや警戒", "detail": "FX確信度低下・控えめ運用中"}
    else:
        risk_state = {"level": "ok", "label": "通常モード", "detail": "全エンジン正常稼働中"}

    # チャート用軽量時系列データ (スマホでヌルヌル描画!)
    tail90_fx = jpy_hrp["pos"].iloc[-90:]
    jpy90 = df_live["JPY=X"].reindex(tail90_fx.index).ffill()
    btc90_c = btc_4h["df_4h"]["Close"].resample("1D").last().dropna().iloc[-90:]
    btc90_hh = btc_4h["hh42_4h"].resample("1D").last().reindex(btc90_c.index).ffill().bfill()
    btc90_ll = btc_4h["ll21_4h"].resample("1D").last().reindex(btc90_c.index).ffill().bfill()
    qqq120 = qqq_s.iloc[-120:]
    ma120 = qqq_ma200.iloc[-120:]

    # 直近5営業日の USD/JPY シグナル推移 (Colab版 ▶4 完全再現)
    fx_recent_5d = []
    for k in range(-5, 0):
        d_k = jpy_hrp["pos"].index[k]
        p_k = float(df_live["JPY=X"].reindex([d_k]).ffill().iloc[0])
        fx_recent_5d.append({
            "date": str(d_k.date()),
            "price": round(p_k, 2),
            "base_pos": round(float(jpy_hrp["base_pos"].iloc[k]), 2),
            "p_mh_pct": round(float(jpy_hrp["p_mh"].iloc[k]) * 100.0, 1),
            "z_mh": round(float(jpy_hrp["z_mh"].iloc[k]), 2),
            "tail_brake": round(float(jpy_hrp["tail_brake"].iloc[k]), 2),
            "final_pos": round(float(jpy_hrp["pos"].iloc[k]), 2),
        })

    # 直近252日 実測円建て共分散行列 (アプリ上で 1日/1ヶ月 95%VaR・年率ボラをリアルタイム算出)
    r_jpy_fx = df_live["JPY=X"].pct_change()
    cov_assets = ["USD/JPY", "EUR/USD", "GLD", "SPY", "TQQQ", "UPRO", "SHY", "BTC", "ETH", "SOL"]
    ret_map = {
        "USD/JPY": r_jpy_fx,
        "EUR/USD": df_live["EURUSD=X"].pct_change(),
    }
    for tk in ("GLD", "SPY", "TQQQ", "UPRO", "SHY"):
        ret_map[tk] = (1.0 + df_live[tk].pct_change()) * (1.0 + r_jpy_fx) - 1.0
    for nm, res_c in (("BTC", btc_4h), ("ETH", eth_4h), ("SOL", sol_4h)):
        c_d = res_c["df_4h"]["Close"].resample("1D").last().dropna()
        c_d.index = c_d.index.tz_localize(None)
        r_c = c_d.reindex(df_live.index, method="ffill").pct_change()
        ret_map[nm] = (1.0 + r_c) * (1.0 + r_jpy_fx) - 1.0
    cov_df = pd.DataFrame(ret_map)[cov_assets].dropna().iloc[-252:]
    if len(cov_df) < 30:
        cov_df = pd.DataFrame(ret_map)[cov_assets].fillna(0.0).iloc[-252:]
    cov_mat = [[round(float(v), 8) for v in row] for row in cov_df.cov().values]

    # モデル学習メタ情報 & 寿命チェック (100日超で再学習推奨)
    jpy_meta = bundle["fx_bundles"]["USD/JPY"]
    try:
        train_end_dt = datetime.strptime(jpy_meta["train_end"], "%Y-%m-%d")
        model_age_days = max(0, (datetime.now() - train_end_dt).days)
    except Exception:
        model_age_days = 0

    # ★ 解析データ①: 全銘柄の騰落率・モメンタムヒートマップ (1D / 1W / 1M / 3M / 1Y / 1Y高値比DD)
    def calc_series_perf(name, s_prc):
        s_clean = s_prc.dropna().astype(np.float64)
        if len(s_clean) < 2:
            return {"asset": name, "r1d": 0.0, "r1w": 0.0, "r1m": 0.0, "r3m": 0.0, "r1y": 0.0, "dd1y": 0.0}
        now_v = float(s_clean.iloc[-1])
        def ret_lb(n_bars):
            if len(s_clean) <= n_bars:
                base_v = float(s_clean.iloc[0])
            else:
                base_v = float(s_clean.iloc[-1 - n_bars])
            return round((now_v / max(base_v, 1e-9) - 1.0) * 100.0, 2)
        peak_1y = float(s_clean.iloc[-min(len(s_clean), 252):].max())
        dd_1y = round((now_v / max(peak_1y, 1e-9) - 1.0) * 100.0, 2)
        return {"asset": name, "r1d": ret_lb(1), "r1w": ret_lb(5), "r1m": ret_lb(21), "r3m": ret_lb(63), "r1y": ret_lb(252), "dd1y": dd_1y}

    btc_d_s = btc_4h["df_4h"]["Close"].resample("1D").last().dropna()
    eth_d_s = eth_4h["df_4h"]["Close"].resample("1D").last().dropna()
    sol_d_s = sol_4h["df_4h"]["Close"].resample("1D").last().dropna()
    asset_performance = [
        calc_series_perf("USD/JPY", df_live["JPY=X"]),
        calc_series_perf("EUR/USD", df_live["EURUSD=X"]),
        calc_series_perf("GLD", df_live["GLD"]),
        calc_series_perf("SPY", df_live["SPY"]),
        calc_series_perf("QQQ", df_live["QQQ"]),
        calc_series_perf("TQQQ", df_live["TQQQ"]),
        calc_series_perf("UPRO", df_live["UPRO"]),
        calc_series_perf("SHY", df_live["SHY"]),
        calc_series_perf("BTC", btc_d_s),
        calc_series_perf("ETH", eth_d_s),
        calc_series_perf("SOL", sol_d_s),
    ]

    # ★ 解析データ②: 直近1年 戦略パフォーマンス対決 (Crossandra V2 HRP vs SPY vs TQQQ vs BTC)
    idx_1y = ret_v2_hrp.index[-min(len(ret_v2_hrp), 252):]
    def summarize_curve(ret_s):
        r = ret_s.reindex(idx_1y).fillna(0.0).astype(np.float64)
        eq = (1.0 + r).cumprod() * 100.0
        tot = round(float(eq.iloc[-1] - 100.0), 2)
        dd = (eq / eq.cummax() - 1.0) * 100.0
        mdd = round(float(dd.min()), 2)
        vol = float(r.std() * np.sqrt(252.0))
        sharpe = round(float((r.mean() * 252.0) / max(vol, 1e-6)), 2)
        # グラフ用に最大60点へ軽量間引き
        step = max(1, len(eq) // 60)
        pts = [round(float(v), 2) for v in eq.iloc[::step].values]
        if pts[-1] != round(float(eq.iloc[-1]), 2):
            pts.append(round(float(eq.iloc[-1]), 2))
        return {"ret_1y": tot, "max_dd": mdd, "sharpe": sharpe, "curve": pts}

    btc_ret_1d = btc_d_s.copy()
    btc_ret_1d.index = btc_ret_1d.index.tz_localize(None)
    strategy_perf_1y = {
        "dates": [str(d.date()) for d in idx_1y[::max(1, len(idx_1y) // 60)]],
        "v2_hrp": summarize_curve(ret_v2_hrp),
        "spy":    summarize_curve(df_live["SPY"].pct_change()),
        "tqqq":   summarize_curve(df_live["TQQQ"].pct_change()),
        "btc":    summarize_curve(btc_ret_1d.reindex(df_live.index, method="ffill").pct_change()),
    }

    # ★ 解析データ③: AI入力15特徴量フルモニター (USD/JPY 最新値)
    jpy_raw_last = jpy_data["feat_df"].iloc[-1]
    fx_features_snapshot = []
    for fn in jpy_data["feature_names"]:
        ja_lbl, fmt_fn = FEATURE_JA_MAP.get(fn, (fn, lambda v: f"{v:.3f}"))
        val = float(jpy_raw_last[fn])
        fx_features_snapshot.append({"key": fn, "name": ja_lbl, "display": fmt_fn(val), "raw": round(val, 5)})

    # 過去履歴ログ読み込み (デモ推移チャート用)
    hist_row = {
        "Date": str(df_live.index[-1].date()), "Run_JST": now_jst.strftime("%Y-%m-%d %H:%M"),
        "USDJPY": round(usdjpy, 3), "VIX": round(vix_now, 2), "USDJPY_Z": round(jpy_z, 3),
        "QQQ_Above_MA200": int(us3x_on), "BTC_USD": round(btc_4h["price_usd"], 1),
        "W_USDJPY": alloc_v2_hrp["USD/JPY"], "W_GLD": alloc_v2_hrp["GLD"],
        "W_SPY": alloc_v2_hrp["SPY"], "W_BTC": alloc_v2_hrp["BTC"], "W_ETH": alloc_v2_hrp["ETH"],
    }
    new_df = pd.DataFrame([hist_row])
    if os.path.exists(HISTORY_CSV_PATH):
        old_df = pd.read_csv(HISTORY_CSV_PATH)
        hist_df = pd.concat([old_df[old_df["Date"] != hist_row["Date"]], new_df], ignore_index=True).tail(365)
    else:
        hist_df = new_df
    hist_df.to_csv(HISTORY_CSV_PATH, index=False)

    # ★ Crossandra V3.0 4軸物理装甲・CTA_NE6_VT12・厳選14本因果HRP・MOT・FX V3ルール統合
    from engine.v3_armors_and_hrp import run_v3_macro_bundle
    v3_bundle = run_v3_macro_bundle()
    arm = v3_bundle["armors"]
    cta_vt12 = v3_bundle["cta_vt12"]
    hrp14 = v3_bundle["hrp14"]
    fx_r3 = v3_bundle["fx_v3_rules"]

    # V3.0 拡張ETF価格を prices へマージ
    for tk, p_usd in v3_bundle.get("extra_prices_usd", {}).items():
        if tk not in prices:
            prices[tk] = {"usd": round(float(p_usd), 2), "jpy_unit": round(float(p_usd) * usdjpy, 1), "unit": "株"}

    # FX Crossandra V3.0 ポジション計算 (V2.1 17特徴 + G10_Carry + 月末実需 + COT極端)
    v21_jpy_pos = float(jpy_hrp["pos"].iloc[-1])
    v21_eur_pos = float(eur_hrp["pos"].iloc[-1])
    v3_fx_simple_jpy = float(np.clip(0.65 * v21_jpy_pos + 0.35 * fx_r3["g10_carry_sig"], -1.0, 1.0))
    v3_fx_full_jpy = float(np.clip(
        0.70 * v21_jpy_pos + 0.30 * fx_r3["g10_carry_sig"] + 0.25 * fx_r3["eom_sig"] + 0.20 * fx_r3["cot_sig"],
        -1.0, 1.0,
    ))

    # V3.0 グランドマスター実効配分 (4軸物理装甲 × MOT外殻ブレーキ × CTA_NE6_VT12 + FX V3.0 Return Stacking 1.5x)
    w_outer = arm["w_mot"]
    w_us_eff = round(0.65 * arm["w_us_final"] * w_outer, 4)   # US大型35% + US中小型30% の実効枠
    w_jp_eff = round(0.15 * arm["w_er_n225"] * w_outer, 4)    # JP大型/PEAD 15% の実効枠
    w_cta_eff = round(0.20 * w_outer, 4)                      # 第4の柱 CTA_NE6_VT12 20%
    alloc_v3_gm = {
        "SPY": round(w_us_eff * 0.55, 4),
        "IWM": round(w_us_eff * 0.45, 4),
        "EWJ": w_jp_eff,
    }
    for tk, cw in cta_vt12["weights"].items():
        if tk == "JPY_CASH":
            continue
        alloc_v3_gm[tk] = round(alloc_v3_gm.get(tk, 0.0) + w_cta_eff * cw, 4)
    # FX V3.0 フル版を Return Stacking (上限1.50倍) で上乗せ
    alloc_v3_gm["USD/JPY"] = round(v3_fx_full_jpy * 1.25, 4)
    alloc_v3_gm["EUR/USD"] = round(v21_eur_pos * 0.25, 4)

    # 第3エンジン: 厳選14本因果HRP (ETFネッティング × MOT外殻)
    alloc_v3_hrp14 = {tk: round(w * w_outer, 4) for tk, w in hrp14["net_alloc"].items() if tk in prices}

    # FX専用 Crossandra V3.0 フル版
    alloc_v3_fx = {
        "USD/JPY": round(v3_fx_full_jpy * 1.30, 4),
        "EUR/USD": round(v21_eur_pos * 0.20, 4),
    }

    # ★ 日本株 短期高頻度スイング×6大テーマ (02) ＆ 東証TDnet一次材料レーダー (03)
    try:
        from engine.jp_short_and_tdnet import run_jp_short_term_engine, run_tdnet_catalyst_scan
        jp_short = run_jp_short_term_engine(check_news=True, save_log=True)
        for tk, p_jpy in jp_short.get("jp_prices_jpy", {}).items():
            prices[tk] = {
                "usd": round(float(p_jpy), 1), "jpy_unit": round(float(p_jpy), 1),
                "unit": "株", "currency": "JPY", "name": jp_short["jp_names"].get(tk, tk),
            }
        alloc_jp_short = jp_short.get("net_weights", {})
    except Exception as e:
        print(f"[WARN] JP short-term engine skipped: {e}")
        jp_short = None
        alloc_jp_short = {}

    try:
        from engine.jp_short_and_tdnet import run_tdnet_catalyst_scan
        tdnet_res = run_tdnet_catalyst_scan(min_score=22, parse_pdf=True, lookback_days=4)
    except Exception as e:
        print(f"[WARN] TDnet radar skipped: {e}")
        tdnet_res = None

    # ★ シャドウ枠専用: 2次メタラベリングAIオーバーレイ (既存モデルの仕組み・配分は一切不変)
    try:
        from engine.meta_labeling import run_meta_labeling_overlay
        meta_res = run_meta_labeling_overlay(
            jp_short=jp_short,
            alloc_jp_short=alloc_jp_short,
            alloc_v3_fx=alloc_v3_fx,
            jpy_data=jpy_data,
            jpy_hrp=jpy_hrp,
            fx_bundle=bundle,
            df_live=df_live,
        )
        alloc_jp_meta = meta_res["jp_alloc_meta"]
        alloc_fx_meta = meta_res["fx_alloc_meta"]
        meta_web_summary = {
            "saved_at": meta_res["saved_at"],
            "version": meta_res["version"],
            "jp_oos": meta_res["jp_oos"],
            "fx_oos": meta_res["fx_oos"],
            "jp_train_events": meta_res["jp_train_events"],
            "fx_train_events": meta_res["fx_train_events"],
            "jp_decisions": meta_res["jp_decisions"],
            "fx_decision": meta_res["fx_decision"],
        }
    except Exception as e:
        print(f"[WARN] Meta-labeling overlay skipped: {e}")
        alloc_jp_meta = dict(alloc_jp_short)
        alloc_fx_meta = dict(alloc_v3_fx)
        meta_web_summary = {}

    # Web配信用ペイロードの軽量化のため内部特徴量マップは除外
    jp_short_web = {k: v for k, v in jp_short.items() if k != "latest_stock_features"} if isinstance(jp_short, dict) else jp_short

    # ★ 新モデル: StockML V3.4-Hybrid Mini-Aladdin (2026-12-10 6年A/B勝者統合版)
    stockml_v3_web = {}
    sm_ohlc = {}
    alloc_sm_us_r04 = {}
    alloc_sm_us_r04_cta = {}
    alloc_sm_jp5 = {}
    alloc_sm_cta = {}
    alloc_sm_commod6 = {}
    alloc_sm_hrp14 = {}
    alloc_sm_all = {}
    try:
        from engine.auto_trade_v3_engine import get_v3_target_portfolio
        from engine.jp_short_and_tdnet import JP_NAMES
        sm_res = get_v3_target_portfolio(
            us_capital_jpy=3_500_000, cta_capital_jpy=1_500_000,
            hrp14_capital_jpy=2_000_000, jp_capital_jpy=3_000_000,
            commod6_capital_jpy=1_500_000,
            r04_recycle_to_cta=False,
            use_jp_us_mild_brake=False, enable_exdiv_filter=True,
            enable_stooq_crosscheck=True, save_files=True,
        )
        for tk, p_usd in sm_res.get("extra_prices_usd", {}).items():
            if tk not in prices:
                prices[tk] = {"usd": round(float(p_usd), 2), "jpy_unit": round(float(p_usd) * usdjpy, 1), "unit": "株"}
        for tk, p_jpy in sm_res.get("jp_prices_jpy", {}).items():
            if tk not in prices:
                prices[tk] = {"usd": round(float(p_jpy), 1), "jpy_unit": round(float(p_jpy), 1), "unit": "株", "currency": "JPY", "name": JP_NAMES.get(tk, tk)}

        alloc_sm_us_r04 = {o["ticker"]: float(o["weight"]) for o in sm_res.get("us_orders", []) if o["ticker"] in prices}
        alloc_sm_us_r04_cta = {o["ticker"]: float(o["weight"]) for o in sm_res.get("us_r04_cta_orders", []) if o["ticker"] in prices}
        alloc_sm_cta = {o["ticker"]: float(o["weight"]) for o in sm_res.get("cta_orders", []) if o["ticker"] in prices}
        alloc_sm_commod6 = {o["ticker"]: float(o["weight"]) for o in sm_res.get("commod6_orders", []) if o["ticker"] in prices}
        alloc_sm_hrp14 = {o["ticker"]: float(o["weight"]) for o in sm_res.get("hrp13_orders", sm_res.get("hrp14_orders", [])) if o["ticker"] in prices}
        alloc_sm_jp5 = {tk: float(w) for tk, w in sm_res.get("jp_net_weights", {}).items() if tk in prices}

        # ★新V3.4 E3ハイブリッド統合マスター (6年実測 CAGR 22.59%, SR 1.80, DSR 95.7%: US R04->CTA 35% + JP5 30% + HRP13無ヘッジ 20% + COMMOD6 15%)
        us_core_alloc = alloc_sm_us_r04_cta if alloc_sm_us_r04_cta else alloc_sm_us_r04
        real_asset_alloc = alloc_sm_commod6 if alloc_sm_commod6 else alloc_sm_cta
        for sl_alloc, sl_w in ((us_core_alloc, 0.35), (alloc_sm_jp5, 0.30), (alloc_sm_hrp14, 0.20), (real_asset_alloc, 0.15)):
            for tk, w in sl_alloc.items():
                alloc_sm_all[tk] = round(alloc_sm_all.get(tk, 0.0) + w * sl_w, 4)

        sm_ohlc = sm_res.get("ohlc_snapshot", {})
        stockml_v3_web = {k: v for k, v in sm_res.items() if k not in ("extra_prices_usd", "jp_prices_jpy", "ohlc_snapshot")}
    except Exception as e:
        print(f"[WARN] StockML V3.4-Hybrid skipped: {e}")

    # ★ 余剰の攻めサテライト比較枠 (100万〜: LADDER_10M 1.6xラチェット & TAX_OPT 分離課税のみ)
    #   ※ 本丸(V3.4-Hybrid)と少額本番(Boost V1)は完全凍結維持
    alloc_sat_ladder = {}
    alloc_sat_taxopt = {}
    try:
        from engine.high_octane_satellite import get_high_octane_v3_targets
        from engine.jp_short_and_tdnet import JP_NAMES
        lad_eq, lad_pk = 1_000_000.0, 1_000_000.0
        tax_eq, tax_pk = 1_500_000.0, 1_500_000.0
        pp_path = os.path.join(ROOT_DIR, "data", "paper_portfolio.json")
        if os.path.exists(pp_path):
            try:
                _pp = json.loads(open(pp_path, "r", encoding="utf-8").read()).get("accounts", {})
                if "sat_v31_ladder" in _pp:
                    lad_eq = float(_pp["sat_v31_ladder"].get("cash_jpy", 1_000_000.0)) + sum(
                        float(p.get("qty", 0.0)) * float(prices.get(a, {}).get("jpy_unit", 0.0))
                        for a, p in _pp["sat_v31_ladder"].get("positions", {}).items()
                    )
                    lad_pk = max(lad_eq, float(_pp["sat_v31_ladder"].get("peak_equity_jpy", lad_eq)))
                if "sat_v31_taxopt" in _pp:
                    tax_eq = float(_pp["sat_v31_taxopt"].get("cash_jpy", 1_500_000.0)) + sum(
                        float(p.get("qty", 0.0)) * float(prices.get(a, {}).get("jpy_unit", 0.0))
                        for a, p in _pp["sat_v31_taxopt"].get("positions", {}).items()
                    )
                    tax_pk = max(tax_eq, float(_pp["sat_v31_taxopt"].get("peak_equity_jpy", tax_eq)))
            except Exception:
                pass

        lad_res = get_high_octane_v3_targets(current_equity_jpy=lad_eq, peak_equity_jpy=lad_pk, mode="LADDER_10M", enable_ratchet=True, save_files=False)
        tax_res = get_high_octane_v3_targets(current_equity_jpy=tax_eq, peak_equity_jpy=tax_pk, mode="TAX_OPT", enable_ratchet=False, save_files=False)
        for s_res in (lad_res, tax_res):
            for tk, p_usd in (s_res.get("extra_prices_usd") or {}).items():
                if tk not in prices:
                    prices[tk] = {"usd": round(float(p_usd), 2), "jpy_unit": round(float(p_usd) * usdjpy, 1), "unit": "株"}
            for tk, p_jpy in (s_res.get("jp_prices_jpy") or {}).items():
                if tk not in prices:
                    prices[tk] = {"usd": round(float(p_jpy), 1), "jpy_unit": round(float(p_jpy), 1), "unit": "株", "currency": "JPY", "name": JP_NAMES.get(tk, tk)}

        # LADDER_10M: 300万/600万到達時は move_to_core_v34_ratio 分を本丸 V3.4-Hybrid E3 へ自動ブレンド
        core_r = float((lad_res.get("ladder_status") or {}).get("move_to_core_v34_ratio", 0.0))
        sat_w = lad_res.get("sat_alloc_weights") or {}
        for tk, w in sat_w.items():
            if tk in prices:
                alloc_sat_ladder[tk] = round(alloc_sat_ladder.get(tk, 0.0) + float(w) * (1.0 - core_r), 4)
        if core_r > 0.0 and alloc_sm_all:
            for tk, w in alloc_sm_all.items():
                if tk != "JPY_CASH" and tk in prices:
                    alloc_sat_ladder[tk] = round(alloc_sat_ladder.get(tk, 0.0) + float(w) * core_r, 4)

        alloc_sat_taxopt = {tk: round(float(w), 4) for tk, w in (tax_res.get("sat_alloc_weights") or {}).items() if tk in prices}
    except Exception as e:
        print(f"[WARN] Satellite V3.3 bots skipped: {e}")

    # ★ 新FX Crossandra V3.5-A (21特徴 + Flight-to-Fundamentals + Q10ブレーキ / 旧v3_fx_fullは凍結維持)
    alloc_fx_v35a = {}
    fx_v35a_web = {}
    try:
        from engine.crossandra_v3 import run_crossandra_v3_signal
        fx35_res = run_crossandra_v3_signal(capital_jpy=3_000_000.0, mode="V3_FULL", save_log=False)
        pos_35 = round(float(fx35_res.get("usdjpy_net_pos", 0.0)), 4)
        if abs(pos_35) > 1e-4:
            alloc_fx_v35a["USD/JPY"] = pos_35
        fx_v35a_web = fx35_res
    except Exception as e:
        print(f"[WARN] Crossandra V3.5-A FX bot skipped: {e}")

    payload = {
        "generated_at_jst": now_jst.strftime("%Y-%m-%d %H:%M JST"),
        "market_date": str(df_live.index[-1].date()),
        "model_saved_at": bundle["saved_at"],
        "model_meta": {
            "saved_at": bundle["saved_at"],
            "train_start": jpy_meta["train_start"],
            "train_end": jpy_meta["train_end"],
            "age_days": model_age_days,
            "retrain_recommended": model_age_days >= 180,
            "crypto_source": src_c,
            "policy_rate_source": policy_rate_src,
            "jp_policy_rate": jp_rate_now,
            "eu_policy_rate": eu_rate_now,
            "engine_version": "Crossandra V3.0 (17-Feat Credit + 4-Axis Physics Armor + 14-HRP + MOT)",
        },
        "risk_state": risk_state,
        "macro": {
            "usdjpy": round(usdjpy, 2), "eurusd": round(eurusd, 4),
            "tnx": round(tnx_now, 2), "irx": round(irx_now, 2),
            "yield_curve": round(tnx_now - irx_now, 2), "vix": round(vix_now, 1),
            "jpy_vol_ratio": round(jpy_vr, 2), "jpy_z": round(jpy_z, 2),
            "jpy_p_mh": round(float(jpy_hrp["p_mh"].iloc[-1]) * 100.0, 1),
            "jpy_tail_brake": round(jpy_tb, 2), "jpy_mult": round(float(jpy_hrp["mult"].iloc[-1]), 2),
            "qqq_price": round(qqq_now, 2), "qqq_ma200": round(ma200_now, 2),
            "qqq_dist_pct": round((qqq_now / ma200_now - 1.0) * 100.0, 2),
            "us3x_on": us3x_on,
        },
        "last_dates": last_dates,
        "prices": prices,
        "strategies": {
            "stockml_v3_all":        {"name": "✨[新V3.4] E3ハイブリッド統合マスター (US R04×CTA 35%+JP5 30%+HRP13 20%+COMMOD6 15%)", "alloc": alloc_sm_all, "mode": "V3_NEW", "generation": "NEW"},
            "stockml_v3_us_r04_cta": {"name": "✨[新V3.4] 米国株 R-04×CTA自動循環 (Stage1勝者)", "alloc": alloc_sm_us_r04_cta, "mode": "V3_NEW", "generation": "NEW"},
            "stockml_v3_commod6":    {"name": "✨[新V3.4] COMMOD6実物資産 (HRP50%+SE11 50%)", "alloc": alloc_sm_commod6, "mode": "V3_NEW", "generation": "NEW"},
            "stockml_v3_us_r04":     {"name": "✨[新V3.4] 米国株 R-04(L=3) 現金退避基準", "alloc": alloc_sm_us_r04, "mode": "V3_NEW", "generation": "NEW"},
            "stockml_v3_jp5":        {"name": "✨[新V3.4] 日本株5本柱 (+SE11/MF8/権利落ち除外)", "alloc": alloc_sm_jp5, "mode": "JP_SHORT", "generation": "NEW"},
            "stockml_v3_cta":        {"name": "✨[新V3.4] CTA_NE6_VT12", "alloc": alloc_sm_cta, "mode": "V3_NEW", "generation": "NEW"},
            "stockml_v3_hrp14":      {"name": "✨[新V3.4] 13本因果HRP (全体VT10%・無ヘッジ統一)", "alloc": alloc_sm_hrp14, "mode": "V3_NEW", "generation": "NEW"},
            "sat_v31_ladder":        {"name": "🚀[サテライトV3.3] LADDER_10M (1.6xラチェット・Hawkes+M10)", "alloc": alloc_sat_ladder, "mode": "V3_NEW", "generation": "NEW"},
            "sat_v31_taxopt":        {"name": "🚀[サテライトV3.3] TAX_OPT (分離課税20.315%のみ・1.3x)", "alloc": alloc_sat_taxopt, "mode": "V3_NEW", "generation": "NEW"},
            "fx_v35a_full":          {"name": "✨[新FX V3.5-A] Crossandra V3.5-A (21特徴+Q10+Carry+月末+COT)", "alloc": alloc_fx_v35a, "mode": "V3_NEW", "generation": "NEW"},
            "v3_grand_master": {"name": "📦[旧] Crossandra V3.0 グランドマスター (4軸装甲+MOT)", "alloc": alloc_v3_gm, "mode": "V3", "generation": "LEGACY"},
            "v3_hrp14_small":  {"name": "★V3.0 第3エンジン: 厳選14本因果HRP (ETF合算)", "alloc": alloc_v3_hrp14, "mode": "V3"},
            "jp_short_term":   {"name": "★日本株 短期スイング×6大テーマ (翌朝09:00発注票)", "alloc": alloc_jp_short, "mode": "JP_SHORT"},
            "jp_short_meta":   {"name": "🧪[シャドウ] 日本株短期×メタラベリングAI", "alloc": alloc_jp_meta, "mode": "JP_SHORT"},
            "v3_fx_full":      {"name": "★Crossandra V3.0 FXフル (17特徴+Carry+月末+COT)", "alloc": alloc_v3_fx, "mode": "V3"},
            "v3_fx_meta":      {"name": "🧪[シャドウ] FX V3.0×メタラベリングAI", "alloc": alloc_fx_meta, "mode": "V3"},
            "v2_hrp":        {"name": "Crossandra V2 (HRP 守備)",    "alloc": alloc_v2_hrp,    "alloc_prev": prev_v2_hrp,    "risk_weights": w_hrp_map,    "port_lev": lev_v2_hrp,    "mode": "V2"},
            "v2_hrp_3a":     {"name": "Crossandra V2 (3資産 BTC無)", "alloc": alloc_v2_hrp_3a, "alloc_prev": prev_v2_hrp_3a, "risk_weights": w_hrp_3a_map, "port_lev": lev_v2_hrp_3a, "mode": "V2"},
            "v2_simple":     {"name": "Crossandra V2 (SIMPLE 攻め)", "alloc": alloc_v2_sim,    "alloc_prev": prev_v2_sim,    "risk_weights": w_sim_map,    "port_lev": lev_v2_sim,    "mode": "V2"},
            "boost_blend":   {"name": "Boost V1 (米国3x50+暗号50)",  "alloc": build_boost_alloc("BLEND_50_50"), "mode": "BOOST"},
            "boost_us3x":    {"name": "Boost V1 (米国3倍MA200のみ)", "alloc": build_boost_alloc("US3X_ONLY"),   "mode": "BOOST"},
            "boost_crypto":  {"name": "Boost V1 (暗号3強4Hのみ)",    "alloc": build_boost_alloc("CRYPTO_ONLY"), "mode": "BOOST"},
        },
        "v3": {
            "armors": arm,
            "cta_vt12": cta_vt12,
            "hrp14": hrp14,
            "fx_v3_rules": fx_r3,
            "fx_v3_positions": {
                "v21_jpy": round(v21_jpy_pos, 3),
                "v3_simple_jpy": round(v3_fx_simple_jpy, 3),
                "v3_full_jpy": round(v3_fx_full_jpy, 3),
                "v21_eur": round(v21_eur_pos, 3),
            },
            "fx_v35a": fx_v35a_web,
            "governance": {
                "freeze_start": "2026-12-06",
                "freeze_end": "2027-06-06",
                "dd_warn_pct": -25.0,
                "dd_stop_pct": -38.0,
                "conservative_cagr": "13%〜18%",
                "conservative_sharpe": "0.75〜1.10",
                "conservative_dd": "-35%〜-46%",
            },
        },
        "stockml_v3": stockml_v3_web,
        "jp_short": jp_short_web,
        "meta_labeling": meta_web_summary,
        "tdnet": tdnet_res,
        "triggers": {
            "GLD": {"ma50": round(gld_sl["ma50"], 2), "ma150": round(gld_sl["ma150"], 2), "dist_ma50": gld_sl["dist_ma50_pct"], "dist_ma150": gld_sl["dist_ma150_pct"]},
            "SPY": {"ma50": round(spy_sl["ma50"], 2), "ma150": round(spy_sl["ma150"], 2), "dist_ma50": spy_sl["dist_ma50_pct"], "dist_ma150": spy_sl["dist_ma150_pct"]},
            "QQQ": {"ma200": round(ma200_now, 2), "dist_ma200": round((ma200_now / qqq_now - 1.0) * 100.0, 2), "risk_on": us3x_on},
            "BTC": {"bar_jst": btc_4h["last_bar_jst"], "don": btc_4h["don_state"], "ema_pct": btc_4h["ema_pct"], "sig_pct": round(btc_4h["raw_sig_now"] * 100), "buy_7d": round(btc_4h["buy_7d"], 0), "stop_3_5d": round(btc_4h["stop_3_5d"], 0), "dist_buy": btc_4h["dist_buy_pct"], "dist_stop": btc_4h["dist_stop_pct"]},
            "ETH": {"bar_jst": eth_4h["last_bar_jst"], "don": eth_4h["don_state"], "ema_pct": eth_4h["ema_pct"], "sig_pct": round(eth_4h["raw_sig_now"] * 100), "buy_7d": round(eth_4h["buy_7d"], 1), "stop_3_5d": round(eth_4h["stop_3_5d"], 1), "dist_buy": eth_4h["dist_buy_pct"], "dist_stop": eth_4h["dist_stop_pct"]},
            "SOL": {"bar_jst": sol_4h["last_bar_jst"], "don": sol_4h["don_state"], "ema_pct": sol_4h["ema_pct"], "sig_pct": round(sol_4h["raw_sig_now"] * 100), "buy_7d": round(sol_4h["buy_7d"], 2), "stop_3_5d": round(sol_4h["stop_3_5d"], 2), "dist_buy": sol_4h["dist_buy_pct"], "dist_stop": sol_4h["dist_stop_pct"]},
        },
        "shap": {
            "USD/JPY": jpy_hrp["shap"],
            "EUR/USD": eur_hrp["shap"],
        },
        "fx_details": {
            "USD/JPY": jpy_hrp["detail"],
            "EUR/USD": eur_hrp["detail"],
        },
        "fx_recent_5d": fx_recent_5d,
        "cov_252d": {
            "assets": cov_assets,
            "matrix": cov_mat,
        },
        "analytics": {
            "asset_performance": asset_performance,
            "strategy_perf_1y": strategy_perf_1y,
            "fx_features_snapshot": fx_features_snapshot,
        },
        "charts": {
            "fx_dates": [str(d.date()) for d in tail90_fx.index],
            "usdjpy_close": [round(float(v), 2) for v in jpy90.values],
            "usdjpy_pos": [round(float(v), 3) for v in tail90_fx.values],
            "btc_dates": [str(d.date()) for d in btc90_c.index],
            "btc_close": [round(float(v), 1) for v in btc90_c.values],
            "btc_hh42": [round(float(v), 1) for v in btc90_hh.values],
            "btc_ll21": [round(float(v), 1) for v in btc90_ll.values],
            "qqq_dates": [str(d.date()) for d in qqq120.index],
            "qqq_close": [round(float(v), 2) for v in qqq120.values],
            "qqq_ma200": [round(float(v), 2) for v in ma120.values],
        },
        "history_tail": hist_df.tail(20).to_dict(orient="records"),
        "default_user_config": cfg,
    }

    # ★ 自動ペーパートレード（モデル別8体仮想自動売買ボット）を実行＆ペイロードへ格納
    try:
        from engine.paper_trader import run_paper_trading_step
        payload["paper_bots"] = run_paper_trading_step(payload)
    except Exception as e:
        print(f"[WARN] Paper trader skipped: {e}")
        payload["paper_bots"] = {}

    # ★ ライブ研究・統計監査エンジン（DSR/ショートフォール/RankIC/装甲純寄与/モデル相関/ドリフト警報/週次MDレポート）
    try:
        from engine.research_audit import run_research_audit
        payload["research_audit"] = run_research_audit(payload, bundle)
    except Exception as e:
        print(f"[WARN] Research audit skipped: {e}")
        payload["research_audit"] = {}

    # ★ 新V3.0 執行ラボ（6執行方式 A/B同時検証: 終値 / 翌朝Open / ATR押し目指値 / GP最適速度 / イベント回避 / 税金最適化 + 安全レイヤー）
    try:
        from engine.execution_lab import run_execution_lab_step
        payload["execution_lab"] = run_execution_lab_step(payload, sm_ohlc)
    except Exception as e:
        print(f"[WARN] Execution lab skipped: {e}")
        payload["execution_lab"] = {}

    def _sanitize_json(obj):
        if isinstance(obj, dict):
            return {k: _sanitize_json(v) for k, v in obj.items()}
        if isinstance(obj, list):
            return [_sanitize_json(v) for v in obj]
        if isinstance(obj, tuple):
            return [_sanitize_json(v) for v in obj]
        if isinstance(obj, (float, np.floating)):
            fv = float(obj)
            return None if (math.isnan(fv) or math.isinf(fv)) else fv
        if isinstance(obj, np.integer):
            return int(obj)
        if isinstance(obj, np.bool_):
            return bool(obj)
        return obj

    payload = _sanitize_json(payload)
    with open(WEB_DATA_PATH, "w", encoding="utf-8") as f:
        json.dump(payload, f, ensure_ascii=False, indent=2, allow_nan=False)
    print(f"[Web Data Updated] {WEB_DATA_PATH}")
    return payload, cfg
