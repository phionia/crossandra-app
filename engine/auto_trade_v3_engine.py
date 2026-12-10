# ==============================================================================
# StockML V3.4-Hybrid 自動売買・Mini-Aladdin統合リスクOS (auto_trade_v3_engine.py)
#   2026-12-10 6年実データA/B検証 勝者のみ昇格版 (ゼロリーク・切断誤差0.00・厳格因果 shift(1))
#     1) 米国株最適枠 : R-04(L=3, λJ=2.5, floor=0.35, DB=0.08) + 退避キャッシュ→CTA_NE6自動循環 (SR 1.37)
#     2) 日本株5本柱  : ST25 22.5% / TH6 22.5% / TH5 15% / MF8 15% / SE11 25% + ★D1 実配当権利落ち2日前除外 (SR 1.39->1.46)
#                       + 100株共分散TE最小化参考株数 (自動売買はS株1株維持) + 全50銘柄毎日生スコアログ (ライブRankIC用)
#     3) 実物資産枠   : ★V3.4 COMMOD6 (GLD/SLV/CPER/DBA/USO/GDX: HRP50%+SE11 50% / 6年CAGR 25.3%, SR 1.35)
#     4) マクロ分散   : ★V3.4 HRP13 (無レバ13本合成→全体一括年率10%上限1.0x VT・無ヘッジ統一・現物ETF100%実行可能 / CAGR 12.8%)
#     5) 統合マスター : ★E3ハイブリッド (US R04->CTA 35% + JP5 30% + HRP13 20% + COMMOD6 15% / 6年CAGR 22.59%, SR 1.80, DSR 95.7%)
#     6) 防御インフラ : Stooq二重データ照合(日付一致チェック修正版) / Mini-Aladdin(504日FHS VaR・2日同期加重N_eff・2024Aug実リプレイ)
#                       / 独自監視(GCI・CADS・J-Flow) / 不変条件セルフテスト / NaN排除アトミックJSON
# ==============================================================================
from __future__ import annotations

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


def _sanitize_json(obj: Any) -> Any:
    """NaN/Inf を厳格に None へ変換し、不正JSON出力を構造的に防止する。"""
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


# ------------------------------------------------------------------------------
# 1. ユニバース定義 (JP30 + 6テーマ / グローバルETF + COMMOD6)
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
    "GLD", "SLV", "CPER", "DBA", "GDX", "DBC", "USO", "TLT", "IEF", "SHY",
    "EFA", "EEM", "EWJ", "EWH", "VNQ", "DVY", "BRK-B", "IWM",
    "XLK", "XLF", "XLE", "XLV", "XLI", "XLP", "XLU",
]

COMMOD6_TICKERS: List[str] = ["GLD", "SLV", "CPER", "DBA", "USO", "GDX"]

BROAD_INDEX_ETFS = {
    "SPY", "QQQ", "EFA", "EEM", "EWJ", "EWH",
    "GLD", "SLV", "CPER", "DBA", "USO", "DBC", "GDX",
    "TLT", "IEF", "SHY", "HYG", "LQD", "VNQ", "DVY", "IWM",
    "XLK", "XLF", "XLE", "XLV", "XLI", "XLP", "XLU",
}


# ------------------------------------------------------------------------------
# 2. コア数理 ＆ データ監査モジュール (R-04 / HRP / Sheaf / Waterfill / FRED / Stooq / ExDiv)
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
    """FRED取得。失敗時は (NaN Series, False) を返して明示する。"""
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


def cross_check_stooq_prices(
    yf_latest: Dict[str, Optional[float]],
    yf_dates: Dict[str, str],
    max_diff_pct: float = 0.03,
) -> Tuple[Dict[str, Any], List[str]]:
    """
    Stooq 二重データ照合 (日付一致バグ修正版):
      - SPY / JPY=X / ^N225 を Stooq と突合
      - Yahoo側とStooq側の日付差が2日超 (祝日ズレ等) の場合は誤HALTを防ぎ DATE_SKEW_SKIP 扱い
      - 同一/近接営業日で >3% 乖離したときのみハード警告を発火
    """
    stooq_map = {"SPY": "spy.us", "JPY=X": "usdjpy", "^N225": "^nkx"}
    report: Dict[str, Any] = {}
    hard_alerts: List[str] = []
    for yf_tk, stq_sym in stooq_map.items():
        yf_px = yf_latest.get(yf_tk)
        yf_dt_s = yf_dates.get(yf_tk, "")
        if yf_px is None or not np.isfinite(yf_px) or yf_px <= 0:
            continue
        url = f"https://stooq.com/q/d/l/?s={stq_sym}&i=d"
        try:
            req = urllib.request.Request(url, headers={"User-Agent": "Crossandra-V3.4"})
            with urllib.request.urlopen(req, timeout=6) as resp:
                txt = resp.read().decode("utf-8", errors="ignore").strip().splitlines()
            if len(txt) < 2 or "Close" not in txt[0]:
                report[yf_tk] = {"status": "UNAVAILABLE"}
                continue
            last_row = txt[-1].split(",")
            stq_dt_s, stq_px = last_row[0].strip(), float(last_row[4])
            # 日付差チェック (祝日ズレでの誤HALT防止)
            date_gap = 0
            if yf_dt_s and stq_dt_s:
                try:
                    d_yf = datetime.strptime(yf_dt_s[:10], "%Y-%m-%d").date()
                    d_stq = datetime.strptime(stq_dt_s[:10], "%Y-%m-%d").date()
                    date_gap = abs((d_yf - d_stq).days)
                except Exception:
                    date_gap = 0
            diff = abs(yf_px / max(stq_px, 1e-8) - 1.0)
            if date_gap > 2:
                report[yf_tk] = {
                    "status": "DATE_SKEW_SKIP",
                    "yf_date": yf_dt_s, "stooq_date": stq_dt_s,
                    "yf": round(yf_px, 3), "stooq": round(stq_px, 3),
                    "diff_pct": round(diff * 100.0, 2),
                }
                continue
            ok = diff <= max_diff_pct
            report[yf_tk] = {
                "status": "OK" if ok else "DIVERGENCE",
                "yf_date": yf_dt_s, "stooq_date": stq_dt_s,
                "yf": round(yf_px, 3), "stooq": round(stq_px, 3),
                "diff_pct": round(diff * 100.0, 2),
            }
            if not ok:
                hard_alerts.append(f"STOOQ_DIVERGENCE: {yf_tk} yf={yf_px:.2f} vs stooq={stq_px:.2f} ({diff*100:.1f}%)")
        except Exception:
            report[yf_tk] = {"status": "UNAVAILABLE"}
    return report, hard_alerts


def fetch_jp_exdiv_blacklist(tickers: List[str], window_days: int = 2) -> Dict[str, str]:
    """
    実験D勝者 (6年実測: SR 1.39->1.46, DSR 76.5%->81.0%):
      日本株候補の「配当権利落ち日 (Ex-Dividend Date, 当日〜+2日)」のみを確定除外。
      ※ 不正確なYahoo決算日は使用せず、確定イベントである権利落ち日のみチェック。
    """
    excluded: Dict[str, str] = {}
    today = datetime.now(JST).date()
    limit_dt = today + timedelta(days=window_days)
    for tk in tickers:
        try:
            cal = yf.Ticker(tk).calendar
            if not isinstance(cal, dict):
                continue
            val = cal.get("Ex-Dividend Date")
            if val is None:
                continue
            dts = val if isinstance(val, (list, tuple)) else [val]
            for d in dts:
                dt_obj = pd.to_datetime(d, errors="coerce")
                if pd.notna(dt_obj):
                    d_only = dt_obj.date()
                    if today <= d_only <= limit_dt:
                        excluded[tk] = f"EX_DIV:{d_only}"
                        break
        except Exception:
            continue
    return excluded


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
    sc = round(float(p_p[-1]), 4)
    return {"p_crisis_3d": sc, "crisis_score_3d": sc, "w_r04_us": round(w_us, 4), "w_r04_jp_mild": round(w_jp_mild, 4)}


def _hrp_weights(ret_win: pd.DataFrame) -> pd.Series:
    cols = list(ret_win.columns)
    n = len(cols)
    if n <= 1:
        return pd.Series(np.ones(n) / max(n, 1), index=cols)
    cov = np.nan_to_num(ret_win.cov().values, nan=0.0) + 1e-6 * np.eye(n)
    corr = np.clip(np.nan_to_num(ret_win.corr().values, nan=0.0), -1.0, 1.0)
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
    prev_c = C.shift(1)
    tr = pd.concat([(H - L).abs(), (H - prev_c).abs(), (L - prev_c).abs()], axis=0)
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
# 3. グローバル (US R04->CTA循環 + COMMOD6 + CTA_NE6 + V3.4 HRP13無ヘッジ + 独自監視)
# ------------------------------------------------------------------------------
def compute_global_v3_targets(
    us_capital_jpy: float,
    cta_capital_jpy: float,
    hrp14_capital_jpy: float,
    commod6_capital_jpy: float = 1_500_000.0,
) -> Dict[str, Any]:
    start_dt = (datetime.now() - timedelta(days=900)).strftime("%Y-%m-%d")  # 504日FHS VaR + 252日HRP余裕
    raw = yf.download(GLOBAL_TICKERS, start=start_dt, auto_adjust=True, progress=False, threads=False)
    O_g = raw["Open"].ffill(limit=3)
    H_g = raw["High"].ffill(limit=3)
    L_g = raw["Low"].ffill(limit=3)
    C_g = raw["Close"]
    V_g = raw["Volume"].fillna(0.0)
    if getattr(C_g.index, "tz", None) is not None:
        for df_ in (O_g, H_g, L_g, C_g, V_g):
            df_.index = df_.index.tz_localize(None)

    # 東京時間実行時の JPY=X 先行バーを除外し、SPY確定営業日で監査
    data_issues: List[str] = []
    us_raw = C_g.loc[C_g["SPY"].notna()] if "SPY" in C_g.columns else C_g
    if len(us_raw) < 260:
        data_issues.append(f"GLOBAL_SHORT_HISTORY: {len(us_raw)} rows")
    raw_last = us_raw.iloc[-1] if len(us_raw) else pd.Series(dtype=float)
    for req_tk in ("SPY", "QQQ", "TLT", "HYG", "GLD", "JPY=X"):
        if req_tk not in us_raw.columns or pd.isna(raw_last.get(req_tk, np.nan)):
            data_issues.append(f"GLOBAL_LAST_ROW_MISSING: {req_tk}")

    m = us_raw.ffill(limit=3).dropna(subset=[c for c in ["SPY", "TLT", "HYG", "GLD", "JPY=X"] if c in us_raw.columns])
    idx = m.index
    last_dt_ts = idx[-1]
    last_dt = str(last_dt_ts.date())
    if (datetime.now() - last_dt_ts.to_pydatetime()).days > 7:
        data_issues.append(f"GLOBAL_STALE_DATA: last={last_dt}")
    usdjpy = float(C_g["JPY=X"].dropna().iloc[-1]) if ("JPY=X" in C_g.columns and C_g["JPY=X"].notna().any()) else float(m["JPY=X"].iloc[-1])

    # 1) R-04(L=3) 米国株単層装甲
    r04 = compute_r04_l3(m["SPY"])
    us_eff_w = r04["w_r04_us"]
    us_orders = [
        {"ticker": "SPY", "weight": round(0.60 * us_eff_w, 4), "target_jpy": round(us_capital_jpy * 0.60 * us_eff_w)},
        {"ticker": "QQQ", "weight": round(0.40 * us_eff_w, 4), "target_jpy": round(us_capital_jpy * 0.40 * us_eff_w)},
        {"ticker": "JPY_CASH", "weight": round(1.0 - us_eff_w, 4), "target_jpy": round(us_capital_jpy * (1.0 - us_eff_w))},
    ]

    # 2A) CTA_NE6_VT12 (R-04退避キャッシュ循環先＆比較枠)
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

    # ★ Stage 1 & 実験A勝者: R-04退避キャッシュ -> CTA_NE6_VT12 自動循環 (SR 1.37 / DSR 76.7%)
    us_cta_w: Dict[str, float] = {"SPY": round(0.60 * us_eff_w, 4), "QQQ": round(0.40 * us_eff_w, 4)}
    idle_cash = max(0.0, 1.0 - us_eff_w)
    if idle_cash > 1e-4:
        for k, v in cta_w.items():
            us_cta_w[k] = round(us_cta_w.get(k, 0.0) + idle_cash * float(v), 4)
    us_r04_cta_orders = [
        {"ticker": k, "weight": round(v, 4), "target_jpy": round(us_capital_jpy * v)}
        for k, v in us_cta_w.items() if v >= 0.005
    ]

    # 2B) ★ 実験A勝者: V3.4 COMMOD6 (HRP 50% + SE11 50% / 6年CAGR 25.30%, SR 1.35, 回転-42%)
    c6_tks = [t for t in COMMOD6_TICKERS if t in m.columns and m[t].notna().mean() > 0.85]
    commod6_orders: List[Dict[str, Any]] = []
    if len(c6_tks) >= 4:
        c6_p = m[c6_tks]
        c6_rj = c6_p.multiply(m["JPY=X"], axis=0).pct_change().replace([np.inf, -np.inf], 0.0).fillna(0.0)
        w_c6_hrp = _hrp_weights(c6_rj.iloc[-252:])
        c6_ma100 = c6_p.rolling(100, min_periods=60).mean()
        c6_n52 = c6_p / c6_p.rolling(252, min_periods=120).max()
        c6_rv = (c6_p.pct_change().rolling(20, min_periods=10).std() * np.sqrt(252.0)).clip(lower=0.08)
        sc_c6 = c6_n52.where((c6_p > c6_ma100) & (c6_n52 > 0.88)).iloc[-1].dropna()
        w_c6_se11 = pd.Series(0.0, index=c6_tks)
        if len(sc_c6):
            pk = sc_c6.nlargest(min(2, len(sc_c6))).index
            iv = (1.0 / c6_rv.iloc[-1][pk]).fillna(0.0)
            if iv.sum() > 0:
                w_c6_se11[pk] = (iv / iv.sum()).values
        w_c6_mix = 0.50 * w_c6_hrp + 0.50 * w_c6_se11
        cash_c6 = max(0.0, 1.0 - float(w_c6_mix.sum()))
        for tk, wv in w_c6_mix.sort_values(ascending=False).items():
            if wv >= 0.01:
                commod6_orders.append({"ticker": tk, "weight": round(float(wv), 4), "target_jpy": round(commod6_capital_jpy * float(wv))})
        if cash_c6 >= 0.01:
            commod6_orders.append({"ticker": "JPY_CASH", "weight": round(cash_c6, 4), "target_jpy": round(commod6_capital_jpy * cash_c6)})

    # 3) ★ 実験B勝者: V3.4 ETF専用13本因果HRP (全体一括VT10%上限1.0x・無ヘッジ統一・現物ETF100%実行可能)
    is_m = pd.Series(idx.to_period("M"), index=idx).ne(pd.Series(idx.to_period("M"), index=idx).shift(1)).fillna(True)
    is_w = pd.Series(idx.isocalendar().week.to_numpy(), index=idx).ne(pd.Series(idx.isocalendar().week.to_numpy(), index=idx).shift(1)).fillna(True)
    etfs = [
        c for c in [
            "SPY", "QQQ", "EFA", "EEM", "EWJ", "EWH", "TLT", "IEF", "SHY",
            "GLD", "SLV", "CPER", "DBA", "GDX", "DBC", "USO",
            "VNQ", "DVY", "BRK-B", "IWM", "LQD", "HYG",
            "XLK", "XLF", "XLE", "XLV", "XLI", "XLP", "XLU",
        ] if c in m.columns
    ]
    p_u = m[etfs]
    r_u = p_u.pct_change().replace([np.inf, -np.inf], 0.0).fillna(0.0)
    r_j = p_u.multiply(m["JPY=X"], axis=0).pct_change().replace([np.inf, -np.inf], 0.0).fillna(0.0)
    v_j20 = (r_j.rolling(20, min_periods=10).std() * np.sqrt(252.0)).clip(lower=0.04)
    v_u20 = (r_u.rolling(20, min_periods=10).std() * np.sqrt(252.0)).clip(lower=0.04)

    def _run_s_base(w_raw: pd.DataFrame, r_mat: pd.DataFrame, mask: pd.Series) -> Tuple[pd.Series, Dict[str, float]]:
        ws = w_raw.where(mask).ffill().shift(1).fillna(0.0)
        net_ret = (ws * r_mat[w_raw.columns]).sum(1) - ws.diff().abs().sum(1).fillna(0.0) * 0.0005
        wl = w_raw.where(mask).ffill().iloc[-1]
        return net_ret.fillna(0.0), {c: float(v) for c, v in wl.items() if abs(v) > 1e-4}

    sl: Dict[str, pd.Series] = {}
    sh: Dict[str, Dict[str, float]] = {}
    cz = ((m["HYG"] / m["LQD"]) - (m["HYG"] / m["LQD"]).rolling(60).mean()) / (m["HYG"] / m["LQD"]).rolling(60).std().clip(lower=1e-6)

    m120_s, m120_e = p_u["SPY"].pct_change(120), p_u["EFA"].pct_change(120)
    wf3 = pd.DataFrame({"SPY": np.where((m120_s > 0) & (m120_s >= m120_e), 1.0, 0.0), "EFA": np.where((m120_e > 0) & (m120_e > m120_s), 1.0, 0.0)}, index=idx)
    wf3["IEF"] = 1.0 - wf3["SPY"] - wf3["EFA"]
    sl["F3_GEM_DualMom"], sh["F3_GEM_DualMom"] = _run_s_base(wf3, r_j, is_m)

    cmd = ["GLD", "SLV", "DBC", "USO"]
    rf4 = (1.0 / v_j20[cmd]).where((p_u[cmd].pct_change(60) > 0) | (p_u[cmd].pct_change(120) > 0), 0.0)
    wf4 = rf4.div(rf4.sum(1).clip(lower=1.0), 0)
    wf4["SHY"] = (1.0 - wf4.sum(1)).clip(lower=0.0)
    sl["F4_Commod_Trend"], sh["F4_Commod_Trend"] = _run_s_base(wf4, r_j, is_m)

    d3 = ["XLU", "XLP", "XLV"]
    rf5 = (1.0 / v_j20[d3]).where(p_u[d3] > p_u[d3].rolling(200, min_periods=60).mean(), 0.0)
    wf5 = rf5.div(rf5.sum(1).clip(lower=1.0), 0)
    wf5["SHY"] = (1.0 - wf5.sum(1)).clip(lower=0.0)
    sl["F5_Def3_MA200"], sh["F5_Def3_MA200"] = _run_s_base(wf5, r_j, is_m)

    ok8 = p_u["VNQ"].pct_change(120) > 0
    sl["F8_REIT_DualMom"], sh["F8_REIT_DualMom"] = _run_s_base(pd.DataFrame({"VNQ": np.where(ok8, 1.0, 0.0), "IEF": np.where(ok8, 0.0, 1.0)}, index=idx), r_j, is_m)

    ae = ["EEM", "EWJ", "EWH"]
    rf9 = (1.0 / v_j20[ae]).where(p_u[ae] > p_u[ae].rolling(120, min_periods=40).mean(), 0.0)
    wf9 = rf9.div(rf9.sum(1).clip(lower=1.0), 0)
    wf9["SHY"] = (1.0 - wf9.sum(1)).clip(lower=0.0)
    sl["F9_Asia_EM_Mom"], sh["F9_Asia_EM_Mom"] = _run_s_base(wf9, r_j, is_m)

    rp3 = ["SPY", "TLT", "GLD"]
    wf10 = (1.0 / v_j20[rp3]).div((1.0 / v_j20[rp3]).sum(1), 0)
    sl["F10_SPD_Swap"], sh["F10_SPD_Swap"] = _run_s_base(wf10, r_j, is_w)

    gs = np.log((p_u["GLD"] / p_u["SLV"]).clip(lower=1e-4))
    zgs = ((gs - gs.rolling(120, min_periods=40).mean()) / gs.rolling(120, min_periods=40).std().clip(lower=1e-4)).fillna(0.0)
    pmi = 0.5 * (p_u["GLD"] / p_u["GLD"].iloc[0]) + 0.5 * (p_u["SLV"] / p_u["SLV"].iloc[0])
    pmo = pmi > pmi.rolling(120, min_periods=40).mean()
    wg5 = pd.DataFrame(0.0, index=idx, columns=["GLD", "SLV", "SHY"])
    wg5["GLD"] = np.where(pmo, np.where(zgs < -0.5, 0.70, np.where(zgs > 0.5, 0.30, 0.50)), 0.0)
    wg5["SLV"] = np.where(pmo, 1.0 - wg5["GLD"], 0.0)
    wg5["SHY"] = np.where(pmo, 0.0, 1.0)
    sl["G5_Gold_Silver_RV"], sh["G5_Gold_Silver_RV"] = _run_s_base(wg5, r_j, is_m)

    sec = ["XLK", "XLF", "XLE", "XLV", "XLI", "XLP", "XLU", "TLT", "GLD"]
    rg7 = 1.0 / (v_j20[sec] * (1.0 + r_j[sec].rolling(60, min_periods=20).corr(r_j["SPY"]).clip(0, 1).fillna(0.5)))
    sl["G7_Sector_AntiCorr"], sh["G7_Sector_AntiCorr"] = _run_s_base(rg7.div(rg7.sum(1).clip(lower=1e-6), 0), r_j, is_w)

    cyc = (((p_u["XLI"] / p_u["GLD"]).pct_change(60) > 0).astype(int) + ((p_u["DBC"] / p_u["GLD"]).pct_change(60) > 0).astype(int)) >= 1
    wg8 = pd.DataFrame({c: np.where(cyc, 1 / 3, 0.0) for c in ["XLI", "XLE", "IWM"]}, index=idx)
    for c in ["TLT", "GLD", "XLP"]:
        wg8[c] = np.where(cyc, 0.0, 1 / 3)
    sl["G8_Cyclical_Barometer"], sh["G8_Cyclical_Barometer"] = _run_s_base(wg8, r_j, is_m)

    inc = ["DVY", "XLU", "XLP", "VNQ", "LQD", "GLD"]
    sv = np.sqrt((r_j[inc].clip(upper=0.0) ** 2).rolling(60, min_periods=20).mean() * 252.0).clip(lower=0.04)
    rg10 = (1.0 / sv).where(p_u[inc] > p_u[inc].rolling(150, min_periods=60).mean(), 0.0)
    wg10 = rg10.div(rg10.sum(1).clip(lower=1.0), 0)
    wg10["SHY"] = (1.0 - wg10.sum(1)).clip(lower=0.0)
    sl["G10_Downside_Income"], sh["G10_Downside_Income"] = _run_s_base(wg10, r_j, is_m)

    # H2/H7/H10: 実験B検証済 (無ヘッジ円リターン r_j 統一で SR 1.20 > ヘッジ有 1.04)
    sl["H2_AntiCorr_Unhedged"], sh["H2_AntiCorr_Unhedged"] = _run_s_base(rg7.div(rg7.sum(1).clip(lower=1e-6), 0), r_j, is_w)

    qu = ["BRK-B", "XLV", "XLP", "XLU", "DVY"]
    vq60 = (r_j[qu].rolling(60, min_periods=20).std() * np.sqrt(252.0)).clip(lower=0.05)
    rh7 = (1.0 / vq60).where(p_u[qu] > p_u[qu].rolling(200, min_periods=60).mean(), 0.0)
    wh7 = rh7.div(rh7.sum(1).clip(lower=1.0), 0)
    wh7["SHY"] = (1.0 - wh7.sum(1)).clip(lower=0.0)
    sl["H7_Quality_BRK"], sh["H7_Quality_BRK"] = _run_s_base(wh7, r_j, is_m)

    is_win = pd.Series(idx.month.isin([11, 12, 1, 2, 3, 4]), index=idx)
    wu, su = ["SPY", "IWM", "EFA", "XLI"], ["TLT", "GLD", "XLP", "XLV"]
    ww = (1.0 / v_j20[wu]).div((1.0 / v_j20[wu]).sum(1), 0)
    ws_ = (1.0 / v_j20[su]).div((1.0 / v_j20[su]).sum(1), 0)
    wh10 = pd.DataFrame({c: np.where(is_win, ww[c], 0.0) for c in wu}, index=idx)
    for c in su:
        wh10[c] = np.where(~is_win, ws_[c], 0.0)
    sl["H10_Seasonality"], sh["H10_Seasonality"] = _run_s_base(wh10, r_j, is_m)

    df_13 = pd.DataFrame(sl, index=idx).fillna(0.0)
    hrp_w = _hrp_weights(df_13.iloc[-252:])
    hrp_port_r = (df_13 * hrp_w).sum(1)
    hrp_rv = (hrp_port_r.rolling(20, min_periods=10).std() * np.sqrt(252.0)).shift(1).clip(lower=0.04)
    hrp_lev_series = (0.10 / hrp_rv).clip(0.30, 1.0).where(is_w).ffill().fillna(1.0)
    hrp_port_lev = float(hrp_lev_series.iloc[-1])

    net_alloc: Dict[str, float] = {}
    for sn, sw in hrp_w.items():
        for tk, tw in sh.get(sn, {}).items():
            eff_w = float(sw) * float(tw) * hrp_port_lev
            net_alloc[tk] = net_alloc.get(tk, 0.0) + eff_w
    tot = sum(net_alloc.values())
    if tot > 1.0:
        net_alloc = {k: v / tot for k, v in net_alloc.items()}
    elif tot < 0.999:
        net_alloc["JPY_CASH"] = 1.0 - tot
    hrp13_orders = [
        {"ticker": tk, "weight": round(w, 4), "target_jpy": round(hrp14_capital_jpy * w)}
        for tk, w in sorted(net_alloc.items(), key=lambda kv: kv[1], reverse=True) if w >= 0.005
    ]

    # 4) 2027+ ペーパー監視 ＆ 独自指標 (GCI / CADS)
    dgs10, ok10 = _fetch_fred("DGS10", idx)
    dgs2, ok2 = _fetch_fred("DGS2", idx)
    fred_ok = bool(ok10 and ok2 and np.isfinite(dgs10.shift(1).iloc[-1]) and np.isfinite(dgs2.shift(1).iloc[-1]))
    q_gr = int(((m["DBC"] / m["GLD"]).pct_change(40).iloc[-1] > 0.0)) if len(m) > 45 else 1
    q_cr = int(((m["HYG"] / m["LQD"]).pct_change(20).iloc[-1] > 0.0)) if len(m) > 25 else 1
    q_yc: Optional[int] = int((dgs10.shift(1).iloc[-1] - dgs2.shift(1).iloc[-1]) > -0.20) if fred_ok else None
    q06_eq = round(0.35 + 0.55 * (q_gr + q_cr + q_yc) / 3.0, 3) if q_yc is not None else round(0.35 + 0.55 * (q_gr + q_cr + 1) / 3.0, 3)
    sheaf_f = _compute_sheaf_frustration(m)

    vix_ok = ("^VIX" in m.columns and "^VIX3M" in m.columns and np.isfinite(m["^VIX"].iloc[-1]) and np.isfinite(m["^VIX3M"].iloc[-1]))
    vr_now = float(m["^VIX"].iloc[-1] / max(m["^VIX3M"].iloc[-1], 1.0)) if vix_ok else 0.95
    cz_now = float(cz.iloc[-1]) if np.isfinite(cz.iloc[-1]) else 0.0
    gci_score = round(float(np.clip(
        35.0 * r04["crisis_score_3d"]
        + 25.0 * np.clip(sheaf_f / 0.25, 0.0, 1.0)
        + 20.0 * np.clip((vr_now - 0.90) / 0.25, 0.0, 1.0)
        + 20.0 * np.clip((-cz_now) / 2.5, 0.0, 1.0),
        0.0, 100.0,
    )), 1)
    s20 = float(m["SPY"].pct_change(20).iloc[-1]) if len(m) > 25 else 0.0
    cg20 = float((m["DBC"] / m["GLD"]).pct_change(20).iloc[-1]) if len(m) > 25 else 0.0
    aj20 = float(m["AUDJPY=X"].pct_change(20).iloc[-1]) if ("AUDJPY=X" in m.columns and len(m) > 25) else 0.0
    cads_score = round(float((s20 - 0.5 * (cg20 + aj20)) * 100.0), 2)

    # 執行ラボ用マクロ判定 (N4: 米国急騰翌朝高値追い回避 / H11: 株60日下降トレンド判定)
    qqq_ret1d = float(m["QQQ"].pct_change().iloc[-1]) if "QQQ" in m.columns and len(m) > 2 else 0.0
    spy_mom60 = float(m["SPY"].pct_change(60).iloc[-1]) if "SPY" in m.columns and len(m) > 61 else 0.0
    exec_signals = {
        "qqq_ret1d_pct": round(qqq_ret1d * 100.0, 2),
        "spy_mom60_pct": round(spy_mom60 * 100.0, 2),
        "us_hot_night": bool(qqq_ret1d > 0.020),
        "us_downtrend_60d": bool(spy_mom60 < 0.0),
    }

    extra_prices_usd = {tk: round(float(m[tk].dropna().iloc[-1]), 2) for tk in etfs if not m[tk].dropna().empty}
    us_missing_tickers = [tk for tk in etfs if tk not in m.columns or m[tk].dropna().empty]
    ohlc_us = _build_ohlc_snapshot(O_g.reindex(idx), H_g.reindex(idx), L_g.reindex(idx), m, v_u20, etfs, "USD", V=V_g.reindex(idx), usdjpy=usdjpy)

    return {
        "data_date": last_dt,
        "data_issues": data_issues,
        "fred_ok": fred_ok,
        "usdjpy": round(usdjpy, 3),
        "us_missing_tickers": us_missing_tickers,
        "r04": r04,
        "us_orders": us_orders,
        "us_r04_cta_orders": us_r04_cta_orders,
        "cta_orders": cta_orders,
        "commod6_orders": commod6_orders,
        "hrp14_orders": hrp13_orders,
        "hrp13_orders": hrp13_orders,
        "hrp14_usd_hedge_frac": 0.0,
        "hrp13_port_lev": round(hrp_port_lev, 3),
        "extra_prices_usd": extra_prices_usd,
        "ohlc_us": ohlc_us,
        "exec_signals": exec_signals,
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
# 4. 日本株短期 V3.4 (確定5本柱 + D1実配当権利落ち2日前除外 + 100株TE参考最適化 + 50銘柄スコアログ)
# ------------------------------------------------------------------------------
def compute_jp_v3_targets(
    jp_capital_jpy: float,
    w_us_mild: float = 1.0,
    use_us_mild_brake: bool = False,
    enable_exdiv_filter: bool = True,
) -> Dict[str, Any]:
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

    jp_issues: List[str] = []
    if len(C) < 150:
        jp_issues.append(f"JP_SHORT_HISTORY: {len(C)} rows")
    last_dt_ts = C.index[-1]
    jp_date_str = str(last_dt_ts.date())
    if (datetime.now() - last_dt_ts.to_pydatetime()).days > 7:
        jp_issues.append(f"JP_STALE_DATA: last={jp_date_str}")
    miss_ratio = float(raw["Close"][JP30].iloc[-1].isna().mean())
    if miss_ratio > 0.25:
        jp_issues.append(f"JP_LAST_ROW_MISSING_RATIO: {miss_ratio*100:.0f}%")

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

    # 5) SE11_Near52w20d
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

    # ★ 実験D勝者: 配当権利落ち2日前除外フィルタ (確定Ex-Dividend Dateのみ・除外分は安全に現金留保)
    pre_cands = [tk for tk, w in sorted(net_w.items(), key=lambda kv: kv[1], reverse=True) if w >= 0.008 and tk in C.columns and float(C[tk].iloc[-1]) > 0]
    jp_exdiv_excluded = fetch_jp_exdiv_blacklist(pre_cands, window_days=2) if (enable_exdiv_filter and pre_cands) else {}
    for tk in jp_exdiv_excluded:
        net_w.pop(tk, None)

    jp_prices_jpy: Dict[str, float] = {}
    jp_missing_tickers: List[str] = []
    for tk in all_stocks:
        if tk in C.columns and not C[tk].dropna().empty:
            jp_prices_jpy[tk] = round(float(C[tk].dropna().iloc[-1]), 1)
        else:
            jp_missing_tickers.append(tk)

    # 全50銘柄・毎日生スコアログ (新V3.4 ライブ断面 RankIC 自動採点用)
    n52_all = C[all_stocks] / H[all_stocks].rolling(252, min_periods=120).max()
    mom20_all = C[all_stocks].pct_change(20)
    jp_all_scores: List[Dict[str, Any]] = []
    for tk in all_stocks:
        if tk not in jp_prices_jpy:
            continue
        c_last = float(jp_prices_jpy[tk])
        ibs_v = float(ibs[tk].iloc[-1]) if tk in ibs.columns and np.isfinite(ibs[tk].iloc[-1]) else np.nan
        n52_v = float(n52_all[tk].iloc[-1]) if tk in n52_all.columns and np.isfinite(n52_all[tk].iloc[-1]) else np.nan
        m20_v = float(mom20_all[tk].iloc[-1]) if tk in mom20_all.columns and np.isfinite(mom20_all[tk].iloc[-1]) else np.nan
        mf_v = float(mom_f[tk].iloc[-1]) if tk in mom_f.columns and np.isfinite(mom_f[tk].iloc[-1]) else np.nan
        jp_all_scores.append({
            "date": jp_date_str,
            "ticker": tk,
            "close": c_last,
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

    # 100株単元の共分散TE最小化 (参考表示用のみ; 自動売買ボットはS株1株単位を維持)
    cand_tks = [tk for tk, w in sorted(net_w.items(), key=lambda kv: kv[1], reverse=True) if w >= 0.008 and tk in C.columns and float(C[tk].iloc[-1]) > 0]
    lot_opt_shares: Dict[str, int] = {tk: 0 for tk in cand_tks}
    if cand_tks:
        w_star = np.array([net_w[tk] for tk in cand_tks], dtype=np.float64)
        px_arr = np.array([float(C[tk].iloc[-1]) for tk in cand_tks], dtype=np.float64)
        lot_cost = px_arr * 100.0
        cov_jp = np.nan_to_num(R[cand_tks].iloc[-126:].fillna(0.0).cov().values, nan=0.0) + 1e-6 * np.eye(len(cand_tks))
        w_cur = np.zeros(len(cand_tks), dtype=np.float64)
        rem_cash = float(jp_capital_jpy)
        for _ in range(100):
            cur_te = float((w_cur - w_star) @ cov_jp @ (w_cur - w_star))
            best_i, best_te = -1, cur_te
            for i in range(len(cand_tks)):
                if lot_cost[i] <= rem_cash:
                    dw = lot_cost[i] / max(jp_capital_jpy, 1.0)
                    w_try = w_cur.copy()
                    w_try[i] += dw
                    te = float((w_try - w_star) @ cov_jp @ (w_try - w_star))
                    if te < best_te - 1e-12:
                        best_te = te
                        best_i = i
            if best_i < 0:
                break
            w_cur[best_i] += lot_cost[best_i] / max(jp_capital_jpy, 1.0)
            rem_cash -= lot_cost[best_i]
            lot_opt_shares[cand_tks[best_i]] += 100

    orders = []
    lot100_naive_jpy = 0.0
    lot100_opt_jpy = 0.0
    target_tot_jpy = 0.0
    for tk in cand_tks:
        w = net_w[tk]
        px = float(C[tk].iloc[-1])
        amt = jp_capital_jpy * w
        sh100 = int((amt / px) // 100 * 100) if px > 0 else 0
        sh100_opt = lot_opt_shares[tk]
        sh1 = int(amt // px) if px > 0 else 0
        target_tot_jpy += amt
        lot100_naive_jpy += sh100 * px
        lot100_opt_jpy += sh100_opt * px
        orders.append({
            "ticker": tk,
            "last_price": round(px, 1),
            "weight": round(w, 4),
            "target_jpy": round(amt),
            "shares_100": sh100,
            "shares_100_opt": sh100_opt,
            "shares_1_skabu": sh1,
        })

    lot100_cov = round(lot100_naive_jpy / max(target_tot_jpy, 1.0) * 100.0, 1)
    lot100_opt_cov = round(lot100_opt_jpy / max(target_tot_jpy, 1.0) * 100.0, 1)
    j_flow_heat = round(float(np.clip(50.0 * (n52.iloc[-1] > 0.88).mean() + 50.0 * (cmf5.iloc[-1] > 0.05).mean(), 0.0, 100.0)), 1)

    return {
        "jp_data_date": jp_date_str,
        "jp_issues": jp_issues,
        "n225_close": round(float(C["^N225"].dropna().iloc[-1]), 1),
        "invested_w": round(sum(net_w.values()), 4),
        "cash_w": round(max(0.0, 1.0 - sum(net_w.values())), 4),
        "net_weights": {k: round(v, 4) for k, v in sorted(net_w.items(), key=lambda kv: kv[1], reverse=True) if v >= 0.008},
        "lot100_fill_coverage_pct": lot100_cov,
        "lot100_opt_coverage_pct": lot100_opt_cov,
        "jp_exdiv_excluded": jp_exdiv_excluded,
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
# 4.5 Personal Mini-Aladdin リスク監査 (E3ハイブリッド統合マスター 504日FHS VaR / 2日同期加重N_eff / 2024Aug実リプレイ)
# ------------------------------------------------------------------------------
def run_mini_aladdin_risk_audit(
    gl_res: Dict[str, Any],
    jp_res: Dict[str, Any],
    master_capital_jpy: float = 3_000_000.0,
    max_single_stock_weight: float = 0.15,
    max_index_etf_weight: float = 0.40,
    max_us_eq_group_weight: float = 0.55,
    max_var99_1d_pct: float = 0.045,
) -> Dict[str, Any]:
    """E3ハイブリッド統合マスター (US R04->CTA 35% + JP5 30% + HRP13 20% + COMMOD6 15%) の横断リスク監査"""
    m = gl_res["price_history"]
    fx = m["JPY=X"].ffill(limit=3)
    usdjpy_now = float(fx.iloc[-1])

    # E3 ハイブリッド統合マスターの合算ウェイト (IBOR)
    ibor_w: Dict[str, float] = {}
    for olist, sl_w in (
        (gl_res["us_r04_cta_orders"], 0.35),
        (jp_res["jp_orders"], 0.30),
        (gl_res["hrp13_orders"], 0.20),
        (gl_res["commod6_orders"], 0.15),
    ):
        for o in olist:
            tk = str(o["ticker"])
            if tk == "JPY_CASH":
                continue
            ibor_w[tk] = ibor_w.get(tk, 0.0) + float(o["weight"]) * sl_w

    usd_exposure_jpy = sum(
        master_capital_jpy * w for tk, w in ibor_w.items() if not tk.endswith(".T")
    )
    fx_shock_10jpy_pnl = round(-usd_exposure_jpy * (10.0 / max(usdjpy_now, 50.0)))

    r_gl_j = m.multiply(fx, axis=0).pct_change().replace([np.inf, -np.inf], np.nan).fillna(0.0)
    r_jp = jp_res["jp_price_history"].pct_change().replace([np.inf, -np.inf], np.nan).fillna(0.0)
    port_r = pd.Series(0.0, index=r_gl_j.index)
    w_vec_list: List[float] = []
    r_cols: List[pd.Series] = []
    for tk, w in ibor_w.items():
        if w <= 1e-4:
            continue
        if tk in r_gl_j.columns:
            port_r = port_r + w * r_gl_j[tk]
            w_vec_list.append(w)
            r_cols.append(r_gl_j[tk].rename(tk))
        elif tk in r_jp.columns:
            al = r_jp[tk].reindex(r_gl_j.index).fillna(0.0)
            port_r = port_r + w * al
            w_vec_list.append(w)
            r_cols.append(al.rename(tk))

    # 504日 Filtered Historical Simulation (標準化残差 × 現在EWMAボラ) で99% VaR / CVaR
    pr_win = port_r.iloc[-504:]
    ewma_v = pr_win.ewm(alpha=0.06, min_periods=20).std().clip(lower=1e-4)
    z_hist = (pr_win / ewma_v).dropna().values
    cur_sig = float(ewma_v.iloc[-1]) if len(ewma_v) else 0.01
    fhs_r = z_hist * cur_sig if len(z_hist) >= 20 else np.array([-0.02])
    q01 = float(np.quantile(fhs_r, 0.01))
    cvar01 = float(fhs_r[fhs_r <= q01].mean()) if (fhs_r <= q01).any() else q01
    ann_vol = float(cur_sig * math.sqrt(252.0))

    # 2日重複リターン共分散による加重リスク寄与エントロピー N_eff (日米時差補正)
    n_eff_rc = 1.0
    if len(r_cols) >= 2:
        R_mat = pd.concat(r_cols, axis=1).iloc[-252:]
        R_2d = (1.0 + R_mat).rolling(2).apply(lambda x: x[0] * x[1] - 1.0, raw=True).dropna()
        if len(R_2d) >= 20:
            cov_2d = np.nan_to_num(R_2d.cov().values, nan=0.0) + 1e-8 * np.eye(len(r_cols))
            wv = np.array(w_vec_list, dtype=np.float64)
            tot_v = float(wv @ cov_2d @ wv)
            if tot_v > 1e-12:
                rc = np.maximum(wv * (cov_2d @ wv) / tot_v, 1e-12)
                rc = rc / rc.sum()
                n_eff_rc = float(math.exp(-float(np.sum(rc * np.log(rc)))))

    # 危機リプレイ (2024年8月暴落は実データ経路を直接リプレイ)
    eq_w = sum(w for k, w in ibor_w.items() if k not in ("SHY", "IEF", "TLT", "GLD", "SLV", "CPER", "DBA", "USO", "GDX", "DBC"))
    bond_w = sum(w for k, w in ibor_w.items() if k in ("IEF", "TLT"))
    r_24aug = port_r.loc["2024-07-31":"2024-08-06"]
    aug24_actual = float((1.0 + r_24aug).prod() - 1.0) if len(r_24aug) >= 3 else -(0.12 * eq_w)
    crisis_replay = {
        "shock_2020_covid_est_jpy": round(-master_capital_jpy * (0.30 * eq_w)),
        "shock_2022_rate_inflation_est_jpy": round(-master_capital_jpy * (0.18 * eq_w + 0.15 * bond_w)),
        "shock_2024Aug_actual_replay_jpy": round(master_capital_jpy * min(0.0, aug24_actual)),
        "shock_2024Aug_actual_pct": round(min(0.0, aug24_actual) * 100.0, 2),
        "shock_fx_10jpy_stronger_jpy": fx_shock_10jpy_pnl,
    }

    # Pre-Trade Safety Gate
    alerts: List[str] = list(gl_res.get("data_issues", [])) + list(jp_res.get("jp_issues", []))
    gross_w = sum(ibor_w.values())
    us_grp_w = ibor_w.get("SPY", 0.0) + ibor_w.get("QQQ", 0.0)
    for tk, wv in ibor_w.items():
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

    max_tk, max_w = max(ibor_w.items(), key=lambda kv: kv[1]) if ibor_w else ("NONE", 0.0)
    return {
        "master_capital_jpy": round(master_capital_jpy),
        "gross_invested_ratio": round(gross_w, 4),
        "us_eq_group_ratio": round(us_grp_w, 4),
        "ann_vol_ewma_pct": round(ann_vol * 100.0, 2),
        "var99_1d_fhs_pct": round(q01 * 100.0, 2),
        "var99_1d_fhs_jpy": round(master_capital_jpy * q01),
        "cvar99_1d_fhs_pct": round(cvar01 * 100.0, 2),
        "cvar99_1d_fhs_jpy": round(master_capital_jpy * cvar01),
        "effective_bets_rc_entropy": round(n_eff_rc, 2),
        "net_usd_exposure_jpy": round(usd_exposure_jpy),
        "crisis_replay": crisis_replay,
        "max_single_ticker": {"ticker": max_tk, "weight_pct": round(max_w * 100.0, 1)},
        "pre_trade_guard": {"halt_orders": len(alerts) > 0, "alerts": alerts},
    }


def run_invariant_self_test(payload: Dict[str, Any]) -> Dict[str, Any]:
    """出力JSONの不変条件セルフテスト (NaN禁止・重複ティッカー禁止・ウェイト上限超過禁止)"""
    errs: List[str] = []
    try:
        json.dumps(_sanitize_json(payload), allow_nan=False)
    except Exception as ex:
        errs.append(f"JSON_INVALID: {ex}")
    for key in ("us_orders", "us_r04_cta_orders", "cta_orders", "commod6_orders", "hrp13_orders", "jp_orders"):
        lst = payload.get(key) or []
        seen = set()
        w_sum = 0.0
        for o in lst:
            tk = str(o.get("ticker", ""))
            if tk in seen:
                errs.append(f"DUPLICATE_TICKER: {key}:{tk}")
            seen.add(tk)
            w_sum += float(o.get("weight", 0.0))
        if w_sum > 1.05:
            errs.append(f"WEIGHT_EXCEEDED: {key} sum={w_sum:.3f} > 1.05")
    return {"passed": len(errs) == 0, "errors": errs}


# ------------------------------------------------------------------------------
# 5. 自動売買システム向け 統一エントリポイント ＆ リアルタイム約定ロガー
# ------------------------------------------------------------------------------
def get_v3_target_portfolio(
    us_capital_jpy: float = 3_500_000,
    cta_capital_jpy: float = 1_500_000,
    hrp14_capital_jpy: float = 2_000_000,
    jp_capital_jpy: float = 3_000_000,
    commod6_capital_jpy: float = 1_500_000,
    use_jp_us_mild_brake: bool = False,
    enable_exdiv_filter: bool = True,
    enable_stooq_crosscheck: bool = True,
    save_files: bool = True,
) -> Dict[str, Any]:
    """全V3.4-Hybrid ターゲット発注票・Mini-Aladdinリスク監査を生成し永続保存する。"""
    now_jst = datetime.now(JST).strftime("%Y-%m-%d %H:%M:%S JST")
    gl = compute_global_v3_targets(us_capital_jpy, cta_capital_jpy, hrp14_capital_jpy, commod6_capital_jpy=commod6_capital_jpy)
    jp = compute_jp_v3_targets(
        jp_capital_jpy,
        w_us_mild=gl["r04"]["w_r04_jp_mild"],
        use_us_mild_brake=use_jp_us_mild_brake,
        enable_exdiv_filter=enable_exdiv_filter,
    )

    # Stooq 二重データ照合 (日付一致バグ修正版)
    stooq_report: Dict[str, Any] = {}
    if enable_stooq_crosscheck:
        spy_px = float(gl["price_history"]["SPY"].dropna().iloc[-1]) if "SPY" in gl["price_history"].columns else None
        stooq_report, stq_alerts = cross_check_stooq_prices(
            yf_latest={"SPY": spy_px, "JPY=X": gl["usdjpy"], "^N225": jp["n225_close"]},
            yf_dates={"SPY": gl["data_date"], "JPY=X": gl["data_date"], "^N225": jp["jp_data_date"]},
        )
        gl["data_issues"].extend(stq_alerts)

    aladdin = run_mini_aladdin_risk_audit(gl, jp, master_capital_jpy=3_000_000.0)
    engine_sha = hashlib.sha256(Path(__file__).read_bytes()).hexdigest()[:12] if Path(__file__).exists() else "unknown"

    payload: Dict[str, Any] = {
        "version": "V3.4-Hybrid-MiniAladdin",
        "engine_sha256": engine_sha,
        "timestamp_jst": now_jst,
        "us_data_date": gl["data_date"],
        "jp_data_date": jp["jp_data_date"],
        "usdjpy": gl["usdjpy"],
        "n225_close": jp["n225_close"],
        "r04_state": gl["r04"],
        "us_orders": gl["us_orders"],
        "us_r04_cta_orders": gl["us_r04_cta_orders"],
        "cta_orders": gl["cta_orders"],
        "commod6_orders": gl["commod6_orders"],
        "hrp14_orders": gl["hrp13_orders"],
        "hrp13_orders": gl["hrp13_orders"],
        "hrp14_usd_hedge_frac": 0.0,
        "hrp13_port_lev": gl["hrp13_port_lev"],
        "exec_signals": gl.get("exec_signals", {}),
        "jp_orders": jp["jp_orders"],
        "jp_net_weights": jp["net_weights"],
        "jp_invested_w": jp["invested_w"],
        "jp_cash_w": jp["cash_w"],
        "jp_lot100_coverage_pct": jp["lot100_fill_coverage_pct"],
        "jp_lot100_opt_coverage_pct": jp["lot100_opt_coverage_pct"],
        "jp_exdiv_excluded": jp["jp_exdiv_excluded"],
        "extra_prices_usd": gl["extra_prices_usd"],
        "jp_prices_jpy": jp["jp_prices_jpy"],
        "us_missing_tickers": gl.get("us_missing_tickers", []),
        "jp_missing_tickers": jp.get("jp_missing_tickers", []),
        "stooq_crosscheck": stooq_report,
        "proprietary_indicators": {**gl["proprietary_indicators"], "J_Flow_Heat_0_100": jp["j_flow_heat_0_100"]},
        "aladdin_risk": aladdin,
        "ohlc_snapshot": {**gl.get("ohlc_us", {}), **jp.get("ohlc_jp", {})},
        "monitors_2027": {**gl["monitors_2027"], "jp_waterfill_top": dict(list(jp["jp_waterfill_2027_monitor"].items())[:5])},
    }
    payload["invariant_check"] = run_invariant_self_test(payload)

    if save_files:
        # 新V3.4 日本株5本柱: 全50銘柄・毎日生スコアを data/v3_jp5_scores_log.csv へ永続保存 (ライブRankIC用)
        scores_rows = jp.get("jp_all_scores") or []
        if scores_rows:
            try:
                repo_data_dir = ROOT_DIR / "data"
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
        _atomic_write_json(json_path, save_payload)

        hist_csv = out_dir / "signal_history_v3.csv"
        row = pd.DataFrame([{
            "version": "V3.4-Hybrid",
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
            "gci": gl["proprietary_indicators"]["GCI_crisis_0_100"],
            "var99_1d_jpy": aladdin["var99_1d_fhs_jpy"],
            "n_eff_rc": aladdin["effective_bets_rc_entropy"],
            "payload_json": json.dumps(_sanitize_json(save_payload), ensure_ascii=False, allow_nan=False),
        }])
        if hist_csv.exists():
            old_h = pd.read_csv(hist_csv)
            if "us_data_date" in old_h.columns and "jp_data_date" in old_h.columns:
                mask = (old_h["us_data_date"].astype(str) == gl["data_date"]) & (old_h["jp_data_date"].astype(str) == jp["jp_data_date"])
                old_h = old_h[~mask]
            pd.concat([old_h, row], ignore_index=True).to_csv(hist_csv, index=False, encoding="utf-8-sig")
        else:
            row.to_csv(hist_csv, index=False, encoding="utf-8-sig")
        print(
            f"[StockML V3.4-Hybrid Saved] JSON -> {json_path} | Invariant={payload['invariant_check']['passed']} "
            f"| GCI={gl['proprietary_indicators']['GCI_crisis_0_100']} | FHS-VaR99={aladdin['var99_1d_fhs_jpy']:+,}円"
        )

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
