# ==============================================================================
# Crossandra メタラベリング 2次AIエンジン (Zero-Leak Meta-Labeling Overlay V1.0)
#   ※ 既存8モデルの仕組み・シグナル・配分は一切変更しない（完全凍結を維持）
#   - 1次モデル（既存）が出したトレード候補に対し、2次AIが
#     「コスト控除後に勝てる確率 p_meta」だけを予測してサイズ制御（0%〜125%）を行う
#   - 対象シャドウ枠 (既存モデルとの純粋A/Bライブ比較用):
#       1) jp_short_meta : 日本株短期6エンジン × メタラベリングAI (300万円シャドウ)
#       2) v3_fx_meta    : FX V3.0 フル単体 × メタラベリングAI (100万円シャドウ)
#   - 過学習防止:
#       * 浅い正則化 LightGBM (depth=3, leaves=7) + L2 LogisticRegression の 50/50 アンサンブル
#       * Purged Walk-Forward 3-Fold (JP: 10日エンバーゴ / FX: 15日エンバーゴ)
#       * 往復コスト控除後リターンでラベル生成 (JP: +20bps / FX: +5bps)
# ==============================================================================

from __future__ import annotations

import warnings
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Dict, List, Tuple

import joblib
import lightgbm as lgb
import numpy as np
import pandas as pd
import yfinance as yf
from sklearn.linear_model import LogisticRegression
from sklearn.metrics import roc_auc_score
from sklearn.preprocessing import StandardScaler

warnings.filterwarnings("ignore")

ROOT_DIR = Path(__file__).resolve().parent.parent
MODELS_DIR = ROOT_DIR / "models"
MODELS_DIR.mkdir(parents=True, exist_ok=True)
META_BUNDLE_PATH = MODELS_DIR / "meta_labeler_bundle.pkl"

JST = timezone(timedelta(hours=9))

JP_META_FEATURES = [
    "primary_w", "n_engines", "ibs", "stoch5",
    "ret1", "ret5", "ret20", "vol20", "vol_rat", "dist_ma100",
    "nk_ret5", "nk_vol20", "nk_above_ma100",
]

FX_META_FEATURES = [
    "abs_pos", "pos_sign", "z_mh", "tail_brake",
    "vix", "vol_ratio", "credit_z", "yield_curve", "dxy_ret20",
]


def _fit_ensemble(X_tr: np.ndarray, y_tr: np.ndarray):
    """過学習を抑えた浅い LightGBM + L2 ロジスティック回帰 の 50/50 アンサンブル"""
    scaler = StandardScaler()
    Xs = scaler.fit_transform(X_tr)

    lr = LogisticRegression(C=0.25, max_iter=400, class_weight="balanced", random_state=42)
    lr.fit(Xs, y_tr)

    gbm = lgb.LGBMClassifier(
        n_estimators=80,
        learning_rate=0.04,
        max_depth=3,
        num_leaves=7,
        min_child_samples=max(25, min(60, len(y_tr) // 25)),
        subsample=0.8,
        colsample_bytree=0.8,
        reg_alpha=1.0,
        reg_lambda=5.0,
        class_weight="balanced",
        random_state=42,
        verbose=-1,
    )
    gbm.fit(X_tr, y_tr)
    return {"scaler": scaler, "lr": lr, "gbm": gbm}


def _predict_ensemble(model_dict: Dict, X: np.ndarray) -> np.ndarray:
    Xs = model_dict["scaler"].transform(X)
    p_lr = model_dict["lr"].predict_proba(Xs)[:, 1]
    p_gbm = model_dict["gbm"].predict_proba(X)[:, 1]
    return np.clip(0.5 * p_lr + 0.5 * p_gbm, 0.01, 0.99)


def _purged_walk_forward_eval(
    df_ev: pd.DataFrame,
    feat_cols: List[str],
    date_col: str,
    y_col: str,
    ret_col: str,
    embargo_days: int,
    p_thresh: float = 0.48,
    n_splits: int = 3,
) -> Dict:
    """Purged Walk-Forward OOS 検証 (時間順分割 + エンバーゴ厳守)"""
    dates = sorted(df_ev[date_col].unique())
    if len(dates) < 80 or len(df_ev) < 120:
        return {
            "oos_n_events": 0, "oos_auc": 0.5,
            "base_win_rate": 50.0, "meta_win_rate": 50.0, "win_rate_lift": 0.0,
            "pass_rate_pct": 100.0, "oos_sharpe_base": 0.0, "oos_sharpe_meta": 0.0,
            "status": "INSUFFICIENT_DATA",
        }

    # 最初の45%を初期学習枠、残り55%を n_splits 個の OOS テスト窓に分割
    split_start = int(len(dates) * 0.45)
    oos_dates_all = dates[split_start:]
    chunk = max(1, len(oos_dates_all) // n_splits)

    oos_y, oos_p, oos_ret, oos_dt = [], [], [], []
    for k in range(n_splits):
        test_dates = oos_dates_all[k * chunk : (k + 1) * chunk if k < n_splits - 1 else len(oos_dates_all)]
        if not test_dates:
            continue
        t_start = test_dates[0]
        # テスト開始日の embargo_days 営業日前までのデータのみ学習に使用 (完全パージ)
        t_idx = dates.index(t_start)
        tr_end_idx = t_idx - embargo_days
        if tr_end_idx < 30:
            continue
        tr_cut = dates[tr_end_idx]

        tr_df = df_ev[df_ev[date_col] <= tr_cut]
        te_df = df_ev[df_ev[date_col].isin(test_dates)]
        if len(tr_df) < 80 or tr_df[y_col].nunique() < 2 or len(te_df) < 10:
            continue

        mdl = _fit_ensemble(tr_df[feat_cols].values.astype(float), tr_df[y_col].values.astype(int))
        preds = _predict_ensemble(mdl, te_df[feat_cols].values.astype(float))
        oos_y.extend(te_df[y_col].values.tolist())
        oos_p.extend(preds.tolist())
        oos_ret.extend(te_df[ret_col].values.tolist())
        oos_dt.extend(te_df[date_col].values.tolist())

    if len(oos_y) < 20 or len(set(oos_y)) < 2:
        return {
            "oos_n_events": len(oos_y), "oos_auc": 0.5,
            "base_win_rate": 50.0, "meta_win_rate": 50.0, "win_rate_lift": 0.0,
            "pass_rate_pct": 100.0, "oos_sharpe_base": 0.0, "oos_sharpe_meta": 0.0,
            "status": "INSUFFICIENT_DATA",
        }

    y_arr = np.array(oos_y, dtype=int)
    p_arr = np.array(oos_p, dtype=float)
    r_arr = np.array(oos_ret, dtype=float)

    auc = float(roc_auc_score(y_arr, p_arr))
    base_wr = float(y_arr.mean() * 100.0)
    passed = p_arr >= p_thresh
    pass_rate = float(passed.mean() * 100.0)
    meta_wr = float(y_arr[passed].mean() * 100.0) if passed.sum() >= 5 else base_wr

    # 日次集計ベースの簡易 OOS Sharpe 比較 (1次モデル vs メタフィルター後)
    ev_oos = pd.DataFrame({"dt": oos_dt, "r": r_arr, "p": p_arr})
    ev_oos["scale"] = np.where(ev_oos["p"] >= p_thresh, np.clip((ev_oos["p"] - 0.45) / 0.20, 0.25, 1.25), 0.0)
    ev_oos["r_meta"] = ev_oos["r"] * ev_oos["scale"]
    d_base = ev_oos.groupby("dt")["r"].mean()
    d_meta = ev_oos.groupby("dt")["r_meta"].mean()
    # 5日保有リターンを年率換算する近似スケール sqrt(252/5)
    ann_f = np.sqrt(252.0 / 5.0)
    sr_base = float(d_base.mean() / max(float(d_base.std(ddof=1)), 1e-6) * ann_f) if len(d_base) > 5 else 0.0
    sr_meta = float(d_meta.mean() / max(float(d_meta.std(ddof=1)), 1e-6) * ann_f) if len(d_meta) > 5 else 0.0

    status = "VALIDATED_EDGE" if (auc >= 0.52 and meta_wr >= base_wr) else ("WEAK_EDGE" if auc >= 0.505 else "LOW_EDGE_WARN")
    return {
        "oos_n_events": int(len(y_arr)),
        "oos_auc": round(auc, 3),
        "base_win_rate": round(base_wr, 1),
        "meta_win_rate": round(meta_wr, 1),
        "win_rate_lift": round(meta_wr - base_wr, 1),
        "pass_rate_pct": round(pass_rate, 1),
        "oos_sharpe_base": round(sr_base, 2),
        "oos_sharpe_meta": round(sr_meta, 2),
        "status": status,
    }


def _train_jp_meta_model(train_years: int = 4) -> Dict:
    """日本株50銘柄 既存6エンジンの過去シグナルを再現し、コスト控除後5日勝率メタラベラーを学習"""
    from engine.jp_short_and_tdnet import ENGINE_WEIGHTS, JP30, THEMES

    all_tks = sorted(set(JP30) | {t for lst in THEMES.values() for t in lst} | {"^N225"})
    start_dt = (datetime.now() - timedelta(days=365 * train_years + 160)).strftime("%Y-%m-%d")
    raw = yf.download(all_tks, start=start_dt, auto_adjust=True, progress=False, threads=False)
    H = raw["High"].ffill()
    L = raw["Low"].ffill()
    C = raw["Close"].ffill()
    V = raw["Volume"].fillna(0.0)
    if getattr(C.index, "tz", None) is not None:
        for df_ in (H, L, C, V):
            df_.index = df_.index.tz_localize(None)

    valid_jp30 = [t for t in JP30 if t in C.columns and not C[t].dropna().empty]
    th_tks = sorted({t for lst in THEMES.values() for t in lst if t in C.columns})
    R = C.pct_change().replace([np.inf, -np.inf], 0.0).fillna(0.0)
    v20 = (R.rolling(20, min_periods=10).std() * np.sqrt(252.0)).clip(lower=0.10)
    ma100 = C.rolling(100, min_periods=50).mean()
    ibs = ((C - L) / (H - L).clip(lower=1e-6)).clip(0.0, 1.0)
    h5 = H.rolling(5, min_periods=5).max()
    l5 = L.rolling(5, min_periods=5).min()
    stoch5 = ((C - l5) / (h5 - l5).clip(lower=1e-6)).clip(0.0, 1.0)
    ret5 = C.pct_change(5)
    ret20 = C.pct_change(20)
    vol_rat = V / V.rolling(20, min_periods=10).mean().clip(lower=1.0)
    dist_ma100 = (C / ma100.clip(lower=1e-6)) - 1.0

    # 既存6エンジンの1次シグナルを一切変更せずそのまま再現
    c25 = (C[valid_jp30] > ma100[valid_jp30]) & (ibs[valid_jp30] < 0.20)
    rk25 = ibs[valid_jp30].where(c25).rank(axis=1, ascending=True)
    raw25 = (1.0 / v20[valid_jp30]).where(rk25 <= 5, 0.0)
    w25 = sum(raw25.div(raw25.sum(axis=1).clip(lower=1.0), axis=0).shift(k).fillna(0.0) for k in range(5)) / 5.0

    c12 = (ibs[valid_jp30] < 0.20) & (vol_rat[valid_jp30] > 1.3)
    raw12 = (1.0 / v20[valid_jp30]).where(c12, 0.0)
    w12 = sum(raw12.div(raw12.sum(axis=1).clip(lower=1.0), axis=0).shift(k).fillna(0.0) for k in range(3)) / 3.0

    c30 = (C[valid_jp30] > ma100[valid_jp30]) & (stoch5[valid_jp30] < 0.15)
    rk30 = stoch5[valid_jp30].where(c30).rank(axis=1, ascending=True)
    raw30 = (1.0 / v20[valid_jp30]).where(rk30 <= 5, 0.0)
    w30 = sum(raw30.div(raw30.sum(axis=1).clip(lower=1.0), axis=0).shift(k).fillna(0.0) for k in range(5)) / 5.0

    c34 = (C[valid_jp30] > ma100[valid_jp30]) & (ret20[valid_jp30] > 0.03)
    rk34 = ret20[valid_jp30].where(c34).rank(axis=1, ascending=False)
    raw34 = (1.0 / v20[valid_jp30]).where(rk34 <= 5, 0.0)
    w34 = sum(raw34.div(raw34.sum(axis=1).clip(lower=1.0), axis=0).shift(k).fillna(0.0) for k in range(5)) / 5.0

    w_th6_1d = pd.DataFrame(0.0, index=C.index, columns=th_tks)
    theme_rel5_df = pd.DataFrame(index=C.index)
    for th, tks in THEMES.items():
        valid = [t for t in tks if t in C.columns and not C[t].dropna().empty]
        if not valid:
            continue
        burst = ((R[valid] > 0.01) & (vol_rat[valid] > 1.3)).mean(axis=1)
        theme_rel5_df[th] = C[valid].pct_change(5).mean(axis=1) - C["^N225"].pct_change(5)
        rk_in = R[valid].rank(axis=1, ascending=True)
        for tk in valid:
            w_th6_1d[tk] += np.where((burst >= 0.40) & (rk_in[tk] <= 2), 0.5, 0.0)
    w_th6 = sum(w_th6_1d.div(w_th6_1d.sum(axis=1).clip(lower=1.0), axis=0).shift(k).fillna(0.0) for k in range(5)) / 5.0

    rk_rel = theme_rel5_df.rank(axis=1, ascending=False)
    sig_th5 = ((rk_rel <= 2) & (theme_rel5_df > 0.01)).astype(float)
    sig_th5 = sig_th5.div(sig_th5.sum(axis=1).clip(lower=1.0), axis=0)
    w_th5_theme = sum(sig_th5.shift(k).fillna(0.0) for k in range(20)) / 20.0
    w_th5 = pd.DataFrame(0.0, index=C.index, columns=th_tks)
    for th, tks in THEMES.items():
        valid = [t for t in tks if t in C.columns and th in w_th5_theme.columns]
        for tk in valid:
            w_th5[tk] += w_th5_theme[th] / len(valid)

    eng_mats = {
        "ST25_IBS5d": w25, "ST12_VolClm3d": w12, "ST30_Stoch5_5d": w30,
        "ST34_Mom20d_5d": w34, "TH6_ThemeLag5d": w_th6, "TH5_Top2Theme20": w_th5,
    }
    stock_cols = sorted(set(valid_jp30) | set(th_tks))
    primary_w = pd.DataFrame(0.0, index=C.index, columns=stock_cols)
    n_eng = pd.DataFrame(0.0, index=C.index, columns=stock_cols)
    for ename, emat in eng_mats.items():
        al = emat.reindex(columns=stock_cols).fillna(0.0)
        primary_w = primary_w + ENGINE_WEIGHTS[ename] * al
        n_eng = n_eng + (al > 1e-4).astype(float)

    # 翌営業日終値→5営業日後終値リターン (厳密に未来リークなし・直近10営業日は学習除外)
    fwd5_net = (C[stock_cols].shift(-6) / C[stock_cols].shift(-1) - 1.0) - 0.0020  # 往復20bpsコスト控除
    nk_ret5 = C["^N225"].pct_change(5)
    nk_vol20 = R["^N225"].rolling(20, min_periods=10).std() * np.sqrt(252.0)
    nk_above = (C["^N225"] > C["^N225"].rolling(100, min_periods=50).mean()).astype(float)

    valid_idx = C.index[105:-10]  # MA100安定後〜直近10日パージ
    rows = []
    for dt in valid_idx:
        pw_row = primary_w.loc[dt]
        active_tks = pw_row[pw_row >= 0.008].index
        if len(active_tks) == 0:
            continue
        nkr5 = float(nk_ret5.loc[dt]) if np.isfinite(nk_ret5.loc[dt]) else 0.0
        nkv20 = float(nk_vol20.loc[dt]) if np.isfinite(nk_vol20.loc[dt]) else 0.20
        nkab = float(nk_above.loc[dt]) if np.isfinite(nk_above.loc[dt]) else 1.0
        for tk in active_tks:
            fr = float(fwd5_net.at[dt, tk])
            if not np.isfinite(fr):
                continue
            vals = [
                float(pw_row[tk]),
                float(n_eng.at[dt, tk]),
                float(ibs.at[dt, tk]),
                float(stoch5.at[dt, tk]),
                float(R.at[dt, tk]),
                float(ret5.at[dt, tk]),
                float(ret20.at[dt, tk]),
                float(v20.at[dt, tk]),
                float(vol_rat.at[dt, tk]),
                float(dist_ma100.at[dt, tk]),
                nkr5, nkv20, nkab,
            ]
            if not all(np.isfinite(x) for x in vals):
                continue
            rows.append([str(dt.date()), int(fr > 0.0), fr] + vals)

    df_ev = pd.DataFrame(rows, columns=["date", "y", "net_ret5"] + JP_META_FEATURES)
    oos = _purged_walk_forward_eval(df_ev, JP_META_FEATURES, "date", "y", "net_ret5", embargo_days=10, p_thresh=0.48)

    model = None
    if len(df_ev) >= 100 and df_ev["y"].nunique() >= 2:
        model = _fit_ensemble(df_ev[JP_META_FEATURES].values.astype(float), df_ev["y"].values.astype(int))

    return {
        "model": model,
        "feature_names": JP_META_FEATURES,
        "train_events": int(len(df_ev)),
        "oos_audit": oos,
        "p_thresh": 0.48,
    }


def _train_fx_meta_model(fx_bundle: Dict, df_live: pd.DataFrame, jpy_data: Dict, jpy_hrp: Dict) -> Dict:
    """既存 FX V3.0 USD/JPY 1次シグナルのコスト控除後5日勝率を予測するメタラベラー"""
    feat = jpy_data["feat_df"].copy()
    pos = jpy_hrp["pos"].reindex(feat.index).fillna(0.0)
    z_mh = jpy_hrp["z_mh"].reindex(feat.index).fillna(0.0)
    tb = jpy_hrp["tail_brake"].reindex(feat.index).fillna(1.0)
    px = df_live["JPY=X"].reindex(feat.index).ffill()

    # 翌日終値→5営業日後終値リターン (往復5bps控除)
    fwd5 = (px.shift(-6) / px.shift(-1) - 1.0)
    dir_ret5 = np.sign(pos) * fwd5 - 0.0005

    rows = []
    valid_idx = feat.index[60:-15]  # 直近15営業日を厳密パージ
    for dt in valid_idx:
        p_val = float(pos.loc[dt])
        if abs(p_val) < 0.05:
            continue
        dr = float(dir_ret5.loc[dt])
        if not np.isfinite(dr):
            continue
        vals = [
            abs(p_val),
            1.0 if p_val >= 0 else -1.0,
            float(z_mh.loc[dt]),
            float(tb.loc[dt]),
            float(feat.at[dt, "VIX_Level"]) if "VIX_Level" in feat.columns else 18.0,
            float(feat.at[dt, "Vol_Ratio_20_60"]) if "Vol_Ratio_20_60" in feat.columns else 1.0,
            float(feat.at[dt, "Credit_Z"]) if "Credit_Z" in feat.columns else 0.0,
            float(feat.at[dt, "Yield_Curve"]) if "Yield_Curve" in feat.columns else 0.0,
            float(feat.at[dt, "DXY_Ret20"]) if "DXY_Ret20" in feat.columns else 0.0,
        ]
        if not all(np.isfinite(x) for x in vals):
            continue
        rows.append([str(dt.date()), int(dr > 0.0), dr] + vals)

    df_ev = pd.DataFrame(rows, columns=["date", "y", "net_ret5"] + FX_META_FEATURES)
    oos = _purged_walk_forward_eval(df_ev, FX_META_FEATURES, "date", "y", "net_ret5", embargo_days=15, p_thresh=0.48)

    model = None
    if len(df_ev) >= 80 and df_ev["y"].nunique() >= 2:
        model = _fit_ensemble(df_ev[FX_META_FEATURES].values.astype(float), df_ev["y"].values.astype(int))

    return {
        "model": model,
        "feature_names": FX_META_FEATURES,
        "train_events": int(len(df_ev)),
        "oos_audit": oos,
        "p_thresh": 0.48,
    }


def train_and_save_meta_bundle(fx_bundle: Dict = None, df_live: pd.DataFrame = None, jpy_data: Dict = None, jpy_hrp: Dict = None) -> Dict:
    """日本株＆FX メタラベラーを学習・Purged WF OOS監査して models/meta_labeler_bundle.pkl へ保存"""
    print("[Meta-Labeling] Training JP 50-stock & FX V3.0 Zero-Leak Meta-Labelers (Purged WF)...")
    jp_meta = _train_jp_meta_model(train_years=4)

    if fx_bundle is None or df_live is None or jpy_data is None or jpy_hrp is None:
        from engine.crossandra_engine import (
            MODEL_PATH, build_fx_dataset, download_daily_all,
            fetch_bis_policy_rate_schedules, predict_fx_and_shap, train_and_save_fx_bundle,
        )
        fx_bundle = joblib.load(MODEL_PATH) if Path(MODEL_PATH).exists() else train_and_save_fx_bundle(train_years=5)
        start_fetch = (datetime.now() - timedelta(days=365 * 4 + 120)).strftime("%Y-%m-%d")
        df_live, _ = download_daily_all(start_fetch)
        schedules, _ = fetch_bis_policy_rate_schedules(start_date="2010-01-01")
        jpy_data = build_fx_dataset(df_live, "USD/JPY", "JPY=X", "JP", +1, schedules)
        jpy_hrp = predict_fx_and_shap(jpy_data, fx_bundle["fx_bundles"]["USD/JPY"], use_tail_brake=True)

    fx_meta = _train_fx_meta_model(fx_bundle, df_live, jpy_data, jpy_hrp)

    bundle = {
        "saved_at": datetime.now(JST).strftime("%Y-%m-%d %H:%M JST"),
        "version": "MetaLabeling_V1.0_PurgedWF",
        "jp_meta": jp_meta,
        "fx_meta": fx_meta,
    }
    joblib.dump(bundle, META_BUNDLE_PATH)
    print(
        f"[Meta-Labeling Saved] JP OOS AUC={jp_meta['oos_audit']['oos_auc']} (n={jp_meta['oos_audit']['oos_n_events']}) | "
        f"FX OOS AUC={fx_meta['oos_audit']['oos_auc']} (n={fx_meta['oos_audit']['oos_n_events']})"
    )
    return bundle


def run_meta_labeling_overlay(
    jp_short: Dict,
    alloc_jp_short: Dict[str, float],
    alloc_v3_fx: Dict[str, float],
    jpy_data: Dict,
    jpy_hrp: Dict,
    fx_bundle: Dict,
    df_live: pd.DataFrame,
) -> Dict:
    """既存モデルの出力を受け取り、シャドウ枠用のメタラベリング配分と監査サマリーを返す"""
    if not META_BUNDLE_PATH.exists():
        meta_bundle = train_and_save_meta_bundle(fx_bundle, df_live, jpy_data, jpy_hrp)
    else:
        meta_bundle = joblib.load(META_BUNDLE_PATH)

    # 1. 日本株 短期6エンジン × メタラベリングAI
    jp_m = meta_bundle.get("jp_meta", {})
    jp_alloc_meta: Dict[str, float] = {}
    jp_decisions: List[Dict] = []
    p_th_jp = float(jp_m.get("p_thresh", 0.48))

    if jp_short and alloc_jp_short and jp_m.get("model") is not None:
        s_feats = jp_short.get("latest_stock_features", {})
        raw_scaled: Dict[str, float] = {}
        for tk, pw in alloc_jp_short.items():
            f = s_feats.get(tk)
            if not f:
                raw_scaled[tk] = pw
                continue
            x = np.array([[float(f.get(k, 0.0)) for k in JP_META_FEATURES]], dtype=float)
            x = np.nan_to_num(x, nan=0.0, posinf=0.0, neginf=0.0)
            p_win = float(_predict_ensemble(jp_m["model"], x)[0])
            if p_win >= p_th_jp:
                scale = float(np.clip((p_win - 0.45) / 0.20, 0.25, 1.25))
                verdict = "PASS"
            else:
                scale = 0.0
                verdict = "SKIP"
            w_new = pw * scale
            if w_new >= 0.008:
                raw_scaled[tk] = w_new
            jp_decisions.append({
                "ticker": tk, "code": tk[:-2], "name": jp_short.get("jp_names", {}).get(tk, tk),
                "primary_w": round(pw * 100.0, 2),
                "p_meta_pct": round(p_win * 100.0, 1),
                "scale": round(scale, 2),
                "meta_w": round(w_new * 100.0, 2),
                "verdict": verdict,
            })
        tot_w = sum(raw_scaled.values())
        cap_mult = (1.0 / tot_w) if tot_w > 1.0 else 1.0
        jp_alloc_meta = {k: round(v * cap_mult, 4) for k, v in sorted(raw_scaled.items(), key=lambda kv: kv[1], reverse=True)}
        jp_decisions.sort(key=lambda d: d["p_meta_pct"], reverse=True)
    else:
        jp_alloc_meta = dict(alloc_jp_short or {})

    # 2. FX V3.0 フル単体 × メタラベリングAI
    fx_m = meta_bundle.get("fx_meta", {})
    fx_alloc_meta = dict(alloc_v3_fx)
    p_th_fx = float(fx_m.get("p_thresh", 0.48))
    fx_decision = {"p_meta_pct": 50.0, "scale": 1.0, "verdict": "PASS", "primary_jpy": alloc_v3_fx.get("USD/JPY", 0.0), "meta_jpy": alloc_v3_fx.get("USD/JPY", 0.0)}

    if fx_m.get("model") is not None and jpy_data and jpy_hrp:
        last_f = jpy_data["feat_df"].iloc[-1]
        pos_now = float(jpy_hrp["pos"].iloc[-1])
        x_fx = np.array([[
            abs(pos_now),
            1.0 if pos_now >= 0 else -1.0,
            float(jpy_hrp["z_mh"].iloc[-1]),
            float(jpy_hrp["tail_brake"].iloc[-1]),
            float(last_f["VIX_Level"]) if "VIX_Level" in last_f.index else 18.0,
            float(last_f["Vol_Ratio_20_60"]) if "Vol_Ratio_20_60" in last_f.index else 1.0,
            float(last_f["Credit_Z"]) if "Credit_Z" in last_f.index else 0.0,
            float(last_f["Yield_Curve"]) if "Yield_Curve" in last_f.index else 0.0,
            float(last_f["DXY_Ret20"]) if "DXY_Ret20" in last_f.index else 0.0,
        ]], dtype=float)
        x_fx = np.nan_to_num(x_fx, nan=0.0, posinf=0.0, neginf=0.0)
        p_fx = float(_predict_ensemble(fx_m["model"], x_fx)[0])
        if p_fx >= p_th_fx:
            sc_fx = float(np.clip((p_fx - 0.45) / 0.20, 0.30, 1.15))
            v_fx = "PASS"
        else:
            sc_fx = 0.0
            v_fx = "SKIP"
        fx_alloc_meta = {k: round(float(v) * sc_fx, 4) for k, v in alloc_v3_fx.items()}
        fx_decision = {
            "p_meta_pct": round(p_fx * 100.0, 1),
            "scale": round(sc_fx, 2),
            "verdict": v_fx,
            "primary_jpy": round(float(alloc_v3_fx.get("USD/JPY", 0.0)), 3),
            "meta_jpy": round(float(fx_alloc_meta.get("USD/JPY", 0.0)), 3),
        }

    return {
        "saved_at": meta_bundle.get("saved_at", ""),
        "version": meta_bundle.get("version", "MetaLabeling_V1.0"),
        "jp_alloc_meta": jp_alloc_meta,
        "fx_alloc_meta": fx_alloc_meta,
        "jp_oos": jp_m.get("oos_audit", {}),
        "fx_oos": fx_m.get("oos_audit", {}),
        "jp_train_events": jp_m.get("train_events", 0),
        "fx_train_events": fx_m.get("train_events", 0),
        "jp_decisions": jp_decisions,
        "fx_decision": fx_decision,
    }
