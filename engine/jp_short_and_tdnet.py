# ==============================================================================
# 日本株 短期高頻度スイング×6大テーマ連想買い (6エンジン合算) ＆ 東証TDnet一次情報レーダー
#   - 02_JP_Short_Term_Dashboard.ipynb + 03_TDnet_Catalyst_Radar.ipynb の本番統合モジュール
#   - yfinance threads=False + 欠損個別リトライで GitHub Actions 上の SQLite ロックを完全回避
#   - Google News RSS 報道密度 (件/日) ＋ TDnet HTML/PDF 1〜2ページ目自動解析
# ==============================================================================

from __future__ import annotations

import csv
import email.utils
import io
import json
import re
import time
import urllib.parse
import warnings
import xml.etree.ElementTree as ET
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Dict, List, Set, Tuple

import numpy as np
import pandas as pd
import requests
import yfinance as yf
from bs4 import BeautifulSoup

try:
    from pypdf import PdfReader
    HAS_PYPDF = True
except ImportError:
    HAS_PYPDF = False

warnings.filterwarnings("ignore")
JST = timezone(timedelta(hours=9))

ROOT_DIR = Path(__file__).resolve().parent.parent
DATA_DIR = ROOT_DIR / "data"
DATA_DIR.mkdir(parents=True, exist_ok=True)

JP_SHORT_LOG_CSV = DATA_DIR / "jp_short_term_signal_log.csv"
JP_ALL_SCORES_CSV = DATA_DIR / "jp_all_scores_log.csv"
TDNET_LOG_CSV = DATA_DIR / "tdnet_catalyst_log.csv"

JP_NAMES: Dict[str, str] = {
    "7203.T": "トヨタ", "6758.T": "ソニーG", "8035.T": "東エレク", "6857.T": "アドバンテスト",
    "6920.T": "レーザーテク", "9984.T": "SBG", "9983.T": "ファストリ", "8306.T": "三菱UFJ",
    "8316.T": "三井住友FG", "8411.T": "みずほFG", "8058.T": "三菱商事", "8001.T": "伊藤忠",
    "8031.T": "三井物産", "7011.T": "三菱重工", "7012.T": "川崎重工", "7013.T": "IHI",
    "6501.T": "日立", "6503.T": "三菱電機", "6861.T": "キーエンス", "6954.T": "ファナック",
    "6367.T": "ダイキン", "6273.T": "SMC", "7974.T": "任天堂", "4063.T": "信越化学",
    "4502.T": "武田薬品", "4568.T": "第一三共", "6098.T": "リクルート", "7735.T": "SCREEN",
    "6526.T": "ソシオネクスト", "3382.T": "セブン&アイ", "9432.T": "NTT",
    "3692.T": "FFRI", "4704.T": "トレンド", "2326.T": "デジアーツ", "4493.T": "CSC", "4258.T": "網屋",
    "7721.T": "東京計器", "5803.T": "フジクラ", "5801.T": "古河電工", "5802.T": "住友電工",
    "1942.T": "関電工", "1951.T": "エクシオG", "6146.T": "ディスコ",
    "8308.T": "りそなHD", "8354.T": "ふくおかFG", "3993.T": "PKSHA", "4180.T": "Appier",
    "3697.T": "SHIFT", "6532.T": "ベイカレント", "4478.T": "フリー",
}

JP30: List[str] = [
    "7203.T", "6758.T", "8035.T", "6857.T", "6920.T", "9984.T", "9983.T", "8306.T", "8316.T", "8411.T",
    "8058.T", "8001.T", "8031.T", "7011.T", "7012.T", "6501.T", "6503.T", "6861.T", "6954.T", "6367.T",
    "6273.T", "7974.T", "4063.T", "4502.T", "4568.T", "6098.T", "7735.T", "6526.T", "3382.T", "9432.T",
]

THEMES: Dict[str, List[str]] = {
    "CyberSecurity": ["3692.T", "4704.T", "2326.T", "4493.T", "4258.T"],
    "Defense":       ["7011.T", "7012.T", "7013.T", "6503.T", "7721.T"],
    "DataCenter":    ["5803.T", "5801.T", "5802.T", "1942.T", "1951.T"],
    "Semicon":       ["8035.T", "6857.T", "6920.T", "7735.T", "6146.T"],
    "Banks":         ["8306.T", "8316.T", "8411.T", "8308.T", "8354.T"],
    "AI_DX":         ["3993.T", "4180.T", "3697.T", "6532.T", "4478.T"],
}

ENGINE_WEIGHTS: Dict[str, float] = {
    "ST25_IBS5d":      0.22,
    "ST12_VolClm3d":   0.14,
    "ST30_Stoch5_5d":  0.12,
    "ST34_Mom20d_5d":  0.12,
    "TH6_ThemeLag5d":  0.20,
    "TH5_Top2Theme20": 0.20,
}

NEWS_QUERIES: Dict[str, str] = {
    "CyberSecurity": "情報漏洩 OR ランサムウェア OR サイバー攻撃",
    "Defense":       "防衛費 OR 防衛装備 OR 安全保障",
    "DataCenter":    "データセンター 建設 OR 電力需要 AI",
    "Semicon":       "半導体 投資 OR 生成AI 半導体",
    "Banks":         "日銀 利上げ OR 長期金利 上昇",
    "AI_DX":         "生成AI 導入 企業 OR DX 投資",
}

TDNET_BASE = "https://www.release.tdnet.info/inbs"
TDNET_HEADERS = {"User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) CrossandraTDnet/1.0"}

BULLISH_RULES: List[Tuple[str, int, str]] = [
    (r"公開買付|TOB|ＭＢＯ|MBO", 50, "TOB/MBO"),
    (r"上方修正|業績予想の修正.*増額", 40, "上方修正"),
    (r"業績予想の修正|業績予想及び配当予想の修正", 22, "業績修正(要確認)"),
    (r"自己株式の取得|自己株式取得|自社株買い", 32, "自社株買い"),
    (r"増配|復配|初配|配当予想の修正", 24, "増配/配当修正"),
    (r"資本業務提携|資本提携|業務提携", 28, "資本/業務提携"),
    (r"大型受注|新規受注|受注に関する|共同開発|独占販売", 26, "大型受注/提携"),
    (r"株主優待.*新設|株主優待.*拡充|株主優待.*再開", 22, "優待新設/拡充"),
    (r"株式分割", 15, "株式分割"),
    (r"プライム市場.*上場|東証.*変更", 18, "市場区分変更"),
]

BEARISH_PATTERNS: List[Tuple[str, int, str]] = [
    (r"下方修正|減額|減配|無配", -50, "下方/減配"),
    (r"第三者割当|新株予約権.*発行|行使価額修正|MSワラント", -60, "希薄化増資"),
    (r"特別損失|減損損失|営業外費用|訴訟|不適切会計|過年度.*訂正", -45, "特損/不祥事"),
    (r"株主優待.*廃止|株主優待.*改悪", -35, "優待廃止"),
    (r"自己株式の取得.*終了|取得状況|消却完了", -30, "自社株買い経過/終了"),
    (r"継続企業の前提", -60, "GC注記"),
]


def _hurst_vr(price_s: pd.Series, win: int = 90) -> float:
    lp = np.log(price_s.clip(lower=1e-4)).values[-win:]
    lags = np.array([2, 5, 10, 20])
    ll = np.log(lags)
    xc = ll - ll.mean()
    vq = np.array([np.var(lp[q:] - lp[:-q]) + 1e-12 for q in lags])
    y = 0.5 * np.log(vq)
    return float(np.clip(np.sum(xc * (y - y.mean())) / np.sum(xc ** 2), 0.10, 0.90))


def check_news_density() -> Dict[str, float]:
    out: Dict[str, float] = {}
    for th, q in NEWS_QUERIES.items():
        try:
            url = f"https://news.google.com/rss/search?q={urllib.parse.quote(q + ' when:7d')}&hl=ja&gl=JP&ceid=JP:ja"
            r = requests.get(url, timeout=8)
            items = ET.fromstring(r.content).findall(".//item")
            dates = []
            for it in items:
                pd_el = it.find("pubDate")
                if pd_el is not None and pd_el.text:
                    dates.append(email.utils.parsedate_to_datetime(pd_el.text).timestamp())
            if len(dates) >= 5:
                span_days = max((max(dates) - min(dates)) / 86400.0, 0.25)
                out[th] = round(len(dates) / span_days, 1)
            else:
                out[th] = round(float(len(dates)) / 7.0, 1)
        except Exception:
            out[th] = -1.0
    return out


# ==============================================================================
# 1. 日本株 短期高頻度スイング × 6大テーマ連想買い (6エンジン合算)
# ==============================================================================
def run_jp_short_term_engine(check_news: bool = True, save_log: bool = True) -> Dict:
    now_jst = datetime.now(JST).strftime("%Y-%m-%d %H:%M JST")
    all_tks = sorted(set(JP30) | {t for lst in THEMES.values() for t in lst} | {"^N225"})
    start_dt = (datetime.now() - timedelta(days=365)).strftime("%Y-%m-%d")

    raw = yf.download(all_tks, start=start_dt, auto_adjust=True, progress=False, threads=False)
    H = raw["High"].ffill()
    L = raw["Low"].ffill()
    C = raw["Close"].ffill()
    V = raw["Volume"].fillna(0.0)
    if getattr(C.index, "tz", None) is not None:
        for df_ in (H, L, C, V):
            df_.index = df_.index.tz_localize(None)

    valid_jp30 = [t for t in JP30 if t in C.columns and not C[t].dropna().empty]
    last_dt = str(C.index[-1].date())
    nk = C["^N225"].dropna()
    nk_hurst = _hurst_vr(nk, win=90)
    nk_vol20 = float(nk.pct_change().rolling(20).std().iloc[-1] * np.sqrt(252.0))
    nk_above_ma100 = bool(nk.iloc[-1] > nk.rolling(100).mean().iloc[-1])

    R = C.pct_change().replace([np.inf, -np.inf], 0.0).fillna(0.0)
    v20 = (R.rolling(20, min_periods=10).std() * np.sqrt(252.0)).clip(lower=0.10)
    ma100 = C.rolling(100, min_periods=50).mean()
    ibs = ((C - L) / (H - L).clip(lower=1e-6)).clip(0.0, 1.0)
    h5 = H.rolling(5, min_periods=5).max()
    l5 = L.rolling(5, min_periods=5).min()
    stoch5 = ((C - l5) / (h5 - l5).clip(lower=1e-6)).clip(0.0, 1.0)
    ret20 = C.pct_change(20)
    vol_rat = V / V.rolling(20, min_periods=10).mean().clip(lower=1.0)

    # 1) ST25_IBS5d
    c25 = (C[valid_jp30] > ma100[valid_jp30]) & (ibs[valid_jp30] < 0.20)
    rk25 = ibs[valid_jp30].where(c25).rank(axis=1, ascending=True)
    raw25 = (1.0 / v20[valid_jp30]).where(rk25 <= 5, 0.0)
    w25_1d = raw25.div(raw25.sum(axis=1).clip(lower=1.0), axis=0)
    w25 = sum(w25_1d.shift(k).fillna(0.0) for k in range(5)) / 5.0

    # 2) ST12_VolClm3d
    c12 = (ibs[valid_jp30] < 0.20) & (vol_rat[valid_jp30] > 1.3)
    raw12 = (1.0 / v20[valid_jp30]).where(c12, 0.0)
    w12_1d = raw12.div(raw12.sum(axis=1).clip(lower=1.0), axis=0)
    w12 = sum(w12_1d.shift(k).fillna(0.0) for k in range(3)) / 3.0

    # 3) ST30_Stoch5_5d
    c30 = (C[valid_jp30] > ma100[valid_jp30]) & (stoch5[valid_jp30] < 0.15)
    rk30 = stoch5[valid_jp30].where(c30).rank(axis=1, ascending=True)
    raw30 = (1.0 / v20[valid_jp30]).where(rk30 <= 5, 0.0)
    w30_1d = raw30.div(raw30.sum(axis=1).clip(lower=1.0), axis=0)
    w30 = sum(w30_1d.shift(k).fillna(0.0) for k in range(5)) / 5.0

    # 4) ST34_Mom20d_5d
    c34 = (C[valid_jp30] > ma100[valid_jp30]) & (ret20[valid_jp30] > 0.03)
    rk34 = ret20[valid_jp30].where(c34).rank(axis=1, ascending=False)
    raw34 = (1.0 / v20[valid_jp30]).where(rk34 <= 5, 0.0)
    w34_1d = raw34.div(raw34.sum(axis=1).clip(lower=1.0), axis=0)
    w34 = sum(w34_1d.shift(k).fillna(0.0) for k in range(5)) / 5.0

    # 5) TH6_ThemeLag5d
    th_tks = sorted({t for lst in THEMES.values() for t in lst if t in C.columns})
    w_th6_1d = pd.DataFrame(0.0, index=C.index, columns=th_tks)
    theme_burst_today: Dict[str, float] = {}
    theme_rel5_df = pd.DataFrame(index=C.index)

    for th, tks in THEMES.items():
        valid = [t for t in tks if t in C.columns and not C[t].dropna().empty]
        if not valid:
            continue
        burst = ((R[valid] > 0.01) & (vol_rat[valid] > 1.3)).mean(axis=1)
        theme_burst_today[th] = round(float(burst.iloc[-1]) * 100.0, 1)
        theme_rel5_df[th] = C[valid].pct_change(5).mean(axis=1) - C["^N225"].pct_change(5)
        rk_in = R[valid].rank(axis=1, ascending=True)
        for tk in valid:
            w_th6_1d[tk] += np.where((burst >= 0.40) & (rk_in[tk] <= 2), 0.5, 0.0)
    w_th6_1d = w_th6_1d.div(w_th6_1d.sum(axis=1).clip(lower=1.0), axis=0)
    w_th6 = sum(w_th6_1d.shift(k).fillna(0.0) for k in range(5)) / 5.0

    # 6) TH5_Top2Theme20
    rk_rel = theme_rel5_df.rank(axis=1, ascending=False)
    sig_th5 = ((rk_rel <= 2) & (theme_rel5_df > 0.01)).astype(float)
    sig_th5 = sig_th5.div(sig_th5.sum(axis=1).clip(lower=1.0), axis=0)
    w_th5_theme = sum(sig_th5.shift(k).fillna(0.0) for k in range(20)) / 20.0
    w_th5 = pd.DataFrame(0.0, index=C.index, columns=th_tks)
    for th, tks in THEMES.items():
        valid = [t for t in tks if t in C.columns and th in w_th5_theme.columns]
        for tk in valid:
            w_th5[tk] += w_th5_theme[th] / len(valid)

    engine_mats = {
        "ST25_IBS5d": w25, "ST12_VolClm3d": w12, "ST30_Stoch5_5d": w30,
        "ST34_Mom20d_5d": w34, "TH6_ThemeLag5d": w_th6, "TH5_Top2Theme20": w_th5,
    }
    new_1d_map = {
        "ST25_IBS5d": w25_1d, "ST12_VolClm3d": w12_1d, "ST30_Stoch5_5d": w30_1d,
        "ST34_Mom20d_5d": w34_1d, "TH6_ThemeLag5d": w_th6_1d,
    }

    net_w: Dict[str, float] = {}
    for ename, emat in engine_mats.items():
        ew = ENGINE_WEIGHTS[ename]
        for tk, val in emat.iloc[-1].items():
            if np.isfinite(val) and val > 1e-4:
                net_w[tk] = net_w.get(tk, 0.0) + ew * float(val)

    today_new_entries: Dict[str, List[str]] = {}
    for ename, dmat in new_1d_map.items():
        today_new_entries[ename] = [f"{tk[:-2]}({JP_NAMES.get(tk, '')})" for tk, v in dmat.iloc[-1].items() if np.isfinite(v) and v > 1e-4]

    # 前回ログから前回比率取得 (デッドバンド±1.5%判定用)
    prev_w: Dict[str, float] = {}
    if JP_SHORT_LOG_CSV.exists():
        try:
            old_df = pd.read_csv(JP_SHORT_LOG_CSV)
            if "net_weights_json" in old_df.columns and old_df["net_weights_json"].dropna().shape[0] > 0:
                prev_w = json.loads(str(old_df["net_weights_json"].dropna().iloc[-1]))
        except Exception:
            prev_w = {}

    invested = sum(net_w.values())
    cash_w = max(0.0, 1.0 - invested)
    net_w = {k: round(v, 4) for k, v in sorted(net_w.items(), key=lambda kv: kv[1], reverse=True) if v >= 0.008}
    news_dens = check_news_density() if check_news else {}

    # 全日本株ティッカーの最新終値(円)
    jp_prices_jpy = {}
    for tk in all_tks:
        if tk != "^N225" and tk in C.columns and not C[tk].dropna().empty:
            jp_prices_jpy[tk] = round(float(C[tk].dropna().iloc[-1]), 1)

    themes_view = []
    for th, rel5 in theme_rel5_df.iloc[-1].sort_values(ascending=False).items():
        themes_view.append({
            "theme": th,
            "rel5_pct": round(float(rel5) * 100.0, 2) if np.isfinite(rel5) else 0.0,
            "burst_pct": theme_burst_today.get(th, 0.0),
            "news_per_day": news_dens.get(th, -1.0),
            "is_burst": theme_burst_today.get(th, 0.0) >= 40.0,
        })

    orders_view = []
    deadband = 0.015
    all_show = list(net_w.keys()) + [k for k in prev_w if k not in net_w and prev_w[k] >= 0.01]
    for tk in all_show:
        cw = float(net_w.get(tk, 0.0))
        ow = float(prev_w.get(tk, 0.0))
        dw = cw - ow
        if cw < 0.008 and abs(dw) < deadband:
            continue
        act = "初回構築" if not prev_w else ("据置" if abs(dw) < deadband else ("BUY" if dw > 0 else "SELL"))
        orders_view.append({
            "ticker": tk, "code": tk[:-2], "name": JP_NAMES.get(tk, tk),
            "price_jpy": jp_prices_jpy.get(tk, 0.0),
            "weight": cw, "prev_weight": ow, "diff_weight": round(dw, 4),
            "action": act,
        })

    if save_log:
        row = {
            "timestamp_jst": now_jst, "data_date": last_dt,
            "n225_close": round(float(nk.iloc[-1]), 1), "n225_hurst_vr": round(nk_hurst, 3),
            "invested_w": round(invested, 4), "cash_w": round(cash_w, 4),
            "top_themes": ", ".join(f"{x['theme']}:{x['rel5_pct']:+.1f}%" for x in themes_view[:2]),
            "net_weights_json": json.dumps(net_w, ensure_ascii=False),
        }
        rdf = pd.DataFrame([row])
        if JP_SHORT_LOG_CSV.exists():
            old = pd.read_csv(JP_SHORT_LOG_CSV)
            old = old[old["data_date"].astype(str) != last_dt] if "data_date" in old.columns else old
            pd.concat([old, rdf], ignore_index=True).to_csv(JP_SHORT_LOG_CSV, index=False, encoding="utf-8-sig")
        else:
            rdf.to_csv(JP_SHORT_LOG_CSV, index=False, encoding="utf-8-sig")

        # ★ 全銘柄スコア記録 (将来の断面 RankIC 統計検証用・売買しなかった銘柄も含め全50社を記録)
        score_rows = []
        for tk in sorted(jp_prices_jpy.keys()):
            if tk not in C.columns:
                continue
            c_now = float(C[tk].iloc[-1])
            ibs_v = float(ibs[tk].iloc[-1]) if tk in ibs.columns and np.isfinite(ibs[tk].iloc[-1]) else np.nan
            st5_v = float(stoch5[tk].iloc[-1]) if tk in stoch5.columns and np.isfinite(stoch5[tk].iloc[-1]) else np.nan
            r20_v = float(ret20[tk].iloc[-1]) if tk in ret20.columns and np.isfinite(ret20[tk].iloc[-1]) else np.nan
            vr_v = float(vol_rat[tk].iloc[-1]) if tk in vol_rat.columns and np.isfinite(vol_rat[tk].iloc[-1]) else np.nan
            v20_v = float(v20[tk].iloc[-1]) if tk in v20.columns and np.isfinite(v20[tk].iloc[-1]) else np.nan
            score_rows.append({
                "timestamp_jst": now_jst, "data_date": last_dt,
                "ticker": tk, "code": tk[:-2], "name": JP_NAMES.get(tk, tk),
                "close_jpy": round(c_now, 1),
                "target_weight": round(float(net_w.get(tk, 0.0)), 5),
                "ibs": round(ibs_v, 4) if np.isfinite(ibs_v) else "",
                "stoch5": round(st5_v, 4) if np.isfinite(st5_v) else "",
                "ret20": round(r20_v, 4) if np.isfinite(r20_v) else "",
                "vol_ratio": round(vr_v, 3) if np.isfinite(vr_v) else "",
                "vol20_ann": round(v20_v, 4) if np.isfinite(v20_v) else "",
            })
        if score_rows:
            sdf = pd.DataFrame(score_rows)
            if JP_ALL_SCORES_CSV.exists():
                old_s = pd.read_csv(JP_ALL_SCORES_CSV)
                old_s = old_s[old_s["data_date"].astype(str) != last_dt] if "data_date" in old_s.columns else old_s
                pd.concat([old_s, sdf], ignore_index=True).to_csv(JP_ALL_SCORES_CSV, index=False, encoding="utf-8-sig")
            else:
                sdf.to_csv(JP_ALL_SCORES_CSV, index=False, encoding="utf-8-sig")

    # 読み取り専用: メタラベリング2次AI用の最新銘柄特徴量スナップショット (既存シグナルは一切変更しない)
    nk_ret5_now = float(nk.pct_change(5).iloc[-1]) if len(nk) > 6 and np.isfinite(nk.pct_change(5).iloc[-1]) else 0.0
    ret5_all = C.pct_change(5)
    dist_ma100_all = (C / ma100.clip(lower=1e-6)) - 1.0
    latest_stock_features = {}
    for tk, pw_v in net_w.items():
        if tk not in C.columns:
            continue
        n_act = sum(1.0 for emat in engine_mats.values() if tk in emat.columns and np.isfinite(emat[tk].iloc[-1]) and float(emat[tk].iloc[-1]) > 1e-4)
        def _safe(df_m, col):
            if col not in df_m.columns:
                return 0.0
            v = float(df_m[col].iloc[-1])
            return v if np.isfinite(v) else 0.0
        latest_stock_features[tk] = {
            "primary_w": float(pw_v),
            "n_engines": float(n_act),
            "ibs": _safe(ibs, tk),
            "stoch5": _safe(stoch5, tk),
            "ret1": _safe(R, tk),
            "ret5": _safe(ret5_all, tk),
            "ret20": _safe(ret20, tk),
            "vol20": _safe(v20, tk),
            "vol_rat": _safe(vol_rat, tk),
            "dist_ma100": _safe(dist_ma100_all, tk),
            "nk_ret5": nk_ret5_now,
            "nk_vol20": nk_vol20,
            "nk_above_ma100": 1.0 if nk_above_ma100 else 0.0,
        }

    return {
        "data_date": last_dt,
        "n225_close": round(float(nk.iloc[-1]), 1),
        "n225_above_ma100": nk_above_ma100,
        "n225_hurst_vr": round(nk_hurst, 3),
        "n225_vol20_pct": round(nk_vol20 * 100.0, 1),
        "invested_pct": round(invested * 100.0, 1),
        "cash_pct": round(cash_w * 100.0, 1),
        "net_weights": net_w,
        "orders": orders_view,
        "today_new_entries": today_new_entries,
        "themes": themes_view,
        "jp_prices_jpy": jp_prices_jpy,
        "jp_names": JP_NAMES,
        "latest_stock_features": latest_stock_features,
    }


# ==============================================================================
# 2. 東証TDnet 一次情報リアルタイム初動カタリスト・レーダー
# ==============================================================================
def _score_disclosure(title: str) -> Tuple[int, List[str]]:
    score, tags = 0, []
    for pat, pts, label in BULLISH_RULES:
        if re.search(pat, title):
            score += pts
            tags.append(f"+{label}")
    for pat, pts, label in BEARISH_PATTERNS:
        if re.search(pat, title):
            score += pts
            tags.append(f"-{label}")
    return score, tags


def _enrich_from_pdf(pdf_url: str, tags: List[str]) -> Tuple[int, str]:
    if not HAS_PYPDF or not pdf_url:
        return 0, ""
    try:
        r = requests.get(pdf_url, headers=TDNET_HEADERS, timeout=10)
        if r.status_code != 200:
            return 0, ""
        reader = PdfReader(io.BytesIO(r.content))
        txt = "\n".join((reader.pages[p].extract_text() or "") for p in range(min(2, len(reader.pages))))
        txt_clean = re.sub(r"\s+", " ", txt)
        bonus, notes = 0, []
        if any("自社株買い" in t for t in tags):
            m = re.search(r"割合[^0-9]{0,15}([0-9]+(?:\.[0-9]+)?)\s*[%％]", txt_clean)
            if m:
                pct = float(m.group(1))
                notes.append(f"発行済比 {pct:.2f}%")
                if pct >= 5.0:
                    bonus += 25
                elif pct >= 3.0:
                    bonus += 15
        if any("業績修正" in t or "上方修正" in t for t in tags):
            if re.search(r"下回る|下方修正|減額|赤字拡大", txt_clean):
                bonus -= 45
                notes.append("本文:下方示唆")
            elif re.search(r"上回る|上方修正|黒字転換|過去最高", txt_clean):
                bonus += 15
                notes.append("本文:上方/好調示唆")
            m_up = re.findall(r"(?:増減率|前回発表予想比)[^0-9+\-△▲]{0,20}([+＋]?[0-9]+(?:\.[0-9]+)?)\s*[%％]", txt_clean)
            if m_up:
                notes.append(f"記載率:{m_up[0]}%")
        return bonus, " / ".join(notes)
    except Exception:
        return 0, ""


def _fetch_tdnet_list(date_yyyymmdd: str, max_pages: int = 12) -> List[Dict]:
    items: List[Dict] = []
    for page in range(1, max_pages + 1):
        url = f"{TDNET_BASE}/I_list_{page:03d}_{date_yyyymmdd}.html"
        try:
            r = requests.get(url, headers=TDNET_HEADERS, timeout=10)
            if r.status_code != 200:
                break
            r.encoding = "utf-8"
        except Exception:
            break
        soup = BeautifulSoup(r.text, "html.parser")
        rows = soup.select("table#main-list-table tr")
        if not rows:
            break
        for tr in rows:
            t_el, c_el, n_el, ti_el = tr.select_one("td.kjTime"), tr.select_one("td.kjCode"), tr.select_one("td.kjName"), tr.select_one("td.kjTitle")
            if not (t_el and c_el and ti_el):
                continue
            tm = t_el.get_text(strip=True)
            raw_code = c_el.get_text(strip=True)
            code = raw_code[:4] if len(raw_code) == 5 and raw_code.endswith("0") else raw_code
            name = n_el.get_text(strip=True) if n_el else ""
            title = ti_el.get_text(strip=True)
            a_tag = ti_el.find("a")
            pdf_url = f"{TDNET_BASE}/{a_tag['href']}" if (a_tag and a_tag.get("href")) else ""
            items.append({
                "doc_key": f"{date_yyyymmdd}_{tm}_{code}_{title[:30]}",
                "date": date_yyyymmdd, "time": tm, "code": code, "name": name,
                "title": title, "pdf_url": pdf_url,
            })
    return items


def run_tdnet_catalyst_scan(min_score: int = 22, parse_pdf: bool = True, lookback_days: int = 4) -> Dict:
    """当日(休場日なら直近営業日へ最大4日遡及)のTDnet一次材料をスキャン＆PDF解析しログ蓄積"""
    now_jst = datetime.now(JST)
    scan_date = now_jst.strftime("%Y%m%d")
    raw_items: List[Dict] = []
    for d_off in range(lookback_days):
        cand_dt = (now_jst - timedelta(days=d_off)).strftime("%Y%m%d")
        got = _fetch_tdnet_list(cand_dt, max_pages=10)
        if got:
            scan_date = cand_dt
            raw_items = got
            break

    seen: Set[str] = set()
    if TDNET_LOG_CSV.exists():
        try:
            with TDNET_LOG_CSV.open("r", encoding="utf-8-sig", newline="") as f:
                for row in csv.DictReader(f):
                    if row.get("doc_key"):
                        seen.add(row["doc_key"])
        except Exception:
            pass

    hits: List[Dict] = []
    new_rows: List[Dict] = []
    pdf_checked = 0
    for it in raw_items:
        sc, tags = _score_disclosure(it["title"])
        if sc < min_score:
            continue
        pdf_note = ""
        if parse_pdf and pdf_checked < 20:
            bonus, pdf_note = _enrich_from_pdf(it["pdf_url"], tags)
            pdf_checked += 1
            sc += bonus
            if sc < min_score:
                continue
        tier = "S-TIER" if sc >= 45 else ("A-TIER" if sc >= 30 else "B-TIER")
        rec = {
            "timestamp_jst": now_jst.strftime("%Y-%m-%d %H:%M:%S"),
            "date": it["date"], "time": it["time"], "code": it["code"], "name": it["name"],
            "score": sc, "tier": tier, "tags": ", ".join(tags),
            "pdf_note": pdf_note, "title": it["title"], "pdf_url": it["pdf_url"],
            "doc_key": it["doc_key"],
        }
        hits.append(rec)
        if it["doc_key"] not in seen:
            seen.add(it["doc_key"])
            new_rows.append(rec)

    hits.sort(key=lambda x: (x["score"], x["time"]), reverse=True)

    if new_rows:
        exists = TDNET_LOG_CSV.exists()
        fields = ["timestamp_jst", "date", "time", "code", "name", "score", "tier", "tags", "pdf_note", "title", "pdf_url", "doc_key"]
        with TDNET_LOG_CSV.open("a", encoding="utf-8-sig", newline="") as f:
            w = csv.DictWriter(f, fieldnames=fields)
            if not exists:
                w.writeheader()
            for r in new_rows:
                w.writerow({k: r.get(k, "") for k in fields})

    return {
        "scan_date": f"{scan_date[:4]}-{scan_date[4:6]}-{scan_date[6:]}",
        "scanned_total": len(raw_items),
        "hits_count": len(hits),
        "new_hits_count": len(new_rows),
        "hits": hits[:30],
        "new_hits": new_rows[:15],
    }
