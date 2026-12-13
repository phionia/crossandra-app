# ==============================================================================
# StockML V3.4 完成版 自動売買・Mini-Aladdin統合リスクOS (auto_trade_v3_engine.py)
#
# 【V3.3 -> V3.4 最終仕上げ (+ 改善案 #4 決算フィルタ / #6 週次差分分解 / #14 Stooq二重照合)】
#   #4 決算・権利落ちフィルタ : 日本株候補の翌営業日決算・権利落ちをベストエフォート除外しギャップ事故を回避
#   #6 週次ライブvs理論分解   : generate_weekly_attribution_report() でスリッページ・端数・データ異常を週次集計
#   #14 Stooq二重データ照合   : SPY / JPY=X / ^N225 をStooqと突合し >3% 乖離で安全停止 (通信不可時はWARNのみ)
# ==============================================================================
from __future__ import annotations

import argparse
import csv
import hashlib
import json
import math
import urllib.request
import warnings
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

import numpy as np
import pandas as pd
import yfinance as yf
from scipy.cluster.hierarchy import leaves_list, linkage
from scipy.spatial.distance import squareform
from scipy.special import logsumexp

warnings.filterwarnings("ignore", category=FutureWarning)
warnings.filterwarnings("ignore", category=UserWarning, module="yfinance")
JST = timezone(timedelta(hours=9))

# ------------------------------------------------------------------------------
# 0. 保存先ディレクトリ解決 & 安全JSONユーティリティ (#7, #9)
# ------------------------------------------------------------------------------
ROOT_DIR = Path(__file__).resolve().parent.parent


def resolve_live_v3_dir() -> Path:
    colab_drive = Path("/content/drive/MyDrive")
    if colab_drive.exists():
        root = colab_drive / "StockML_Lab" / "live_v3"
    elif (ROOT_DIR / "data").exists():
        root = ROOT_DIR / "data" / "live_v3"
    else:
        root = Path("./StockML_Lab/live_v3")
    root.mkdir(parents=True, exist_ok=True)
    return root


def _sanitize_json(obj: Any) -> Any:
    """NaN/Inf を厳格に None へ変換し、不正JSON出力を構造的に防止する (#7)。"""
    if isinstance(obj, dict):
        return {str(k): _sanitize_json(v) for k, v in obj.items()}
    if isinstance(obj, (list, tuple)):
        return [_sanitize_json(v) for v in obj]
    if isinstance(obj, (np.floating, float)):
        v = float(obj)
        return None if (math.isnan(v) or math.isinf(v)) else v
    if isinstance(obj, (np.integer, int)):
        return int(obj)
    if isinstance(obj, (np.bool_, bool)):
        return bool(obj)
    return obj


def _atomic_write_json(path: Path, payload: Dict[str, Any]) -> None:
    tmp = path.with_suffix(".json.tmp")
    txt = json.dumps(_sanitize_json(payload), ensure_ascii=False, indent=2, allow_nan=False)
    tmp.write_text(txt, encoding="utf-8")
    tmp.replace(path)


def _append_csv_row(path: Path, row: Dict[str, Any]) -> None:
    """追記専用(Append-Only) CSV ライター (#9)。バージョン更新で列が増えた場合のみ安全にスキーマ自動拡張する。"""
    clean = _sanitize_json(row)
    new_cols = list(clean.keys())
    if path.exists() and path.stat().st_size > 0:
        with path.open("r", encoding="utf-8-sig", newline="") as f:
            existing_cols = next(csv.reader(f), [])
        if existing_cols and existing_cols != new_cols:
            # スキーマ変更時のみ既存行を保持したままアトミック移行 (通常運転時は追記のみ)
            union_cols = existing_cols + [c for c in new_cols if c not in existing_cols]
            rows_old: List[Dict[str, Any]] = []
            with path.open("r", encoding="utf-8-sig", newline="") as f:
                for line in csv.reader(f):
                    if line == existing_cols or not line:
                        continue
                    rows_old.append({union_cols[i]: line[i] for i in range(min(len(line), len(union_cols)))})
            rows_old.append({c: clean.get(c, "") for c in union_cols})
            tmp = path.with_suffix(".csv.tmp")
            with tmp.open("w", encoding="utf-8-sig", newline="") as f:
                w = csv.DictWriter(f, fieldnames=union_cols)
                w.writeheader()
                w.writerows(rows_old)
            tmp.replace(path)
            return
        with path.open("a", encoding="utf-8-sig", newline="") as f:
            writer = csv.DictWriter(f, fieldnames=existing_cols or new_cols, extrasaction="ignore")
            writer.writerow(clean)
        return
    with path.open("a", encoding="utf-8-sig", newline="") as f:
        writer = csv.DictWriter(f, fieldnames=new_cols)
        writer.writeheader()
        writer.writerow(clean)


def _append_jsonl(path: Path, payload: Dict[str, Any]) -> None:
    line = json.dumps(_sanitize_json(payload), ensure_ascii=False, allow_nan=False)
    with path.open("a", encoding="utf-8") as f:
        f.write(line + "\n")


# ------------------------------------------------------------------------------
# 1. ユニバース定義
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
    "GLD", "SLV", "CPER", "DBA", "GDX", "DBC", "USO", "TLT", "IEF", "SHY", "TIP", "UUP", "FXE", "FXY",
    "EFA", "EEM", "EWJ", "EWH", "VNQ", "DVY", "BRK-B", "IWM",
    "XLK", "XLF", "XLE", "XLV", "XLI", "XLP", "XLU",
]

COMMOD6_TICKERS: List[str] = ["GLD", "SLV", "CPER", "DBA", "USO", "GDX"]
BROAD_INDEX_ETFS = {"SPY", "QQQ", "UPRO", "TQQQ", "TIP", "UUP", "FXE", "FXY", "EFA", "EEM", "GLD", "SLV", "CPER", "DBA", "USO", "DBC", "GDX", "TLT", "IEF", "SHY", "HYG", "LQD", "VNQ", "DVY", "IWM", "XLK", "XLF", "XLE", "XLV", "XLI", "XLP", "XLU"}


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


def _fetch_fred(series_id: str, index: pd.DatetimeIndex) -> Tuple[pd.Series, bool]:
    """FRED取得。失敗時は黙殺せず (NaN Series, False) を返す (#7)。"""
    url = f"https://fred.stlouisfed.org/graph/fredgraph.csv?id={series_id}"
    try:
        df = pd.read_csv(url)
        dt = pd.to_datetime(df.iloc[:, 0], errors="coerce")
        val = pd.to_numeric(df.iloc[:, 1], errors="coerce")
        s = pd.Series(val.values, index=dt).dropna()
        if len(s) < 20:
            return pd.Series(np.nan, index=index), False
        return s.reindex(index).ffill(), True
    except Exception:
        return pd.Series(np.nan, index=index), False


def cross_check_stooq_prices(yf_latest: Dict[str, float], max_diff_pct: float = 0.03) -> Tuple[Dict[str, Any], List[str]]:
    """改善案#14: 基幹3指標 (SPY / JPY=X / ^N225) を Stooq と二重照合。>3%乖離で停止アラート、通信不可時はWARN止まり。"""
    stooq_map = {"SPY": "spy.us", "JPY=X": "usdjpy", "^N225": "^nkx"}
    report: Dict[str, Any] = {}
    hard_alerts: List[str] = []
    for yf_tk, stq_sym in stooq_map.items():
        yf_px = yf_latest.get(yf_tk)
        if yf_px is None or not np.isfinite(yf_px) or yf_px <= 0:
            continue
        url = f"https://stooq.com/q/d/l/?s={stq_sym}&i=d"
        try:
            req = urllib.request.Request(url, headers={"User-Agent": "StockML-V3.4"})
            with urllib.request.urlopen(req, timeout=6) as resp:
                txt = resp.read().decode("utf-8", errors="ignore").strip().splitlines()
            if len(txt) < 2 or "Close" not in txt[0]:
                report[yf_tk] = {"status": "UNAVAILABLE"}
                continue
            last_row = txt[-1].split(",")
            stq_dt, stq_px = last_row[0], float(last_row[4])
            diff = abs(yf_px / stq_px - 1.0)
            ok = diff <= max_diff_pct
            report[yf_tk] = {"status": "OK" if ok else "DIVERGENCE", "stooq_date": stq_dt, "yf": round(yf_px, 3), "stooq": round(stq_px, 3), "diff_pct": round(diff * 100.0, 2)}
            if not ok:
                hard_alerts.append(f"STOOQ_DIVERGENCE: {yf_tk} yf={yf_px:.2f} vs stooq={stq_px:.2f} ({diff*100:.1f}%)")
        except Exception:
            report[yf_tk] = {"status": "UNAVAILABLE"}
    return report, hard_alerts


def fetch_jp_event_blacklist(tickers: List[str], window_days: int = 2) -> Dict[str, str]:
    """改善案#4: 日本株候補の決算発表日・権利落ち日 (当日〜+2日) をベストエフォート検出しギャップ事故を除外。"""
    excluded: Dict[str, str] = {}
    today = datetime.now(JST).date()
    limit_dt = today + timedelta(days=window_days)
    for tk in tickers:
        try:
            cal = yf.Ticker(tk).calendar
            if not isinstance(cal, dict):
                continue
            for key, label in (("Earnings Date", "EARNINGS"), ("Ex-Dividend Date", "EX_DIV")):
                val = cal.get(key)
                if val is None:
                    continue
                dts = val if isinstance(val, (list, tuple)) else [val]
                for d in dts:
                    dt_obj = pd.to_datetime(d, errors="coerce")
                    if pd.notna(dt_obj):
                        d_only = dt_obj.date()
                        if today <= d_only <= limit_dt:
                            excluded[tk] = f"{label}:{d_only}"
                            break
        except Exception:
            continue
    return excluded


def compute_r04_l3(spy_close: pd.Series, floor: float = 0.35, lam_j: float = 2.5, L_p: int = 3) -> Dict[str, float]:
    """Stage 2 単独昇格 R-04(L=3) 標準化2変数 Persistence-IG-SSM (スコア出力・学習ゼロ)。"""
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
    return {"crisis_score_3d": round(float(p_p[-1]), 4), "w_r04_us": round(w_us, 4), "w_r04_jp_mild": round(w_jp_mild, 4)}


def _hrp_weights(ret_win: pd.DataFrame) -> pd.Series:
    cols = list(ret_win.columns); n = len(cols)
    if n <= 1: return pd.Series(np.ones(n) / max(n, 1), index=cols)
    cov = ret_win.cov().values + 1e-6 * np.eye(n)
    corr = np.clip(ret_win.corr().fillna(0.0).values, -1.0, 1.0); np.fill_diagonal(corr, 1.0)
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


def _compute_sheaf_frustration(px: pd.DataFrame) -> float:
    cols = [c for c in ["SPY", "EFA", "EEM", "EWJ", "TLT", "IEF", "HYG", "LQD", "GLD", "DBC", "XLK", "XLF", "XLU"] if c in px.columns]
    if len(cols) < 6 or len(px) < 65: return 0.0
    win = px[cols].pct_change().replace([np.inf, -np.inf], 0.0).fillna(0.0).iloc[-60:].values
    corr = np.nan_to_num(np.corrcoef(win.T), nan=0.0); np.fill_diagonal(corr, 1.0)
    ac = np.abs(corr); np.fill_diagonal(ac, 0.0)
    A = np.maximum(0.0, np.tanh(ac / 0.4) - math.tanh(0.25 / 0.4))
    W_s = A * np.sign(corr); deg = A.sum(1)
    inv_sd = np.where(deg > 1e-8, 1.0 / np.sqrt(np.maximum(deg, 1e-8)), 0.0)
    L_norm = np.eye(len(cols)) - (inv_sd[:, None] * W_s * inv_sd[None, :])
    return round(float(np.clip(np.linalg.eigvalsh(L_norm)[0], 0.0, 1.0)), 4)


def _compute_waterfill_weights(R_df: pd.DataFrame, kappa_bits: float = 1.0) -> Dict[str, float]:
    sub = R_df.dropna(axis=1, thresh=max(60, int(len(R_df) * 0.8))).fillna(0.0)
    if sub.shape[1] < 5 or len(sub) < 120: return {}
    win = sub.iloc[-252:].values if len(sub) >= 252 else sub.values
    N = win.shape[1]
    S_emp = np.cov(win.T); S_lw = 0.85 * S_emp + 0.15 * np.diag(np.diag(S_emp)) + 1e-6 * np.eye(N)
    m60 = np.abs(sub.iloc[-60:].mean().values) + 1e-4; Om = np.diag(m60 / m60.mean())
    e0, U0 = np.linalg.eigh(S_lw); e0 = np.clip(e0, 1e-6, None)
    S_half = U0 @ np.diag(np.sqrt(e0)) @ U0.T
    M_mat = 0.5 * (S_half @ Om @ S_half + (S_half @ Om @ S_half).T)
    lam, V = np.linalg.eigh(M_mat); lam = np.clip(lam, 1e-8, None)
    lo, hi = 1e-8, float(lam.max()) * 2.0
    for _ in range(40):
        mid = 0.5 * (lo + hi)
        if 0.5 * np.sum(np.maximum(0.0, np.log(lam / mid))) > kappa_bits: lo = mid
        else: hi = mid
    S_wf = S_half @ V @ np.diag(np.minimum(1.0, hi / lam)) @ V.T @ S_half
    inv = np.linalg.inv(S_wf + 1e-5 * np.eye(N)); w = np.maximum(0.0, inv @ np.ones(N))
    w = w / max(w.sum(), 1e-12)
    return {tk: round(float(v), 4) for tk, v in pd.Series(w, index=sub.columns).sort_values(ascending=False).items() if v >= 0.01}


# ------------------------------------------------------------------------------
# 2.5 V3.5 勝者モジュール (Spinu Damped Newton ERC / CTA_NE6_VT12 / 新NISA N4)
# ------------------------------------------------------------------------------
def spinu_erc_weights(cov: np.ndarray, tol: float = 1e-10, max_iter: int = 100) -> np.ndarray:
    """Spinu (2013) Damped Newton ERC ソルバー: min 0.5 x^T Sigma x - (1/N) sum ln(x_i) (100%収束・<1ms)。"""
    n = cov.shape[0]
    sigma = 0.5 * (cov + cov.T) + 1e-10 * np.eye(n)
    x = 1.0 / np.sqrt(np.clip(np.diag(sigma), 1e-10, None))
    x = x / np.sqrt(x @ sigma @ x)

    def _obj(z: np.ndarray) -> float:
        return 0.5 * float(z @ sigma @ z) - (1.0 / n) * float(np.sum(np.log(z)))

    for _ in range(max_iter):
        grad = (sigma @ x) - (1.0 / n) / x
        if np.linalg.norm(grad, ord=np.inf) < tol:
            break
        hess = sigma + np.diag((1.0 / n) / (x * x))
        try:
            dx = -np.linalg.solve(hess, grad)
        except np.linalg.LinAlgError:
            dx = -np.linalg.lstsq(hess, grad, rcond=None)[0]
        alpha = 1.0
        neg = dx < 0
        if np.any(neg):
            alpha = min(1.0, 0.99 * float(np.min(-x[neg] / dx[neg])))
        f0 = _obj(x)
        gd = float(grad @ dx)
        while alpha > 1e-12:
            xn = x + alpha * dx
            if np.all(xn > 0) and _obj(xn) <= f0 + 1e-4 * alpha * gd:
                x = xn
                break
            alpha *= 0.5
        else:
            break
    return x / np.sum(x)


def _compute_cta_ne6_vt12_weights(m: pd.DataFrame) -> Dict[str, float]:
    """Phase XIX 勝者 A3: R-04退避資金リサイクル用 CTA_NE6_VT12 (非株式トレンド・VT12%・上限1.0x)。"""
    cols = [c for c in ["GLD", "DBC", "TLT", "IEF", "TIP", "UUP"] if c in m.columns and m[c].notna().mean() > 0.80]
    if len(cols) < 3 or len(m) < 260:
        return {}
    px = m[cols].ffill()
    rets = px.pct_change().fillna(0.0)
    sig = 0.25 * (
        (px / px.shift(21) - 1.0 > 0).astype(float)
        + (px / px.shift(63) - 1.0 > 0).astype(float)
        + (px / px.shift(126) - 1.0 > 0).astype(float)
        + (px / px.shift(252) - 1.0 > 0).astype(float)
    )
    vol = rets.rolling(60, min_periods=20).std() * np.sqrt(252.0)
    raw_w = sig * (1.0 / (vol + 1e-4)).clip(upper=50.0)
    w_df = raw_w.div(raw_w.sum(axis=1).replace(0.0, np.nan), axis=0).fillna(0.0)
    port_r = (w_df.shift(1) * rets).sum(axis=1)
    pvol = float(port_r.rolling(60, min_periods=20).std().iloc[-1] * np.sqrt(252.0))
    lev = float(np.clip(0.12 / max(pvol, 1e-4), 0.0, 1.0)) if np.isfinite(pvol) else 0.0
    w_last = w_df.iloc[-1] * lev
    return {c: round(float(v), 4) for c, v in w_last.items() if float(v) >= 0.01}


def _compute_nisa_v35_n4_weights(m: pd.DataFrame, us_eff_w: float, cta_ne6_w: Dict[str, float]) -> Dict[str, float]:
    """Phase XIX-B 新NISA無レバ決定版 N4: 50% R-04(CTA循環) + 30% Spinu ERC(F5バラスト) + 20% P3_LO (Long-Only月次)。"""
    out: Dict[str, float] = {}
    out["SPY"] = out.get("SPY", 0.0) + 0.50 * 0.60 * us_eff_w
    out["QQQ"] = out.get("QQQ", 0.0) + 0.50 * 0.40 * us_eff_w
    recycled_sum = 0.0
    for tk, wv in cta_ne6_w.items():
        add_w = 0.50 * (1.0 - us_eff_w) * wv
        out[tk] = out.get(tk, 0.0) + add_w
        recycled_sum += add_w
    rem_r04 = max(0.0, 0.50 * (1.0 - us_eff_w) - recycled_sum)
    if rem_r04 > 1e-4:
        out["JPY_CASH"] = out.get("JPY_CASH", 0.0) + rem_r04

    erc_cols = [c for c in ["SPY", "QQQ", "GLD", "DBC", "IEF", "TLT", "TIP", "SHY"] if c in m.columns and m[c].notna().mean() > 0.80]
    if len(erc_cols) >= 4 and len(m) >= 130:
        sub_r = m[erc_cols].ffill().pct_change().fillna(0.0).iloc[-126:]
        cov = np.cov(sub_r.values, rowvar=False) * 252.0
        w_erc = spinu_erc_weights(0.85 * cov + 0.15 * np.diag(np.diag(cov)))
        if "SPY" in m.columns and "TLT" in m.columns:
            corr_sb = float(m["SPY"].pct_change().rolling(63, min_periods=30).corr(m["TLT"].pct_change()).iloc[-1])
            if np.isfinite(corr_sb) and corr_sb > 0.15 and all(k in erc_cols for k in ("IEF", "TLT", "GLD", "DBC", "SHY")):
                i_ief, i_tlt = erc_cols.index("IEF"), erc_cols.index("TLT")
                i_gld, i_dbc, i_shy = erc_cols.index("GLD"), erc_cols.index("DBC"), erc_cols.index("SHY")
                freed = 0.5 * (w_erc[i_ief] + w_erc[i_tlt])
                w_erc[i_ief] *= 0.5; w_erc[i_tlt] *= 0.5
                w_erc[i_gld] += 0.50 * freed; w_erc[i_dbc] += 0.25 * freed; w_erc[i_shy] += 0.25 * freed
        for tk, wv in zip(erc_cols, w_erc):
            out[tk] = out.get(tk, 0.0) + 0.30 * float(wv)
    else:
        out["JPY_CASH"] = out.get("JPY_CASH", 0.0) + 0.30

    # 3) 20% P3_LO + V3.6 E4 クレジットキャリー (HYG/LQD: HYG/IEF 63d>0時のみ参戦)
    p3_cols = [c for c in ["GLD", "SLV", "DBC", "USO", "TLT", "IEF", "SHY", "TIP", "UUP", "FXE", "FXY", "HYG", "LQD"] if c in m.columns and m[c].notna().mean() > 0.80]
    if len(p3_cols) >= 4 and len(m) >= 260:
        px = m[p3_cols].ffill()
        rets = px.pct_change().fillna(0.0)
        vol = (rets.rolling(60, min_periods=20).std().iloc[-1] * np.sqrt(252.0)).clip(lower=0.04)
        t_sig = 0.25 * (
            (px.iloc[-1] / px.iloc[-22] - 1.0 > 0).astype(float)
            + (px.iloc[-1] / px.iloc[-64] - 1.0 > 0).astype(float)
            + (px.iloc[-1] / px.iloc[-127] - 1.0 > 0).astype(float)
            + (px.iloc[-1] / px.iloc[-253] - 1.0 > 0).astype(float)
        )
        if "HYG" in m.columns and "IEF" in m.columns:
            cred_ok = float((m["HYG"].iloc[-1] / max(float(m["IEF"].iloc[-1]), 1e-8)) / max(float(m["HYG"].iloc[-64] / max(float(m["IEF"].iloc[-64]), 1e-8)), 1e-8) - 1.0) > 0.0
            if not cred_ok:
                for ck in ("HYG", "LQD"):
                    if ck in t_sig.index:
                        t_sig[ck] = 0.0
        w_p3 = (t_sig / (vol + 0.02)).fillna(0.0)
        if float(w_p3.sum()) > 1e-6:
            w_p3 = w_p3 / float(w_p3.sum())
            for tk, wv in w_p3.items():
                if float(wv) > 1e-4:
                    out[tk] = out.get(tk, 0.0) + 0.20 * float(wv)
        else:
            out["JPY_CASH"] = out.get("JPY_CASH", 0.0) + 0.20
    else:
        out["JPY_CASH"] = out.get("JPY_CASH", 0.0) + 0.20

    tot = sum(out.values())
    if tot > 1e-6:
        out = {k: round(v / tot, 4) for k, v in sorted(out.items(), key=lambda kv: kv[1], reverse=True) if v / tot >= 0.005}
    return out


def _build_ohlc_snapshot(
    O: pd.DataFrame,
    H: pd.DataFrame,
    L: pd.DataFrame,
    C: pd.DataFrame,
    v20: pd.DataFrame,
    tickers: List[str],
    currency: str,
    V: Optional[pd.DataFrame] = None,
    usdjpy: float = 1.0,
) -> Dict[str, Dict[str, Any]]:
    """執行ラボ V2.0 用 OHLC/ATR14/MA20/実測20日売買代金(円) スナップショット"""
    out: Dict[str, Dict[str, Any]] = {}
    if len(C) < 2:
        return out
    tr_df = pd.DataFrame(index=C.index, columns=tickers, dtype=float)
    for tk in tickers:
        if tk not in C.columns:
            continue
        c_s = C[tk]
        h_s = H[tk] if tk in H.columns else c_s
        l_s = L[tk] if tk in L.columns else c_s
        pc_s = c_s.shift(1)
        tr_df[tk] = pd.concat([(h_s - l_s).abs(), (h_s - pc_s).abs(), (l_s - pc_s).abs()], axis=1).max(axis=1)
    atr14_df = tr_df.rolling(14, min_periods=5).mean()
    ma20_df = C.rolling(20, min_periods=10).mean()
    adv20_df = (C * V).rolling(20, min_periods=5).mean() if V is not None else None
    dt_str = str(C.index[-1].date())
    for tk in tickers:
        if tk not in C.columns:
            continue
        c_s = C[tk].dropna()
        if len(c_s) < 2:
            continue
        c_last = float(c_s.iloc[-1])
        c_prev = float(c_s.iloc[-2])
        o_last = float(O[tk].dropna().iloc[-1]) if (tk in O.columns and not O[tk].dropna().empty) else c_last
        h_last = float(H[tk].dropna().iloc[-1]) if (tk in H.columns and not H[tk].dropna().empty) else max(o_last, c_last)
        l_last = float(L[tk].dropna().iloc[-1]) if (tk in L.columns and not L[tk].dropna().empty) else min(o_last, c_last)
        a_s = atr14_df[tk].dropna()
        atr_last = float(a_s.iloc[-1]) if not a_s.empty else abs(h_last - l_last)
        v_s = v20[tk].dropna() if tk in v20.columns else pd.Series(dtype=float)
        vol_last = float(v_s.iloc[-1]) if not v_s.empty else 0.20
        m20_s = ma20_df[tk].dropna() if tk in ma20_df.columns else pd.Series(dtype=float)
        ma20_last = float(m20_s.iloc[-1]) if not m20_s.empty else c_last
        adv_jpy = 200e8 if currency == "JPY" else 500e8
        if adv20_df is not None and tk in adv20_df.columns and not adv20_df[tk].dropna().empty:
            raw_adv = float(adv20_df[tk].dropna().iloc[-1])
            if np.isfinite(raw_adv) and raw_adv > 0:
                adv_jpy = raw_adv * (1.0 if currency == "JPY" else usdjpy)
        out[tk] = {
            "date": dt_str,
            "open": round(o_last, 3),
            "high": round(h_last, 3),
            "low": round(l_last, 3),
            "close": round(c_last, 3),
            "prev_close": round(c_prev, 3),
            "atr14": round(atr_last, 4),
            "ma20": round(ma20_last, 3),
            "vol20": round(vol_last, 4),
            "adv20_jpy": round(adv_jpy, 0),
            "currency": currency,
        }
    return out


# ------------------------------------------------------------------------------
# 3. グローバル (US_R04 + RealAsset[COMMOD6/CTA] + ETF専用13本HRP + 独自指標)
# ------------------------------------------------------------------------------
def compute_global_v3_targets(
    us_capital_jpy: float,
    real_asset_capital_jpy: float,
    hrp_capital_jpy: float,
    real_asset_mode: str = "COMMOD6",  # "COMMOD6" | "CTA" | "SPLIT_50_50" (#2 二重計上防止)
    fx_hedge_enabled: bool = False,    # TrueならFX口座でヘッジ売りを出す前提、Falseなら現物無ヘッジ統一 (#3)
    r04_recycle_to_cta: bool = True,   # V3.5 A3: R-04退避資金をCTA_NE6_VT12へ自動循環
    smart_lev_us: bool = False,        # Phase XXII A2c + V3.6 E3a: 平時かつ夜間機関フロー>0のみUPRO/TQQQ置換
    enable_overnight_flow: bool = True,  # V3.6 N5c: SPY夜間機関20日フロー <-1.5% で0.5xブレーキ
    cta_capital_jpy: Optional[float] = None,       # Crossandra並列ボット用: 明示指定時はCTAも同時算出
    commod6_capital_jpy: Optional[float] = None,   # Crossandra並列ボット用: 明示指定時はCOMMOD6も同時算出
) -> Dict[str, Any]:
    start_dt = (datetime.now() - timedelta(days=900)).strftime("%Y-%m-%d")  # 504日+252日余裕 (#5)
    dl = yf.download(GLOBAL_TICKERS, start=start_dt, auto_adjust=True, progress=False, threads=False)
    raw = dl["Close"]
    raw_open = dl["Open"] if "Open" in dl else pd.DataFrame(index=raw.index)
    raw_high = dl["High"] if "High" in dl else raw.copy()
    raw_low = dl["Low"] if "Low" in dl else raw.copy()
    raw_vol = dl["Volume"] if "Volume" in dl else pd.DataFrame(0.0, index=raw.index, columns=raw.columns)
    if getattr(raw.index, "tz", None) is not None:
        raw.index = raw.index.tz_localize(None)
        for _df in (raw_open, raw_high, raw_low, raw_vol):
            if not _df.empty and getattr(_df.index, "tz", None) is not None:
                _df.index = _df.index.tz_localize(None)

    # データ鮮度 & 最終行欠損チェック (Fix0: 東京時間実行時のJPY=X先行バーを除外しSPY確定営業日で監査 #7)
    data_issues: List[str] = []
    us_raw = raw.loc[raw["SPY"].notna()] if "SPY" in raw.columns else raw
    if len(us_raw) < 260:
        data_issues.append(f"GLOBAL_SHORT_HISTORY: {len(us_raw)} rows")
    raw_last = us_raw.iloc[-1] if len(us_raw) else pd.Series(dtype=float)
    for req_tk in ("SPY", "QQQ", "TLT", "HYG", "GLD", "JPY=X"):
        if req_tk not in us_raw.columns or pd.isna(raw_last.get(req_tk, np.nan)):
            data_issues.append(f"GLOBAL_LAST_ROW_MISSING: {req_tk}")
    m = us_raw.ffill(limit=3).dropna(subset=[c for c in ["SPY", "TLT", "HYG", "GLD", "JPY=X"] if c in us_raw.columns])
    idx = m.index; last_dt = idx[-1]; age_days = (datetime.now() - last_dt.to_pydatetime()).days
    if age_days > 7:
        data_issues.append(f"GLOBAL_STALE_DATA: last={last_dt.date()} ({age_days}d old)")
    usdjpy = float(raw["JPY=X"].dropna().iloc[-1]) if "JPY=X" in raw.columns and raw["JPY=X"].notna().any() else float(m["JPY=X"].iloc[-1])

    # 1) R-04(L=3) 米国株単層装甲 ＋ V3.6 N5c 夜間機関フロー ＋ E3a 3x許可ゲート ＋ A3 CTA循環
    r04 = compute_r04_l3(m["SPY"])
    ov_20_now = 0.0
    w_ov_now = 1.0
    if "SPY" in raw_open.columns and len(m) > 25:
        spy_op = raw_open["SPY"].reindex(m.index).ffill(limit=3)
        r_ov = (spy_op / m["SPY"].shift(1) - 1.0).fillna(0.0)
        ov_20_s = r_ov.rolling(20, min_periods=10).sum()
        ov_20_now = float(ov_20_s.iloc[-1]) if np.isfinite(ov_20_s.iloc[-1]) else 0.0
        if enable_overnight_flow:
            w_ov_s = _deadband(pd.Series(np.where(ov_20_s < -0.015, 0.50, 1.0), index=m.index), band=0.10)
            w_ov_now = float(w_ov_s.iloc[-1])
    us_eff_w = min(r04["w_r04_us"], w_ov_now) if enable_overnight_flow else r04["w_r04_us"]
    cta_ne6_w = _compute_cta_ne6_vt12_weights(m)
    smart_lev_active = bool(smart_lev_us and us_eff_w >= 0.95 and (ov_20_now > 0.0 if enable_overnight_flow else True))
    if smart_lev_active:
        us_alloc_map: Dict[str, float] = {
            "UPRO": 0.60 * us_eff_w,
            "TQQQ": 0.40 * us_eff_w,
        }
    else:
        us_alloc_map = {
            "SPY": 0.60 * us_eff_w,
            "QQQ": 0.40 * us_eff_w,
        }
    cash_rem = max(0.0, 1.0 - us_eff_w)
    if r04_recycle_to_cta and cash_rem > 1e-4 and cta_ne6_w:
        recycled = 0.0
        for tk, wv in cta_ne6_w.items():
            add_w = cash_rem * wv
            if add_w >= 0.005:
                us_alloc_map[tk] = us_alloc_map.get(tk, 0.0) + add_w
                recycled += add_w
        rem_cash = max(0.0, cash_rem - recycled)
        if rem_cash >= 0.005:
            us_alloc_map["JPY_CASH"] = rem_cash
    elif cash_rem >= 0.005:
        us_alloc_map["JPY_CASH"] = cash_rem

    us_orders = [
        {"ticker": tk, "weight": round(wv, 4), "target_jpy": round(us_capital_jpy * wv)}
        for tk, wv in sorted(us_alloc_map.items(), key=lambda kv: kv[1], reverse=True)
    ]
    # Crossandra並列ボット用: R-04+N5c -> CTA_NE6_VT12循環版を常に提供
    us_r04_cta_map: Dict[str, float] = (
        {"UPRO": 0.60 * us_eff_w, "TQQQ": 0.40 * us_eff_w} if smart_lev_active
        else {"SPY": 0.60 * us_eff_w, "QQQ": 0.40 * us_eff_w}
    )
    if cash_rem > 1e-4 and cta_ne6_w:
        _rec = 0.0
        for tk, wv in cta_ne6_w.items():
            add_w = cash_rem * wv
            if add_w >= 0.005:
                us_r04_cta_map[tk] = us_r04_cta_map.get(tk, 0.0) + add_w
                _rec += add_w
        if max(0.0, cash_rem - _rec) >= 0.005:
            us_r04_cta_map["JPY_CASH"] = max(0.0, cash_rem - _rec)
    elif cash_rem >= 0.005:
        us_r04_cta_map["JPY_CASH"] = cash_rem
    us_r04_cta_orders = [
        {"ticker": tk, "weight": round(wv, 4), "target_jpy": round(us_capital_jpy * wv)}
        for tk, wv in sorted(us_r04_cta_map.items(), key=lambda kv: kv[1], reverse=True)
    ]
    nisa_v35_n4_weights = _compute_nisa_v35_n4_weights(m, us_eff_w, cta_ne6_w)

    # 2) 実物資産枠 (通常は資金配分を100%厳密分離; Crossandra並列ボット用明示指定時は両方算出)
    cta_cap = float(cta_capital_jpy) if cta_capital_jpy is not None else (
        real_asset_capital_jpy if real_asset_mode == "CTA" else (0.5 * real_asset_capital_jpy if real_asset_mode == "SPLIT_50_50" else 0.0)
    )
    c6_cap = float(commod6_capital_jpy) if commod6_capital_jpy is not None else (
        real_asset_capital_jpy if real_asset_mode == "COMMOD6" else (0.5 * real_asset_capital_jpy if real_asset_mode == "SPLIT_50_50" else 0.0)
    )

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
    if rem > 1e-6: cta_w["SHY" if fx_mom60 > 0 else "JPY_CASH"] = rem
    cta_orders = [{"ticker": k, "weight": round(v, 4), "target_jpy": round(cta_cap * v)} for k, v in cta_w.items()] if cta_cap > 0 else []

    c6_tks = [t for t in COMMOD6_TICKERS if t in m.columns and m[t].notna().mean() > 0.85]
    commod_orders: List[Dict[str, Any]] = []
    if c6_cap > 0 and len(c6_tks) >= 4:
        c6_p = m[c6_tks]; c6_rj = c6_p.multiply(m["JPY=X"], axis=0).pct_change().replace([np.inf,-np.inf],0).fillna(0.0)
        w_c6_hrp = _hrp_weights(c6_rj.iloc[-252:])
        c6_ma100 = c6_p.rolling(100, min_periods=60).mean()
        c6_n52 = c6_p / c6_p.rolling(252, min_periods=120).max()
        c6_rv = (c6_p.pct_change().rolling(20, min_periods=10).std() * np.sqrt(252.0)).clip(lower=0.08)
        sc_c6 = c6_n52.where((c6_p > c6_ma100) & (c6_n52 > 0.88)).iloc[-1].dropna()
        w_c6_se11 = pd.Series(0.0, index=c6_tks)
        if len(sc_c6):
            pk = sc_c6.nlargest(min(2, len(sc_c6))).index
            iv = (1.0 / c6_rv.iloc[-1][pk]).fillna(0.0)
            if iv.sum() > 0: w_c6_se11[pk] = (iv / iv.sum()).values
        w_c6_mix = 0.50 * w_c6_hrp + 0.50 * w_c6_se11
        cash_c6 = max(0.0, 1.0 - float(w_c6_mix.sum()))
        for tk, wv in w_c6_mix.sort_values(ascending=False).items():
            if wv >= 0.01: commod_orders.append({"ticker": tk, "weight": round(float(wv), 4), "target_jpy": round(c6_cap * float(wv))})
        if cash_c6 >= 0.01:
            commod_orders.append({"ticker": "JPY_CASH", "weight": round(cash_c6, 4), "target_jpy": round(c6_cap * cash_c6)})

    # 3) ETF専用13本因果HRP (#3: 売買不可FX_G10_CARRYは分離、#4: レバ上限1.0x＆リバランス日同期＆レバ後コスト)
    is_m = pd.Series(idx.to_period("M"), index=idx).ne(pd.Series(idx.to_period("M"), index=idx).shift(1)).fillna(True)
    is_w = pd.Series(idx.isocalendar().week.to_numpy(), index=idx).ne(pd.Series(idx.isocalendar().week.to_numpy(), index=idx).shift(1)).fillna(True)
    irx = (m["^IRX"].clip(0.0, 10.0).fillna(0.0) / 100.0 / 252.0).shift(1).fillna(0.0) if "^IRX" in m.columns else pd.Series(0.00015, index=idx)
    etfs = [c for c in ["SPY","EFA","EEM","EWJ","EWH","TLT","IEF","SHY","GLD","SLV","DBC","USO","VNQ","DVY","BRK-B","IWM","LQD","HYG","XLK","XLF","XLE","XLV","XLI","XLP","XLU"] if c in m.columns]
    p_u = m[etfs]; r_u = p_u.pct_change().replace([np.inf,-np.inf],0.0).fillna(0.0)
    r_j = p_u.multiply(m["JPY=X"], axis=0).pct_change().replace([np.inf,-np.inf],0.0).fillna(0.0)
    # fx_hedge_enabled=False なら H2/H7/H10 も無ヘッジ円リターン r_j で統一評価 (#3)
    r_hdg = r_u.sub(irx, axis=0) if fx_hedge_enabled else r_j
    v_j20 = (r_j.rolling(20, min_periods=10).std() * np.sqrt(252.0)).clip(lower=0.04)
    v_h20 = ((r_u if fx_hedge_enabled else r_j).rolling(20, min_periods=10).std() * np.sqrt(252.0)).clip(lower=0.04)

    def _run_s(w_raw: pd.DataFrame, r_mat: pd.DataFrame, mask: pd.Series, tv: float = 0.12) -> Tuple[pd.Series, Dict[str, float]]:
        # 改善案#1: 各スリーブは「無レバの素のリターン」で構築し、HRP合成後に全体で1回だけボラターゲットを適用
        ws_base = w_raw.where(mask).ffill().shift(1).fillna(0.0)
        net_ret = (ws_base * r_mat[w_raw.columns]).sum(1) - ws_base.diff().abs().sum(1).fillna(0.0) * 0.0005
        wl = w_raw.where(mask).ffill().iloc[-1]
        return net_ret.fillna(0.0), {c: float(v) for c, v in wl.items() if abs(v) > 1e-4}

    sl: Dict[str, pd.Series] = {}; sh: Dict[str, Dict[str, float]] = {}
    cz = ((m["HYG"]/m["LQD"]) - (m["HYG"]/m["LQD"]).rolling(60).mean()) / (m["HYG"]/m["LQD"]).rolling(60).std().clip(lower=1e-6)
    fx_carry_signal_on = bool(cz.iloc[-1] > -1.0) if np.isfinite(cz.iloc[-1]) else False  # FX口座用独立シグナル (#3)

    m120_s, m120_e = p_u["SPY"].pct_change(120), p_u["EFA"].pct_change(120)
    wf3 = pd.DataFrame({"SPY": np.where((m120_s>0)&(m120_s>=m120_e),1.0,0.0), "EFA": np.where((m120_e>0)&(m120_e>m120_s),1.0,0.0)}, index=idx)
    wf3["IEF"] = 1.0 - wf3["SPY"] - wf3["EFA"]
    sl["F3_GEM_DualMom"], sh["F3_GEM_DualMom"] = _run_s(wf3, r_j, is_m, 0.12)

    cmd = ["GLD","SLV","DBC","USO"]; rf4 = (1.0/v_j20[cmd]).where((p_u[cmd].pct_change(60)>0)|(p_u[cmd].pct_change(120)>0), 0.0)
    wf4 = rf4.div(rf4.sum(1).clip(lower=1.0), 0); wf4["SHY"] = (1.0 - wf4.sum(1)).clip(lower=0.0)
    sl["F4_Commod_Trend"], sh["F4_Commod_Trend"] = _run_s(wf4, r_j, is_m, 0.12)

    d3 = ["XLU","XLP","XLV"]; rf5 = (1.0/v_j20[d3]).where(p_u[d3] > p_u[d3].rolling(200, min_periods=60).mean(), 0.0)
    wf5 = rf5.div(rf5.sum(1).clip(lower=1.0), 0); wf5["SHY"] = (1.0 - wf5.sum(1)).clip(lower=0.0)
    sl["F5_Def3_MA200"], sh["F5_Def3_MA200"] = _run_s(wf5, r_j, is_m, 0.12)

    ok8 = p_u["VNQ"].pct_change(120) > 0
    sl["F8_REIT_DualMom"], sh["F8_REIT_DualMom"] = _run_s(pd.DataFrame({"VNQ": np.where(ok8,1.0,0.0), "IEF": np.where(ok8,0.0,1.0)}, index=idx), r_j, is_m, 0.12)

    ae = ["EEM","EWJ","EWH"]; rf9 = (1.0/v_j20[ae]).where(p_u[ae] > p_u[ae].rolling(120, min_periods=40).mean(), 0.0)
    wf9 = rf9.div(rf9.sum(1).clip(lower=1.0), 0); wf9["SHY"] = (1.0 - wf9.sum(1)).clip(lower=0.0)
    sl["F9_Asia_EM_Mom"], sh["F9_Asia_EM_Mom"] = _run_s(wf9, r_j, is_m, 0.12)

    rp3 = ["SPY","TLT","GLD"]; wf10 = (1.0/v_j20[rp3]).div((1.0/v_j20[rp3]).sum(1), 0)
    sl["F10_SPD_Swap"], sh["F10_SPD_Swap"] = _run_s(wf10, r_j, is_w, 0.12)

    gs = np.log((p_u["GLD"]/p_u["SLV"]).clip(lower=1e-4))
    zgs = ((gs - gs.rolling(120, min_periods=40).mean()) / gs.rolling(120, min_periods=40).std().clip(lower=1e-4)).fillna(0.0)
    pmi = 0.5*(p_u["GLD"]/p_u["GLD"].iloc[0]) + 0.5*(p_u["SLV"]/p_u["SLV"].iloc[0]); pmo = pmi > pmi.rolling(120, min_periods=40).mean()
    wg5 = pd.DataFrame(0.0, index=idx, columns=["GLD","SLV","SHY"])
    wg5["GLD"] = np.where(pmo, np.where(zgs<-0.5,0.70,np.where(zgs>0.5,0.30,0.50)), 0.0)
    wg5["SLV"] = np.where(pmo, 1.0 - wg5["GLD"], 0.0); wg5["SHY"] = np.where(pmo, 0.0, 1.0)
    sl["G5_Gold_Silver_RV"], sh["G5_Gold_Silver_RV"] = _run_s(wg5, r_j, is_m, 0.12)

    sec = ["XLK","XLF","XLE","XLV","XLI","XLP","XLU","TLT","GLD"]
    rg7 = 1.0 / (v_j20[sec] * (1.0 + r_j[sec].rolling(60, min_periods=20).corr(r_j["SPY"]).clip(0,1).fillna(0.5)))
    sl["G7_Sector_AntiCorr"], sh["G7_Sector_AntiCorr"] = _run_s(rg7.div(rg7.sum(1).clip(lower=1e-6), 0), r_j, is_w, 0.12)

    cyc = (((p_u["XLI"]/p_u["GLD"]).pct_change(60)>0).astype(int) + ((p_u["DBC"]/p_u["GLD"]).pct_change(60)>0).astype(int)) >= 1
    wg8 = pd.DataFrame({c: np.where(cyc, 1/3, 0.0) for c in ["XLI","XLE","IWM"]}, index=idx)
    for c in ["TLT","GLD","XLP"]: wg8[c] = np.where(cyc, 0.0, 1/3)
    sl["G8_Cyclical_Barometer"], sh["G8_Cyclical_Barometer"] = _run_s(wg8, r_j, is_m, 0.12)

    inc = ["DVY","XLU","XLP","VNQ","LQD","GLD"]
    sv = np.sqrt((r_j[inc].clip(upper=0.0)**2).rolling(60, min_periods=20).mean()*252.0).clip(lower=0.04)
    rg10 = (1.0/sv).where(p_u[inc] > p_u[inc].rolling(150, min_periods=60).mean(), 0.0)
    wg10 = rg10.div(rg10.sum(1).clip(lower=1.0), 0); wg10["SHY"] = (1.0 - wg10.sum(1)).clip(lower=0.0)
    sl["G10_Downside_Income"], sh["G10_Downside_Income"] = _run_s(wg10, r_j, is_m, 0.10)

    rh2 = 1.0 / (v_h20[sec] * (1.0 + (r_u if fx_hedge_enabled else r_j)[sec].rolling(60, min_periods=20).corr((r_u if fx_hedge_enabled else r_j)["SPY"]).clip(0,1).fillna(0.5)))
    sl["H2_Hedged_AntiCorr"], sh["H2_Hedged_AntiCorr"] = _run_s(rh2.div(rh2.sum(1).clip(lower=1e-6), 0), r_hdg, is_w, 0.12)

    qu = ["BRK-B","XLV","XLP","XLU","DVY"]; vq60 = ((r_u if fx_hedge_enabled else r_j)[qu].rolling(60, min_periods=20).std()*np.sqrt(252.0)).clip(lower=0.05)
    rh7 = (1.0/vq60).where(p_u[qu] > p_u[qu].rolling(200, min_periods=60).mean(), 0.0)
    sl["H7_Quality_BRK_Hedged"], sh["H7_Quality_BRK_Hedged"] = _run_s(rh7.div(rh7.sum(1).clip(lower=1.0), 0), r_hdg, is_m, 0.12)

    is_win = pd.Series(idx.month.isin([11,12,1,2,3,4]), index=idx)
    wu, su = ["SPY","IWM","EFA","XLI"], ["TLT","GLD","XLP","XLV"]
    ww = (1.0/v_h20[wu]).div((1.0/v_h20[wu]).sum(1), 0); ws_ = (1.0/v_h20[su]).div((1.0/v_h20[su]).sum(1), 0)
    wh10 = pd.DataFrame({c: np.where(is_win, ww[c], 0.0) for c in wu}, index=idx)
    for c in su: wh10[c] = np.where(~is_win, ws_[c], 0.0)
    sl["H10_Seasonality_Hedged"], sh["H10_Seasonality_Hedged"] = _run_s(wh10, r_hdg, is_m, 0.10)

    df_13 = pd.DataFrame(sl, index=idx).fillna(0.0)
    hrp_w = _hrp_weights(df_13.iloc[-252:])
    # 改善案#1: 合成ポートフォリオ全体に対して1回だけボラターゲット (年率10%・上限1.0x・週次更新) を適用
    hrp_port_r = (df_13 * hrp_w).sum(1)
    hrp_rv = (hrp_port_r.rolling(20, min_periods=10).std() * np.sqrt(252.0)).shift(1).clip(lower=0.04)
    hrp_lev_series = (0.10 / hrp_rv).clip(0.30, 1.0).where(is_w).ffill().fillna(1.0)
    hrp_port_lev = float(hrp_lev_series.iloc[-1])

    net_alloc: Dict[str, float] = {}; usd_hedge_frac = 0.0
    for sn, sw in hrp_w.items():
        for tk, tw in sh.get(sn, {}).items():
            eff_w = float(sw) * float(tw) * hrp_port_lev
            net_alloc[tk] = net_alloc.get(tk, 0.0) + eff_w
            if fx_hedge_enabled and "Hedged" in sn:
                usd_hedge_frac += eff_w
    tot = sum(net_alloc.values())
    if tot < 0.999: net_alloc["JPY_CASH"] = 1.0 - tot
    hrp_orders = [
        {"ticker": tk, "weight": round(w, 4), "target_jpy": round(hrp_capital_jpy * w)}
        for tk, w in sorted(net_alloc.items(), key=lambda kv: kv[1], reverse=True) if w >= 0.005
    ]
    fx_hedge_order = (
        {"pair": "USD/JPY", "side": "SELL", "notional_jpy": round(hrp_capital_jpy * usd_hedge_frac)}
        if (fx_hedge_enabled and usd_hedge_frac >= 0.01) else None
    )

    # 4) 2027+ ペーパー監視 ＆ 独自指標 (FRED失敗を明示しNaNを安全処理 #7)
    dgs10, ok10 = _fetch_fred("DGS10", idx); dgs2, ok2 = _fetch_fred("DGS2", idx)
    fred_ok = bool(ok10 and ok2 and np.isfinite(dgs10.shift(1).iloc[-1]) and np.isfinite(dgs2.shift(1).iloc[-1]))
    q_gr = int(((m["DBC"]/m["GLD"]).pct_change(40).iloc[-1] > 0.0)) if len(m) > 45 else 1
    q_cr = int(((m["HYG"]/m["LQD"]).pct_change(20).iloc[-1] > 0.0)) if len(m) > 25 else 1
    q_yc: Optional[int] = int((dgs10.shift(1).iloc[-1] - dgs2.shift(1).iloc[-1]) > -0.20) if fred_ok else None
    q06_eq = round(0.35 + 0.55 * (q_gr + q_cr + q_yc) / 3.0, 3) if q_yc is not None else None
    sheaf_f = _compute_sheaf_frustration(m)

    vix_ok = ("^VIX" in m.columns and "^VIX3M" in m.columns and np.isfinite(m["^VIX"].iloc[-1]) and np.isfinite(m["^VIX3M"].iloc[-1]))
    vr_now = float(m["^VIX"].iloc[-1] / max(m["^VIX3M"].iloc[-1], 1.0)) if vix_ok else 0.95
    cz_now = float(cz.iloc[-1]) if np.isfinite(cz.iloc[-1]) else 0.0
    gci_score = round(float(np.clip(
        35.0 * r04["crisis_score_3d"]
        + 25.0 * np.clip(sheaf_f / 0.25, 0.0, 1.0)
        + 20.0 * np.clip((vr_now - 0.90) / 0.25, 0.0, 1.0)
        + 20.0 * np.clip((-cz_now) / 2.5, 0.0, 1.0),
        0.0, 100.0
    )), 1)
    s20 = float(m["SPY"].pct_change(20).iloc[-1]) if len(m) > 25 else 0.0
    cg20 = float((m["DBC"]/m["GLD"]).pct_change(20).iloc[-1]) if len(m) > 25 else 0.0
    aj20 = float(m["AUDJPY=X"].pct_change(20).iloc[-1]) if ("AUDJPY=X" in m.columns and len(m) > 25) else 0.0
    cads_score = round(float((s20 - 0.5 * (cg20 + aj20)) * 100.0), 2)

    qqq_ret1d = float(m["QQQ"].pct_change().iloc[-1]) if "QQQ" in m.columns and len(m) > 2 else 0.0
    spy_mom60 = float(m["SPY"].pct_change(60).iloc[-1]) if "SPY" in m.columns and len(m) > 61 else 0.0
    exec_signals = {
        "qqq_ret1d_pct": round(qqq_ret1d * 100.0, 2),
        "spy_mom60_pct": round(spy_mom60 * 100.0, 2),
        "us_hot_night": bool(qqq_ret1d > 0.020),
        "us_downtrend_60d": bool(spy_mom60 < 0.0),
    }
    price_tks = sorted(set(etfs) | set(COMMOD6_TICKERS) | {"TIP", "UUP", "FXE", "FXY"})
    extra_prices_usd = {tk: round(float(m[tk].dropna().iloc[-1]), 2) for tk in price_tks if tk in m.columns and not m[tk].dropna().empty}
    us_missing_tickers = [tk for tk in etfs if tk not in m.columns or m[tk].dropna().empty]
    v_u20 = (r_u.rolling(20, min_periods=10).std() * np.sqrt(252.0)).clip(lower=0.04)
    ohlc_us = _build_ohlc_snapshot(raw_open.reindex(idx), raw_high.reindex(idx), raw_low.reindex(idx), m, v_u20, price_tks, "USD", V=raw_vol.reindex(idx), usdjpy=usdjpy)

    return {
        "data_date": str(last_dt.date()),
        "data_issues": data_issues,
        "fred_ok": fred_ok,
        "usdjpy": round(usdjpy, 3),
        "us_missing_tickers": us_missing_tickers,
        "r04": r04,
        "fx_hedge_enabled": fx_hedge_enabled,
        "fx_hedge_order": fx_hedge_order,
        "fx_g10_carry_on": fx_carry_signal_on,
        "us_orders": us_orders,
        "us_r04_cta_orders": us_r04_cta_orders,
        "cta_orders": cta_orders,
        "commod6_orders": commod_orders,
        "hrp13_orders": hrp_orders,
        "hrp14_orders": hrp_orders,
        "hrp13_usd_hedge_frac": round(usd_hedge_frac, 4),
        "hrp14_usd_hedge_frac": round(usd_hedge_frac, 4),
        "extra_prices_usd": extra_prices_usd,
        "ohlc_us": ohlc_us,
        "exec_signals": exec_signals,
        "r04_recycle_to_cta": r04_recycle_to_cta,
        "smart_lev_us": smart_lev_us,
        "smart_lev_active": smart_lev_active,
        "overnight_flow_20d_pct": round(ov_20_now * 100.0, 2),
        "overnight_flow_gate": round(w_ov_now, 4),
        "nisa_v35_n4_weights": nisa_v35_n4_weights,
        "price_history": m,
        "proprietary_indicators": {
            "GCI_crisis_0_100": gci_score,
            "GCI_regime": "ALERT" if gci_score >= 65 else ("CAUTION" if gci_score >= 30 else "CALM"),
            "CADS_divergence_pct": cads_score,
        },
        "monitors_2027": {
            "q06_signals": {"growth": q_gr, "credit": q_cr, "yield_curve": q_yc, "fred_ok": fred_ok},
            "q06_eq_target": q06_eq,
            "sheaf_frustration_lmin": sheaf_f,
        },
    }


# ------------------------------------------------------------------------------
# 4. 日本株短期 V3.0 (確定5本柱 ＋ 単元株/S株 充足率診断 #6)
# ------------------------------------------------------------------------------
def compute_jp_v3_targets(
    jp_capital_jpy: float,
    w_us_mild: float = 1.0,
    use_us_mild_brake: bool = False,
    enable_event_filter: bool = True,
    enable_jp_corr_brake: bool = True,  # V3.6 N1a: JP30平均ペアワイズ相関 Z>1.2 (L=3持続) 0.5xブレーキ
) -> Dict[str, Any]:
    all_stocks = sorted(set(JP30) | {t for lst in JP_THEMES.values() for t in lst})
    start_dt = (datetime.now() - timedelta(days=430)).strftime("%Y-%m-%d")
    raw = yf.download(all_stocks + ["^N225"], start=start_dt, auto_adjust=True, progress=False, threads=False)
    O = raw["Open"].ffill(limit=3) if "Open" in raw else raw["Close"].ffill(limit=3)
    H = raw["High"].ffill(limit=3); L = raw["Low"].ffill(limit=3); C = raw["Close"].ffill(limit=3); V = raw["Volume"].fillna(0.0)
    if getattr(C.index, "tz", None) is not None:
        for df_ in (O, H, L, C, V): df_.index = df_.index.tz_localize(None)

    jp_issues: List[str] = []
    if len(C) < 150: jp_issues.append(f"JP_SHORT_HISTORY: {len(C)} rows")
    last_dt = C.index[-1]
    if (datetime.now() - last_dt.to_pydatetime()).days > 7:
        jp_issues.append(f"JP_STALE_DATA: last={last_dt.date()}")
    miss_ratio = float(raw["Close"][JP30].iloc[-1].isna().mean())
    if miss_ratio > 0.25:
        jp_issues.append(f"JP_LAST_ROW_MISSING_RATIO: {miss_ratio*100:.0f}%")

    R = C.pct_change().replace([np.inf, -np.inf], np.nan)
    v20 = (R.rolling(20, min_periods=10).std() * np.sqrt(252.0)).clip(lower=0.08)
    ma100 = C.rolling(100, min_periods=60).mean()
    ibs = ((C - L) / (H - L).clip(lower=1e-6)).clip(0.0, 1.0)
    vol_rat = V / V.rolling(20, min_periods=10).mean().clip(lower=1.0)
    alive = C.notna() & ma100.notna() & v20.notna()

    c25 = alive[JP30] & (C[JP30] > ma100[JP30]) & (ibs[JP30] < 0.20)
    r25 = (1.0 / v20[JP30]).where(ibs[JP30].where(c25).rank(axis=1, ascending=True) <= 5, 0.0)
    w25 = sum(r25.div(r25.sum(1).clip(lower=1.0), 0).shift(k).fillna(0.0) for k in range(5)) / 5.0

    Cj, Hj, Lj, Vj = C[JP30], H[JP30], L[JP30], V[JP30]
    yv = (Cj * Vj).clip(lower=0.0).fillna(0.0)
    cmf5 = ((((Cj-Lj)-(Hj-Cj))/(Hj-Lj).clip(lower=1e-6)).clip(-1,1) * yv).rolling(5, min_periods=3).sum() / yv.rolling(5, min_periods=3).sum().clip(lower=1.0)
    sh = yv.div(yv.sum(1).clip(lower=1.0), 0)
    mom_f = (sh.rolling(5, min_periods=3).mean() / sh.rolling(20, min_periods=10).mean().clip(lower=1e-6) - 1.0) * cmf5.clip(lower=0.0)
    c8 = alive[JP30] & (Cj > ma100[JP30]) & (cmf5 > 0.05)
    r8 = (1.0 / v20[JP30]).where(mom_f.where(c8).rank(axis=1, ascending=False) <= 5, 0.0)
    w_mf8 = sum(r8.div(r8.sum(1).clip(lower=1.0), 0).shift(k).fillna(0.0) for k in range(5)) / 5.0

    th_tks = sorted({t for lst in JP_THEMES.values() for t in lst})
    w_th6_1d = pd.DataFrame(0.0, index=C.index, columns=th_tks); rel5 = pd.DataFrame(index=C.index); nk_r5 = C["^N225"].pct_change(5)
    for th, tks in JP_THEMES.items():
        val = [t for t in tks if t in C.columns]; ta = C[val].notna()
        burst = ((R[val] > 0.01) & (vol_rat[val] > 1.3) & ta).sum(1) / ta.sum(1).clip(lower=1.0)
        rel5[th] = C[val].pct_change(5).mean(1) - nk_r5
        rk = R[val].where(ta).rank(axis=1, ascending=True)
        for tk in val: w_th6_1d[tk] += np.where((burst >= 0.40) & (rk[tk] <= 2) & ta[tk], 0.5, 0.0)
    w_th6 = sum(w_th6_1d.div(w_th6_1d.sum(1).clip(lower=1.0), 0).shift(k).fillna(0.0) for k in range(5)) / 5.0
    sig5 = ((rel5.rank(axis=1, ascending=False) <= 2) & (rel5 > 0.01)).astype(float)
    w_th5_t = sum(sig5.div(sig5.sum(1).clip(lower=1.0), 0).shift(k).fillna(0.0) for k in range(20)) / 20.0
    w_th5 = pd.DataFrame(0.0, index=C.index, columns=th_tks)
    for th, tks in JP_THEMES.items():
        val = [t for t in tks if t in C.columns]; ta = C[val].notna(); na = ta.sum(1).clip(lower=1.0)
        for tk in val: w_th5[tk] += np.where(ta[tk], w_th5_t[th] / na, 0.0)

    n52 = C[JP30] / H[JP30].rolling(252, min_periods=120).max()
    c11 = alive[JP30] & (C[JP30] > ma100[JP30]) & (n52 > 0.88)
    r11 = (1.0 / v20[JP30]).where(n52.where(c11).rank(axis=1, ascending=False) <= 6, 0.0)
    w_se11 = sum(r11.div(r11.sum(1).clip(lower=1.0), 0).shift(k).fillna(0.0) for k in range(20)) / 20.0

    # V3.6 N1a: JP30 平均ペアワイズ相関 (rho_bar_20) Z>1.2 L=3持続ブレーキ (TO増ゼロでDD圧縮)
    jp_corr_z_now = 0.0
    jp_corr_brake_mult = 1.0
    if enable_jp_corr_brake and len(R) >= 120:
        r_j30 = R[JP30].fillna(0.0)
        mu_c = r_j30.rolling(20, min_periods=20).mean()
        sd_c = r_j30.rolling(20, min_periods=20).std().clip(lower=1e-8)
        z_c = (r_j30 - mu_c) / sd_c
        n_val = z_c.notna().sum(axis=1).clip(lower=2)
        rho20 = ((z_c.sum(axis=1).rolling(20, min_periods=20).var() - n_val) / (n_val * (n_val - 1.0))).clip(-0.2, 1.0)
        rho_z = (rho20 - rho20.rolling(252, min_periods=60).mean()) / (rho20.rolling(252, min_periods=60).std() + 1e-6)
        if np.isfinite(rho_z.iloc[-1]):
            jp_corr_z_now = round(float(rho_z.iloc[-1]), 2)
        rho_p3 = (rho_z > 1.2).rolling(3, min_periods=1).min()
        if float(rho_p3.iloc[-1]) > 0.0:
            jp_corr_brake_mult = 0.50

    mats = {"ST25_IBS5d": w25, "TH6_ThemeLag5d": w_th6, "TH5_Top2Theme20": w_th5, "MF8_FlowShare5d": w_mf8, "SE11_Near52w20d": w_se11}
    mult = (w_us_mild if use_us_mild_brake else 1.0) * jp_corr_brake_mult
    net_w: Dict[str, float] = {}
    for en, em in mats.items():
        ew = JP_V3_WEIGHTS[en] * mult
        for tk, val in em.iloc[-1].items():
            if val > 1e-4: net_w[tk] = net_w.get(tk, 0.0) + ew * float(val)

    # 改善案#4: 日本株の翌営業日決算・権利落ちフィルタ (除外分は安全に現金留保)
    pre_cands = [tk for tk, w in sorted(net_w.items(), key=lambda kv: kv[1], reverse=True) if w >= 0.008 and float(C[tk].iloc[-1]) > 0]
    jp_event_excluded = fetch_jp_event_blacklist(pre_cands, window_days=2) if (enable_event_filter and pre_cands) else {}
    for tk in jp_event_excluded:
        net_w.pop(tk, None)

    # 改善案#2: 100株単元のトラッキングエラー (w - w*)^T Σ (w - w*) を最小化する整数ロット貪欲最適化
    cand_tks = [tk for tk, w in sorted(net_w.items(), key=lambda kv: kv[1], reverse=True) if w >= 0.008 and float(C[tk].iloc[-1]) > 0]
    lot_opt_shares: Dict[str, int] = {tk: 0 for tk in cand_tks}
    if cand_tks:
        w_star = np.array([net_w[tk] for tk in cand_tks], dtype=np.float64)
        px_arr = np.array([float(C[tk].iloc[-1]) for tk in cand_tks], dtype=np.float64)
        lot_cost = px_arr * 100.0
        cov_jp = np.nan_to_num(R[cand_tks].iloc[-126:].fillna(0.0).cov().values, nan=0.0) + 1e-6 * np.eye(len(cand_tks))
        w_cur = np.zeros(len(cand_tks), dtype=np.float64)
        rem_cash = float(jp_capital_jpy)
        for _ in range(200):
            cur_te = float((w_cur - w_star) @ cov_jp @ (w_cur - w_star))
            best_i, best_te = -1, cur_te
            for i in range(len(cand_tks)):
                if lot_cost[i] <= rem_cash:
                    dw = lot_cost[i] / max(jp_capital_jpy, 1.0)
                    w_try = w_cur.copy(); w_try[i] += dw
                    te = float((w_try - w_star) @ cov_jp @ (w_try - w_star))
                    if te < best_te - 1e-12:
                        best_te = te; best_i = i
            if best_i < 0:
                break
            w_cur[best_i] += lot_cost[best_i] / max(jp_capital_jpy, 1.0)
            rem_cash -= lot_cost[best_i]
            lot_opt_shares[cand_tks[best_i]] += 100

    orders = []; lot100_filled_jpy = 0.0; lot100_opt_filled_jpy = 0.0; target_tot_jpy = 0.0
    for tk in cand_tks:
        w = net_w[tk]; px = float(C[tk].iloc[-1]); amt = jp_capital_jpy * w
        sh100 = int((amt / px) // 100 * 100)
        sh100_opt = lot_opt_shares[tk]
        sh1 = int(amt // px)
        target_tot_jpy += amt; lot100_filled_jpy += sh100 * px; lot100_opt_filled_jpy += sh100_opt * px
        orders.append({
            "ticker": tk, "last_price": round(px, 1), "weight": round(w, 4), "target_jpy": round(amt),
            "shares_100_naive": sh100, "shares_100_opt": sh100_opt, "shares_1_skabu": sh1,
            "unfillable_100lot_naive": (sh100 == 0),
        })
    lot100_cov = round(lot100_filled_jpy / max(target_tot_jpy, 1.0) * 100.0, 1)
    lot100_opt_cov = round(lot100_opt_filled_jpy / max(target_tot_jpy, 1.0) * 100.0, 1)
    j_flow_heat = round(float(np.clip(50.0 * (n52.iloc[-1] > 0.88).mean() + 50.0 * (cmf5.iloc[-1] > 0.05).mean(), 0.0, 100.0)), 1)

    jp_date_str = str(last_dt.date())
    jp_prices_jpy: Dict[str, float] = {}
    jp_missing_tickers: List[str] = []
    for tk in all_stocks:
        if tk in C.columns and not C[tk].dropna().empty:
            jp_prices_jpy[tk] = round(float(C[tk].dropna().iloc[-1]), 1)
        else:
            jp_missing_tickers.append(tk)

    n52_all = C[all_stocks] / H[all_stocks].rolling(252, min_periods=120).max()
    mom20_all = C[all_stocks].pct_change(20)
    jp_all_scores: List[Dict[str, Any]] = []
    for tk in all_stocks:
        if tk not in jp_prices_jpy:
            continue
        ibs_v = float(ibs[tk].iloc[-1]) if tk in ibs.columns and np.isfinite(ibs[tk].iloc[-1]) else np.nan
        n52_v = float(n52_all[tk].iloc[-1]) if tk in n52_all.columns and np.isfinite(n52_all[tk].iloc[-1]) else np.nan
        m20_v = float(mom20_all[tk].iloc[-1]) if tk in mom20_all.columns and np.isfinite(mom20_all[tk].iloc[-1]) else np.nan
        mf_v = float(mom_f[tk].iloc[-1]) if tk in mom_f.columns and np.isfinite(mom_f[tk].iloc[-1]) else np.nan
        jp_all_scores.append({
            "date": jp_date_str, "ticker": tk, "close": float(jp_prices_jpy[tk]),
            "blend_weight": round(float(net_w.get(tk, 0.0)), 5),
            "w_st25": round(float(w25[tk].iloc[-1]) if tk in w25.columns and np.isfinite(w25[tk].iloc[-1]) else 0.0, 5),
            "w_mf8": round(float(w_mf8[tk].iloc[-1]) if tk in w_mf8.columns and np.isfinite(w_mf8[tk].iloc[-1]) else 0.0, 5),
            "w_th6": round(float(w_th6[tk].iloc[-1]) if tk in w_th6.columns and np.isfinite(w_th6[tk].iloc[-1]) else 0.0, 5),
            "w_th5": round(float(w_th5[tk].iloc[-1]) if tk in w_th5.columns and np.isfinite(w_th5[tk].iloc[-1]) else 0.0, 5),
            "w_se11": round(float(w_se11[tk].iloc[-1]) if tk in w_se11.columns and np.isfinite(w_se11[tk].iloc[-1]) else 0.0, 5),
            "neg_ibs": round(-ibs_v, 4) if np.isfinite(ibs_v) else None,
            "near52w": round(n52_v, 4) if np.isfinite(n52_v) else None,
            "mf8_flow": round(mf_v, 5) if np.isfinite(mf_v) else None,
            "mom_20d": round(m20_v, 5) if np.isfinite(m20_v) else None,
        })

    return {
        "jp_data_date": jp_date_str,
        "jp_issues": jp_issues,
        "n225_close": round(float(C["^N225"].dropna().iloc[-1]), 1),
        "invested_w": round(sum(net_w.values()), 4),
        "cash_w": round(max(0.0, 1.0 - sum(net_w.values())), 4),
        "net_weights": {k: round(v, 4) for k, v in sorted(net_w.items(), key=lambda kv: kv[1], reverse=True) if v >= 0.008},
        "lot100_fill_coverage_pct": lot100_cov,
        "lot100_opt_coverage_pct": lot100_opt_cov,
        "recommend_skabu": bool(lot100_opt_cov < 80.0),
        "jp_event_excluded": jp_event_excluded,
        "jp_exdiv_excluded": jp_event_excluded,
        "jp_corr_z": jp_corr_z_now,
        "jp_corr_brake_active": bool(jp_corr_brake_mult < 1.0),
        "jp_orders": orders,
        "jp_prices_jpy": jp_prices_jpy,
        "jp_missing_tickers": jp_missing_tickers,
        "jp_all_scores": jp_all_scores,
        "jp_price_history": C,
        "j_flow_heat_0_100": j_flow_heat,
        "ohlc_jp": _build_ohlc_snapshot(O, H, L, C, v20, all_stocks, "JPY", V=V, usdjpy=1.0),
        "jp_waterfill_2027_monitor": _compute_waterfill_weights(R[JP30], kappa_bits=1.0),
    }


# ------------------------------------------------------------------------------
# 4.5 Personal Mini-Aladdin OS V3.2 (FHS 504日VaR / 加重N_eff / 2日同期 / 分離上限ガード)
# ------------------------------------------------------------------------------
def run_mini_aladdin_risk_audit(
    gl_res: Dict[str, Any],
    jp_res: Dict[str, Any],
    total_capital_jpy: float,
    max_single_stock_weight: float = 0.15,  # 個別株上限 (#1)
    max_index_etf_weight: float = 0.40,     # 広域指数ETF上限 (#1)
    max_us_eq_group_weight: float = 0.55,   # SPY+QQQ合計上限 (#1)
    max_var99_1d_pct: float = 0.045,
) -> Dict[str, Any]:
    m = gl_res["price_history"]; fx = m["JPY=X"].ffill(limit=3); usdjpy_now = float(fx.iloc[-1])
    ibor_jpy: Dict[str, float] = {}
    usd_exposure_jpy = 0.0
    for olist in (gl_res["us_orders"], gl_res["cta_orders"], gl_res["commod6_orders"], gl_res["hrp13_orders"], jp_res["jp_orders"]):
        for o in olist:
            tk = str(o["ticker"]); amt = float(o["target_jpy"])
            ibor_jpy[tk] = ibor_jpy.get(tk, 0.0) + amt
            if tk != "JPY_CASH" and not tk.endswith(".T"):
                usd_exposure_jpy += amt
    hrp_tot = sum(float(o["target_jpy"]) for o in gl_res["hrp13_orders"])
    # fx_hedge_enabled=False ならヘッジ控除ゼロで VaR と完全一致 (#3)
    hedge_jpy = hrp_tot * float(gl_res["hrp13_usd_hedge_frac"]) if gl_res["fx_hedge_enabled"] else 0.0
    net_usd_exposure_jpy = max(0.0, usd_exposure_jpy - hedge_jpy)
    fx_shock_10jpy_pnl = round(-net_usd_exposure_jpy * (10.0 / max(usdjpy_now, 50.0)))

    # 過去504日 (約2年) の日米2日重複リターンも併用し時差による相関過小評価を補正 (#5)
    r_gl_j = m.multiply(fx, axis=0).pct_change().replace([np.inf, -np.inf], np.nan).fillna(0.0)
    r_jp = jp_res["jp_price_history"].pct_change().replace([np.inf, -np.inf], np.nan).fillna(0.0)
    port_r = pd.Series(0.0, index=r_gl_j.index)
    w_vec_list: List[float] = []; r_cols: List[pd.Series] = []
    for tk, amt in ibor_jpy.items():
        w = amt / max(total_capital_jpy, 1.0)
        if tk == "JPY_CASH" or w <= 1e-4: continue
        if tk in r_gl_j.columns:
            port_r = port_r + w * r_gl_j[tk]; w_vec_list.append(w); r_cols.append(r_gl_j[tk].rename(tk))
        elif tk in r_jp.columns:
            al = r_jp[tk].reindex(r_gl_j.index).fillna(0.0)
            port_r = port_r + w * al; w_vec_list.append(w); r_cols.append(al.rename(tk))
    if hedge_jpy > 0:
        w_h = hedge_jpy / max(total_capital_jpy, 1.0)
        port_r = port_r - w_h * fx.pct_change().fillna(0.0)

    # Filtered Historical Simulation (504日残差 × 現在EWMAボラ) で安定した99% VaR/CVaR (#5)
    pr_win = port_r.iloc[-504:]
    ewma_v = pr_win.ewm(alpha=0.06, min_periods=20).std().clip(lower=1e-4)
    z_hist = (pr_win / ewma_v).dropna().values
    cur_sig = float(ewma_v.iloc[-1])
    fhs_r = z_hist * cur_sig
    q01 = float(np.quantile(fhs_r, 0.01))
    cvar01 = float(fhs_r[fhs_r <= q01].mean()) if (fhs_r <= q01).any() else q01
    ann_vol = float(cur_sig * math.sqrt(252.0))

    # 保有比率加重リスク寄与エントロピー N_eff (2日重複リターン共分散で時差補正 #5)
    n_eff_rc = 1.0
    if len(r_cols) >= 2:
        R_mat = pd.concat(r_cols, axis=1).iloc[-252:]
        R_2d = (1.0 + R_mat).rolling(2).apply(lambda x: x[0] * x[1] - 1.0, raw=True).dropna()
        cov_2d = np.nan_to_num(R_2d.cov().values, nan=0.0) + 1e-8 * np.eye(len(r_cols))
        wv = np.array(w_vec_list, dtype=np.float64)
        tot_v = float(wv @ cov_2d @ wv)
        if tot_v > 1e-12:
            rc = np.maximum(wv * (cov_2d @ wv) / tot_v, 1e-12)
            rc = rc / rc.sum()
            n_eff_rc = float(math.exp(-float(np.sum(rc * np.log(rc)))))

    # 危機リプレイ: 現金100%なら損失0円! 2024年8月暴落は実データ経路で直接リプレイ (#5)
    eq_w = sum(v for k, v in ibor_jpy.items() if k not in ("JPY_CASH", "SHY", "IEF", "TLT", "GLD", "SLV", "DBA")) / max(total_capital_jpy, 1.0)
    bond_w = sum(v for k, v in ibor_jpy.items() if k in ("IEF", "TLT")) / max(total_capital_jpy, 1.0)
    r_24aug = port_r.loc["2024-07-31":"2024-08-06"]
    aug24_actual = float((1.0 + r_24aug).prod() - 1.0) if len(r_24aug) >= 3 else -(0.12 * eq_w)
    crisis_replay = {
        "shock_2020_covid_est_jpy": round(-total_capital_jpy * (0.30 * eq_w)),
        "shock_2022_rate_inflation_est_jpy": round(-total_capital_jpy * (0.18 * eq_w + 0.15 * bond_w)),
        "shock_2024Aug_actual_replay_jpy": round(total_capital_jpy * min(0.0, aug24_actual)),
        "shock_fx_10jpy_stronger_jpy": fx_shock_10jpy_pnl,
    }

    # 発注前セーフティゲート (#1, #7)
    alerts: List[str] = list(gl_res["data_issues"]) + list(jp_res["jp_issues"])
    non_cash = {k: v / max(total_capital_jpy, 1.0) for k, v in ibor_jpy.items() if k != "JPY_CASH"}
    gross_w = sum(non_cash.values())
    us_grp_w = non_cash.get("SPY", 0.0) + non_cash.get("QQQ", 0.0)
    for tk, wv in non_cash.items():
        lim = max_index_etf_weight if tk in BROAD_INDEX_ETFS else max_single_stock_weight
        if wv > lim:
            alerts.append(f"CONCENTRATION: {tk} {wv*100:.1f}% > {lim*100:.0f}%")
    if us_grp_w > max_us_eq_group_weight:
        alerts.append(f"US_GROUP_CAP: SPY+QQQ {us_grp_w*100:.1f}% > {max_us_eq_group_weight*100:.0f}%")
    if gross_w > 1.05:
        alerts.append(f"LEVERAGE: gross {gross_w:.2f}x > 1.05x")
    if abs(q01) > max_var99_1d_pct:
        alerts.append(f"TAIL_VAR: 1d 99% FHS-VaR {q01*100:.2f}% exceeds -{max_var99_1d_pct*100:.1f}%")
    if not np.isfinite(usdjpy_now) or usdjpy_now <= 50.0:
        alerts.append("DATA_CORRUPT: invalid USDJPY")

    max_tk, max_w = max(non_cash.items(), key=lambda kv: kv[1]) if non_cash else ("NONE", 0.0)
    return {
        "total_capital_jpy": round(total_capital_jpy),
        "gross_invested_ratio": round(gross_w, 4),
        "us_eq_group_ratio": round(us_grp_w, 4),
        "ann_vol_ewma": round(ann_vol, 4),
        "var99_1d_fhs_pct": round(q01, 4),
        "var99_1d_fhs_jpy": round(total_capital_jpy * q01),
        "cvar99_1d_fhs_jpy": round(total_capital_jpy * cvar01),
        "effective_bets_rc_entropy": round(n_eff_rc, 2),
        "net_usd_exposure_jpy": round(net_usd_exposure_jpy),
        "crisis_replay": crisis_replay,
        "max_single_ticker": {"ticker": max_tk, "weight": round(max_w, 4)},
        "pre_trade_guard": {"halt_orders": len(alerts) > 0, "alerts": alerts},
    }


def check_strategy_health_edet(
    live_daily_returns: List[float],
    expected_ann_sr: float = 0.80,
    expected_ann_vol: float = 0.12,
    alpha_arl: float = 0.0005,
) -> Dict[str, Any]:
    """Tier 3 SF-EDET-KELLY v2.0 非侵襲劣化監視 (#8: 帰無仮説を期待エッジ下限 mu0 へ設定し SR->0 劣化を検知)。"""
    mu0_daily = 0.5 * (expected_ann_sr * expected_ann_vol) / 252.0  # 期待エッジの半分を割る持続劣化を検知!
    cg = np.array([0.05, 0.1, 0.2, 0.4, 0.8, 1.2]); lg = np.clip(0.4 * cg / 0.50, 1e-4, 1.8)
    w0 = np.ones(len(cg)) / len(cg); log_R = np.full(len(cg), -np.inf); s2 = (expected_ann_vol ** 2) / 252.0; Rt = 0.0
    for r_t in live_daily_returns:
        e_sign = np.clip(1.0 + lg * ((1.0 if r_t < mu0_daily else 0.0) - 0.50), 1e-12, None)
        z = (mu0_daily - r_t) / math.sqrt(max(s2, 1e-10))
        e_sn = np.exp(np.clip(cg * z - 0.5 * (cg ** 2) * (z ** 2), -50.0, 50.0))
        log_R = np.logaddexp(0.0, log_R) + np.log(np.clip(0.5 * e_sign + 0.5 * e_sn, 1e-15, None))
        Rt = float(np.exp(min(float(logsumexp(log_R + np.log(w0))), 500.0)))
        s2 = 0.94 * s2 + 0.06 * ((r_t - mu0_daily) ** 2)
    B = 1.0 / alpha_arl
    return {
        "mu0_daily_bps": round(mu0_daily * 10000.0, 2),
        "R_t": round(Rt, 2),
        "stop_threshold": round(B, 1),
        "status": "DECAY_ALERT" if Rt >= B else ("WATCH" if Rt >= 0.3 * B else "HEALTHY"),
    }


def compute_d4_fx_hedge(m: pd.DataFrame) -> Dict[str, Any]:
    """Phase XXXI 勝者 D4: 低金利 (^IRX < 2.0%) ＆ 円高トレンド (UUP/FXY < SMA200) 5日持続時のみ動的為替ヘッジ発動。"""
    if "^IRX" not in m.columns or len(m) < 205:
        return {"active": False, "irx_pct": None, "ratio_below_ma200": False, "streak_days": 0}
    irx_s = m["^IRX"].clip(0.0, 15.0).ffill()
    if "UUP" in m.columns and "FXY" in m.columns and m["UUP"].notna().mean() > 0.80 and m["FXY"].notna().mean() > 0.80:
        ratio = (m["UUP"] / m["FXY"].clip(lower=1e-6)).ffill()
        src = "UUP/FXY"
    elif "JPY=X" in m.columns:
        ratio = m["JPY=X"].ffill()
        src = "JPY=X_fallback"
    else:
        return {"active": False, "irx_pct": round(float(irx_s.iloc[-1]), 2), "ratio_below_ma200": False, "streak_days": 0}
    ma200 = ratio.rolling(200, min_periods=120).mean()
    cond = (ratio < ma200) & (irx_s < 2.0)
    active_s = cond.rolling(5, min_periods=5).min().fillna(0.0)
    streak = 0
    for v in reversed(cond.tail(20).fillna(False).values):
        if bool(v):
            streak += 1
        else:
            break
    return {
        "active": bool(active_s.iloc[-1] > 0.0),
        "source": src,
        "irx_pct": round(float(irx_s.iloc[-1]), 2) if np.isfinite(irx_s.iloc[-1]) else None,
        "ratio_below_ma200": bool((ratio.iloc[-1] < ma200.iloc[-1])) if np.isfinite(ma200.iloc[-1]) else False,
        "streak_days": streak,
    }


def compute_a4_mot_governor(gl_px: pd.DataFrame, jp_px: pd.DataFrame) -> Dict[str, Any]:
    """Phase XXXV 勝者 A4: 相関崩壊×高ボラガバナー (2大柱60d相関>0.55 & 20dボラ>28% 3日持続 -> 0.70x DB0.10, 残30% CTA退避)。"""
    if "SPY" not in gl_px.columns or "JPY=X" not in gl_px.columns or len(gl_px) < 70:
        return {"active": False, "mult": 1.0, "corr60": 0.0, "port_vol20_pct": 0.0}
    fx = gl_px["JPY=X"].ffill(limit=3)
    r_spy = (gl_px["SPY"] * fx).pct_change().fillna(0.0)
    r_qqq = (gl_px["QQQ"] * fx).pct_change().fillna(0.0) if "QQQ" in gl_px.columns else r_spy
    r_p1 = 0.60 * r_spy + 0.40 * r_qqq
    if "^N225" in jp_px.columns and jp_px["^N225"].notna().sum() >= 60:
        r_p2 = jp_px["^N225"].pct_change().reindex(gl_px.index).fillna(0.0)
    elif "GLD" in gl_px.columns:
        r_p2 = (gl_px["GLD"] * fx).pct_change().fillna(0.0)
    else:
        return {"active": False, "mult": 1.0, "corr60": 0.0, "port_vol20_pct": 0.0}
    corr60 = r_p1.rolling(60, min_periods=30).corr(r_p2).fillna(0.0)
    pvol20 = (0.50 * r_p1 + 0.50 * r_p2).rolling(20, min_periods=10).std() * np.sqrt(252.0)
    cond3 = ((corr60 > 0.55) & (pvol20 > 0.28)).rolling(3, min_periods=3).min().fillna(0.0)
    g_raw = pd.Series(np.where(cond3 > 0.0, 0.70, 1.00), index=gl_px.index)
    g_db = _deadband(g_raw, band=0.10)
    mult = float(g_db.iloc[-1])
    c_now = float(corr60.iloc[-1]) if np.isfinite(corr60.iloc[-1]) else 0.0
    v_now = float(pvol20.iloc[-1]) if np.isfinite(pvol20.iloc[-1]) else 0.0
    return {
        "active": bool(mult < 0.99),
        "mult": round(mult, 2),
        "corr60": round(c_now, 3),
        "port_vol20_pct": round(v_now * 100.0, 1),
    }


def _scale_orders_with_cta(
    orders: List[Dict[str, Any]],
    mult: float,
    sleeve_cap_jpy: float,
    cta_w: Dict[str, float],
) -> List[Dict[str, Any]]:
    """A4 MOT外殻発動時(0.70x)に、対象注文を縮小し解放枠(0.30x)をCTA_NE6へ退避する。"""
    if mult >= 0.999 or not orders:
        return orders
    w_map: Dict[str, float] = {}
    for o in orders:
        tk = str(o["ticker"])
        w_map[tk] = w_map.get(tk, 0.0) + float(o.get("weight", 0.0)) * mult
    freed = max(0.0, 1.0 - mult)
    rec = 0.0
    for tk, cv in cta_w.items():
        add = freed * float(cv)
        if add >= 0.005:
            w_map[tk] = w_map.get(tk, 0.0) + add
            rec += add
    if max(0.0, freed - rec) >= 0.005:
        w_map["JPY_CASH"] = w_map.get("JPY_CASH", 0.0) + max(0.0, freed - rec)
    return [
        {"ticker": tk, "weight": round(wv, 4), "target_jpy": round(sleeve_cap_jpy * wv)}
        for tk, wv in sorted(w_map.items(), key=lambda kv: kv[1], reverse=True)
        if wv >= 0.005
    ]


# ------------------------------------------------------------------------------
# 5. 自動売買システム向け 統一エントリポイント ＆ 追記専用約定ロガー
# ------------------------------------------------------------------------------
def get_v3_target_portfolio(
    us_capital_jpy: float = 3_500_000,
    real_asset_capital_jpy: float = 1_500_000,
    hrp_capital_jpy: float = 2_000_000,
    jp_capital_jpy: float = 3_000_000,
    real_asset_mode: str = "COMMOD6",
    fx_hedge_enabled: bool = False,
    r04_recycle_to_cta: bool = True,
    smart_lev_us: bool = False,
    enable_overnight_flow: bool = True,
    enable_jp_corr_brake: bool = True,
    use_jp_us_mild_brake: bool = False,
    enable_jp_event_filter: bool = True,
    enable_stooq_crosscheck: bool = True,
    enable_d4_fx_hedge: bool = True,
    enable_a4_mot_governor: bool = True,
    save_files: bool = True,
    # Crossandra 後方互換引数 (並列ボット評価用)
    cta_capital_jpy: Optional[float] = None,
    commod6_capital_jpy: Optional[float] = None,
    hrp14_capital_jpy: Optional[float] = None,
    enable_exdiv_filter: Optional[bool] = None,
) -> Dict[str, Any]:
    now_jst = datetime.now(JST).strftime("%Y-%m-%d %H:%M:%S JST")
    eff_hrp_cap = float(hrp14_capital_jpy) if hrp14_capital_jpy is not None else float(hrp_capital_jpy)
    eff_event_filter = bool(enable_exdiv_filter) if enable_exdiv_filter is not None else bool(enable_jp_event_filter)
    gl = compute_global_v3_targets(
        us_capital_jpy, real_asset_capital_jpy, eff_hrp_cap,
        real_asset_mode=real_asset_mode, fx_hedge_enabled=fx_hedge_enabled,
        r04_recycle_to_cta=r04_recycle_to_cta, smart_lev_us=smart_lev_us,
        enable_overnight_flow=enable_overnight_flow,
        cta_capital_jpy=cta_capital_jpy, commod6_capital_jpy=commod6_capital_jpy,
    )
    jp = compute_jp_v3_targets(
        jp_capital_jpy, w_us_mild=gl["r04"]["w_r04_jp_mild"],
        use_us_mild_brake=use_jp_us_mild_brake,
        enable_event_filter=eff_event_filter,
        enable_jp_corr_brake=enable_jp_corr_brake,
    )
    # Phase XXXI D4 (低金利＆円高限定動的為替ヘッジ) ＆ Phase XXXV A4 (MOT外殻相関崩壊ガバナー)
    d4_state = compute_d4_fx_hedge(gl["price_history"]) if enable_d4_fx_hedge else {"active": False, "irx_pct": None, "ratio_below_ma200": False, "streak_days": 0}
    a4_mot = compute_a4_mot_governor(gl["price_history"], jp["jp_price_history"]) if enable_a4_mot_governor else {"active": False, "mult": 1.0, "corr60": 0.0, "port_vol20_pct": 0.0}
    cta_ne6_w_now = _compute_cta_ne6_vt12_weights(gl["price_history"])
    us_orders_eff = _scale_orders_with_cta(gl["us_orders"], a4_mot["mult"], us_capital_jpy, cta_ne6_w_now) if a4_mot["active"] else gl["us_orders"]
    us_r04_cta_eff = _scale_orders_with_cta(gl["us_r04_cta_orders"], a4_mot["mult"], us_capital_jpy, cta_ne6_w_now) if a4_mot["active"] else gl["us_r04_cta_orders"]
    jp_net_w_eff = {k: round(v * a4_mot["mult"], 4) for k, v in jp["net_weights"].items()} if a4_mot["active"] else jp["net_weights"]
    jp_orders_eff = [
        {**o, "weight": round(float(o["weight"]) * a4_mot["mult"], 4), "target_jpy": round(float(o["target_jpy"]) * a4_mot["mult"])}
        for o in jp["jp_orders"]
    ] if a4_mot["active"] else jp["jp_orders"]

    # 改善案#14: Stooq 二重データ照合 (>3%乖離のみ data_issues に追加して安全停止)
    stooq_report: Dict[str, Any] = {}
    if enable_stooq_crosscheck:
        spy_px = float(gl["price_history"]["SPY"].dropna().iloc[-1]) if "SPY" in gl["price_history"].columns else None
        stooq_report, stq_alerts = cross_check_stooq_prices({"SPY": spy_px, "JPY=X": gl["usdjpy"], "^N225": jp["n225_close"]})
        gl["data_issues"].extend(stq_alerts)

    ra_tot = (
        (float(cta_capital_jpy) if cta_capital_jpy is not None else 0.0)
        + (float(commod6_capital_jpy) if commod6_capital_jpy is not None else 0.0)
    ) if (cta_capital_jpy is not None or commod6_capital_jpy is not None) else float(real_asset_capital_jpy)
    total_cap = float(us_capital_jpy) + ra_tot + eff_hrp_cap + float(jp_capital_jpy)
    aladdin = run_mini_aladdin_risk_audit(gl, jp, total_capital_jpy=total_cap)
    halted = aladdin["pre_trade_guard"]["halt_orders"]

    d4_hedge_order = (
        {"pair": "USD/JPY", "side": "SELL", "notional_jpy": round(float(aladdin["net_usd_exposure_jpy"])), "reason": "D4_LOW_RATE_YEN_STRENGTH"}
        if (not halted and d4_state.get("active") and float(aladdin.get("net_usd_exposure_jpy", 0.0)) >= 100_000.0)
        else None
    )

    # halt_orders=True の場合は executable_orders を空配列にして誤発注を物理ブロック (#1)
    active_orders = {
        "us_orders": [] if halted else us_orders_eff,
        "us_r04_cta_orders": [] if halted else us_r04_cta_eff,
        "cta_orders": [] if halted else gl["cta_orders"],
        "commod6_orders": [] if halted else gl["commod6_orders"],
        "hrp13_orders": [] if halted else gl["hrp13_orders"],
        "hrp14_orders": [] if halted else gl["hrp13_orders"],
        "jp_orders": [] if halted else jp_orders_eff,
        "fx_hedge_order": None if halted else (d4_hedge_order or gl["fx_hedge_order"]),
    }

    engine_sha = hashlib.sha256(Path(__file__).read_bytes()).hexdigest()[:12] if Path(__file__).exists() else "unknown"
    payload: Dict[str, Any] = {
        "version": "V3.7-MiniAladdin-D4-MOT",
        "engine_sha256": engine_sha,
        "timestamp_jst": now_jst,
        "halted": halted,
        "real_asset_mode": real_asset_mode,
        "fx_hedge_enabled": fx_hedge_enabled,
        "r04_recycle_to_cta": r04_recycle_to_cta,
        "smart_lev_us": smart_lev_us,
        "smart_lev_active": gl["smart_lev_active"],
        "overnight_flow_20d_pct": gl["overnight_flow_20d_pct"],
        "overnight_flow_gate": gl["overnight_flow_gate"],
        "jp_corr_z": jp["jp_corr_z"],
        "jp_corr_brake_active": jp["jp_corr_brake_active"],
        "nisa_v35_n4_weights": gl["nisa_v35_n4_weights"],
        "target30_pareto_recipe": {
            "core_v35_smartlev_ratio": 0.50,
            "satellite_v32_hawkes_ratio": 0.50,
            "separate_fx_crossandra_mult": 0.50,
            "note": "Phase XXII A2c本命(追証ゼロ): SmartLev-V3.5コア50%(日本株5本柱+X1) + V3.2サテ50% + 口座分離FX 0.5x -> 年利30%水準",
        },
        "us_data_date": gl["data_date"],
        "jp_data_date": jp["jp_data_date"],
        "usdjpy": gl["usdjpy"],
        "n225_close": jp["n225_close"],
        "r04_state": gl["r04"],
        "fx_g10_carry_on": gl["fx_g10_carry_on"],
        "jp_lot100_coverage_pct": jp["lot100_fill_coverage_pct"],
        "jp_lot100_opt_coverage_pct": jp["lot100_opt_coverage_pct"],
        "jp_recommend_skabu": jp["recommend_skabu"],
        "jp_event_excluded": jp["jp_event_excluded"],
        "stooq_crosscheck": stooq_report,
        **active_orders,
        "hrp14_usd_hedge_frac": gl["hrp13_usd_hedge_frac"],
        "exec_signals": gl.get("exec_signals", {}),
        "jp_net_weights": {} if halted else jp_net_w_eff,
        "d4_fx_hedge_state": d4_state,
        "a4_mot_governor": a4_mot,
        "jp_exdiv_excluded": jp["jp_event_excluded"],
        "us_missing_tickers": gl.get("us_missing_tickers", []),
        "jp_missing_tickers": jp.get("jp_missing_tickers", []),
        "extra_prices_usd": gl.get("extra_prices_usd", {}),
        "jp_prices_jpy": jp.get("jp_prices_jpy", {}),
        "ohlc_snapshot": {**gl.get("ohlc_us", {}), **jp.get("ohlc_jp", {})},
        "proprietary_indicators": {**gl["proprietary_indicators"], "J_Flow_Heat_0_100": jp["j_flow_heat_0_100"]},
        "aladdin_risk": aladdin,
        "monitors_2027": {**gl["monitors_2027"], "jp_waterfill_top": dict(list(jp["jp_waterfill_2027_monitor"].items())[:5])},
    }
    payload["invariant_check"] = run_invariant_self_test(payload, total_capital_jpy=total_cap)

    if save_files:
        scores_rows = jp.get("jp_all_scores") or []
        if scores_rows and (ROOT_DIR / "data").exists():
            try:
                v3_scores_csv = ROOT_DIR / "data" / "v3_jp5_scores_log.csv"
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
        save_payload = {k: v for k, v in payload.items() if k not in ("extra_prices_usd", "jp_prices_jpy", "ohlc_snapshot")}
        _atomic_write_json(out_dir / "latest_v3_signals.json", save_payload)
        _append_jsonl(out_dir / "signal_history_v3.jsonl", save_payload)
        # 改善案#5: 再現検証用の入力価格スナップショット保存 (Parquet優先・無ければCSV)
        snap_dir = out_dir / "snapshots"
        snap_dir.mkdir(parents=True, exist_ok=True)
        tag = gl["data_date"]
        for nm, df_snap in (("us", gl["price_history"].iloc[-260:]), ("jp", jp["jp_price_history"].iloc[-260:])):
            try:
                df_snap.to_parquet(snap_dir / f"snap_{nm}_{tag}.parquet")
            except Exception:
                df_snap.to_csv(snap_dir / f"snap_{nm}_{tag}.csv")
        _append_csv_row(out_dir / "signal_history_v3.csv", {
            "version": "V3.6",
            "engine_sha256": engine_sha,
            "timestamp_jst": now_jst,
            "halted": halted,
            "us_data_date": gl["data_date"],
            "jp_data_date": jp["jp_data_date"],
            "usdjpy": gl["usdjpy"],
            "n225_close": jp["n225_close"],
            "w_r04_us": gl["r04"]["w_r04_us"],
            "gci": gl["proprietary_indicators"]["GCI_crisis_0_100"],
            "cads": gl["proprietary_indicators"]["CADS_divergence_pct"],
            "j_flow_heat": jp["j_flow_heat_0_100"],
            "var99_1d_jpy": aladdin["var99_1d_fhs_jpy"],
            "n_eff_rc": aladdin["effective_bets_rc_entropy"],
            "jp_lot100_opt_cov_pct": jp["lot100_opt_coverage_pct"],
        })
        print(f"[V3.6 安全保存完了] JSON -> {out_dir / 'latest_v3_signals.json'} | スナップショット/JSONL/CSV 保存済")

    return payload


def generate_weekly_attribution_report(lookback_days: int = 7) -> Dict[str, Any]:
    """改善案#6: ライブ vs バックテスト乖離の週次要因分解 (スリッページ・端数・データ異常・スナップショット)。"""
    out_dir = resolve_live_v3_dir()
    cutoff = datetime.now(JST) - timedelta(days=lookback_days)
    rep: Dict[str, Any] = {"lookback_days": lookback_days, "generated_jst": datetime.now(JST).strftime("%Y-%m-%d %H:%M:%S JST")}

    # (a) 約定ログからのスリッページ・執行コスト分解
    fill_csv = out_dir / "live_trade_fills_v3.csv"
    if fill_csv.exists() and fill_csv.stat().st_size > 0:
        df_f = pd.read_csv(fill_csv)
        dt_f = pd.to_datetime(df_f["timestamp_jst"].astype(str).str.replace(" JST", "", regex=False), errors="coerce")
        df_f = df_f.loc[dt_f >= cutoff.replace(tzinfo=None)]
        if len(df_f):
            sign = np.where(df_f["side"].astype(str).str.upper() == "BUY", 1.0, -1.0)
            slip_jpy = sign * (df_f["fill_price"] - df_f["expected_price"]) * df_f["qty"]
            by_sleeve = {}
            for slv, g in df_f.groupby("sleeve"):
                by_sleeve[str(slv)] = {
                    "trades": int(len(g)),
                    "mean_slip_bps": round(float(g["slippage_bps"].mean()), 2),
                    "worst_slip_bps": round(float(g["slippage_bps"].max()), 2),
                }
            rep["execution_slippage"] = {
                "total_trades": int(len(df_f)),
                "mean_slip_bps": round(float(df_f["slippage_bps"].mean()), 2),
                "median_slip_bps": round(float(df_f["slippage_bps"].median()), 2),
                "total_slip_cost_jpy": round(float(slip_jpy.sum())),
                "by_sleeve": by_sleeve,
            }
        else:
            rep["execution_slippage"] = {"total_trades": 0, "note": "直近期間に約定ログなし"}
    else:
        rep["execution_slippage"] = {"total_trades": 0, "note": "live_trade_fills_v3.csv 未作成"}

    # (b) スキーマ変更に完全耐性を持つ JSONL 履歴から HALT回数・単元丸め充足率・イベント除外件数を集計
    sig_jsonl = out_dir / "signal_history_v3.jsonl"
    if sig_jsonl.exists() and sig_jsonl.stat().st_size > 0:
        recs: List[Dict[str, Any]] = []
        with sig_jsonl.open("r", encoding="utf-8") as f:
            for line in f:
                line = line.strip()
                if not line:
                    continue
                try:
                    recs.append(json.loads(line))
                except Exception:
                    continue
        recent = recs[-lookback_days:]
        opt_covs = [float(r["jp_lot100_opt_coverage_pct"]) for r in recent if r.get("jp_lot100_opt_coverage_pct") is not None]
        rep["signal_quality"] = {
            "runs": len(recent),
            "halt_count": sum(1 for r in recent if r.get("halted")),
            "avg_jp_lot100_opt_cov_pct": round(float(np.mean(opt_covs)), 1) if opt_covs else None,
            "event_excluded_total": sum(len(r.get("jp_event_excluded") or {}) for r in recent),
        }
    snap_dir = out_dir / "snapshots"
    rep["snapshot_files_saved"] = len(list(snap_dir.glob("snap_*"))) if snap_dir.exists() else 0
    return _sanitize_json(rep)


def identify_x1_winhold_tickers(
    current_avg_cost: Dict[str, float],
    latest_close: Dict[str, float],
    latest_ma20: Dict[str, float],
    min_unrealized_gain: float = 0.02,
) -> set:
    """V3.5 X1_WinHold_MA20: 含み益 > +2% かつ C_{t-1} > MA20_{t-1} の銘柄を利確繰延対象として抽出。"""
    winners = set()
    for tk, cost in current_avg_cost.items():
        px = float(latest_close.get(tk, 0.0))
        m20 = float(latest_ma20.get(tk, 0.0))
        if cost > 0 and px > 0 and m20 > 0 and (px / cost - 1.0) > min_unrealized_gain and px > m20:
            winners.add(str(tk))
    return winners


def compute_rebalance_diff(
    target_orders: List[Dict[str, Any]],
    current_positions_jpy: Dict[str, float],
    sleeve_capital_jpy: float,
    abs_band: float = 0.02,
    rel_band: float = 0.25,
    min_trade_jpy: float = 10_000.0,
    winner_hold_tickers: Optional[set] = None,
) -> List[Dict[str, Any]]:
    """改善案#3 + V3.5 X1_WinHold_MA20: ノートレードバンド差分発注エンジン (含み益+2%超&MA20上は売りDB3倍繰延)。"""
    tgt_map = {str(o["ticker"]): float(o["target_jpy"]) for o in target_orders if str(o["ticker"]) != "JPY_CASH"}
    all_tks = sorted(set(tgt_map) | {k for k, v in current_positions_jpy.items() if k != "JPY_CASH" and abs(v) > 1.0})
    winners = winner_hold_tickers or set()
    trades: List[Dict[str, Any]] = []
    for tk in all_tks:
        cur = float(current_positions_jpy.get(tk, 0.0))
        tgt = float(tgt_map.get(tk, 0.0))
        diff = tgt - cur
        abs_w_diff = abs(diff) / max(sleeve_capital_jpy, 1.0)
        rel_diff = abs(diff) / max(cur, tgt, 1.0)
        if abs(diff) < min_trade_jpy:
            continue
        eff_abs_band = abs_band * 3.0 if (diff < 0 and tk in winners) else abs_band
        eff_rel_band = rel_band * 3.0 if (diff < 0 and tk in winners) else rel_band
        if tgt > 0 and cur > 0 and abs_w_diff < eff_abs_band and rel_diff < eff_rel_band:
            continue
        if diff < 0 and tk in winners and tgt == 0.0 and abs_w_diff < eff_abs_band * 1.5:
            continue
        trades.append({
            "ticker": tk, "side": "BUY" if diff > 0 else "SELL",
            "delta_jpy": round(abs(diff)), "current_jpy": round(cur), "target_jpy": round(tgt),
            "x1_winhold_applied": bool(diff < 0 and tk in winners),
        })
    return trades


def run_invariant_self_test(payload: Dict[str, Any], total_capital_jpy: float) -> Dict[str, Any]:
    """改善案#12: 出力JSONの不変条件テスト (NaN禁止・重複禁止・資本超過禁止・HALT契約)。"""
    errs: List[str] = []
    try:
        json.dumps(_sanitize_json(payload), allow_nan=False)
    except Exception as ex:
        errs.append(f"JSON_INVALID: {ex}")
    tot_jpy = 0.0
    for key in ("us_orders", "cta_orders", "commod6_orders", "hrp13_orders", "jp_orders"):
        lst = payload.get(key, [])
        if payload.get("halted") and len(lst) > 0:
            errs.append(f"HALT_VIOLATION: {key} not empty when halted=True")
        seen = set()
        for o in lst:
            tk = str(o.get("ticker", ""))
            if tk in seen:
                errs.append(f"DUPLICATE_TICKER: {key}:{tk}")
            seen.add(tk)
            tot_jpy += float(o.get("target_jpy", 0.0))
    if not payload.get("halted") and tot_jpy > total_capital_jpy * 1.02:
        errs.append(f"CAPITAL_EXCEEDED: {tot_jpy:.0f} > {total_capital_jpy:.0f}")
    return {"passed": len(errs) == 0, "errors": errs}


def send_webhook_alert(webhook_url: str, payload: Dict[str, Any]) -> bool:
    """改善案#13: Discord / Slack 互換Webhook通知 (毎日の生存確認 + HALT/GCI警戒通知)。"""
    al = payload["aladdin_risk"]; pi = payload["proprietary_indicators"]
    status = "🚨 HALTED" if payload["halted"] else ("⚠️ GCI ALERT" if pi["GCI_crisis_0_100"] >= 65 else "✅ OK")
    msg = (
        f"[StockML {payload['version']}] {status} ({payload['timestamp_jst']})\n"
        f"US={payload['us_data_date']} JP={payload['jp_data_date']} | R04={payload['r04_state']['w_r04_us']:.2f} | "
        f"GCI={pi['GCI_crisis_0_100']} ({pi['GCI_regime']}) | CADS={pi['CADS_divergence_pct']:+.2f}% | "
        f"VaR99={al['var99_1d_fhs_jpy']:+,}円 | Alerts={al['pre_trade_guard']['alerts']}"
    )
    body = json.dumps({"content": msg, "text": msg}).encode("utf-8")
    req = urllib.request.Request(webhook_url, data=body, headers={"Content-Type": "application/json", "User-Agent": "StockML-V3.3"})
    try:
        with urllib.request.urlopen(req, timeout=10) as resp:
            return 200 <= resp.status < 300
    except Exception:
        return False


def log_execution_fill(
    ticker: str,
    side: str,
    qty: float,
    fill_price: float,
    expected_price: float,
    sleeve: str = "JP_V3",
    note: str = "",
) -> Path:
    """追記専用(Append-Only) リアルタイム約定 ＆ スリッページ(bps)ロガー (#9)。"""
    fill_csv = resolve_live_v3_dir() / "live_trade_fills_v3.csv"
    sign = 1.0 if side.upper() == "BUY" else -1.0
    slip_bps = sign * (fill_price - expected_price) / max(expected_price, 1e-8) * 10000.0
    _append_csv_row(fill_csv, {
        "timestamp_jst": datetime.now(JST).strftime("%Y-%m-%d %H:%M:%S JST"),
        "sleeve": sleeve,
        "ticker": ticker,
        "side": side.upper(),
        "qty": qty,
        "expected_price": expected_price,
        "fill_price": fill_price,
        "slippage_bps": round(slip_bps, 2),
        "note": note,
    })
    return fill_csv


if __name__ == "__main__":
    ap = argparse.ArgumentParser(description="StockML V3.6 Mini-Aladdin Auto-Trade Engine")
    ap.add_argument("--dry-run", action="store_true", help="保存せず発注票・リスク監査のみ標準出力")
    ap.add_argument("--mode", default="COMMOD6", choices=["COMMOD6", "CTA", "SPLIT_50_50"])
    ap.add_argument("--smart-lev-us", action="store_true", help="Phase XXII A2c: 平時(w_r04>=0.95)のみ追証ゼロUPRO/TQQQ置換")
    ap.add_argument("--webhook-url", default="", help="Discord/Slack Webhook URL")
    ap.add_argument("--weekly-report", action="store_true", help="週次ライブvs理論乖離レポートを表示")
    args = ap.parse_args()

    sig = get_v3_target_portfolio(real_asset_mode=args.mode, smart_lev_us=args.smart_lev_us, save_files=not args.dry_run)
    al = sig["aladdin_risk"]; pi = sig["proprietary_indicators"]
    print(f"=== StockML {sig['version']} ({sig['timestamp_jst']}) | HALTED={sig['halted']} | INVARIANT={sig['invariant_check']['passed']} ===")
    print(f"  [独自指標] GCI:{pi['GCI_crisis_0_100']}/100 ({pi['GCI_regime']}) | CADS:{pi['CADS_divergence_pct']:+.2f}% | J-Flow:{pi['J_Flow_Heat_0_100']}/100")
    print(f"  [Mini-Aladdin] EWMA-Vol:{al['ann_vol_ewma']*100:.1f}% | 1d 99% FHS-VaR:{al['var99_1d_fhs_jpy']:+,}円 | 加重N_eff:{al['effective_bets_rc_entropy']} | 2024Aug実リプレイ:{al['crisis_replay']['shock_2024Aug_actual_replay_jpy']:+,}円")
    print(f"  [JP単元/イベント] 単純100株:{sig['jp_lot100_coverage_pct']}% -> 貪欲最適化:{sig['jp_lot100_opt_coverage_pct']}% | 決算/権利落ち除外:{sig['jp_event_excluded']}")
    print(f"  [Stooq二重照合] {sig['stooq_crosscheck']}")
    print(f"  [Pre-Trade Guard] alerts={al['pre_trade_guard']['alerts']}")
    if args.weekly_report:
        print("  [週次乖離レポート]", json.dumps(generate_weekly_attribution_report(7), ensure_ascii=False))
    if args.webhook_url:
        print(f"  [Webhook通知] sent={send_webhook_alert(args.webhook_url, sig)}")
