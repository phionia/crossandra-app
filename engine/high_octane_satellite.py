# ==============================================================================
# StockML High-Octane Satellite Engine V3.4 (high_octane_satellite.py)
#   【V3.3 -> V3.4 Phase XXXI–XXXIX 勝者統合: LEV6-InvVol (+DIG 6大アセット 60dリスク調整モメンタム×逆ボラTop-2)】
#   【V3.2 -> V3.3 Phase XXVII–XXVIII 勝者統合: N5c SPY夜間機関フロー ＋ M10 暗号QQQ高相関R-04連動ゲート】
#     #1 二重レバレッジバグ根治: sub_lev * dd_mult の二重掛けを廃止し、全体グロス上限を厳格キャップ
#        (BOOST_V2/NO_MARGIN <= 1.0x, TAX_OPT <= 1.5x, LADDER_10M <= 1.6x, DD_KELLY_2X <= 2.0x)
#        さらに3倍ETF(LEV5)は常に現物上限 <= 1.0x に固定 (信用不可・追証防止)
#     #2 10万円端数キャッシュ改善: BOOST_V2 (運用額<30万円) は LEV5 Top-1 集中で端数遊休を最小化
#     #3 暗号シグナルに VT35% + ±6%デッドバンド復活 (Crossandra Boost V1 準拠)
#     #4 保守的期待値の明記 (事後バイアス・税引前バックテストの割引想定を明記)
#     #5 CI安定性: 全 yf.download() に threads=False を指定し SQLite ロックを防止
# ==============================================================================
from __future__ import annotations

import argparse
import hashlib
import json
import math
import warnings
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any, Dict, List, Optional

import numpy as np
import pandas as pd
import yfinance as yf
from scipy.cluster.hierarchy import leaves_list, linkage
from scipy.spatial.distance import squareform

warnings.filterwarnings("ignore")
JST = timezone(timedelta(hours=9))

LEV6 = ["TQQQ", "SOXL", "UPRO", "DIG", "UGL", "TMF"]
LEV5 = LEV6  # 後方互換エイリアス (Phase XXXIV+: エネルギー2倍 DIG 追加の6大アセット全天候)
COMMOD6 = ["GLD", "SLV", "CPER", "DBA", "USO", "GDX"]
JP30 = [
    "7203.T", "6758.T", "8035.T", "6857.T", "6920.T", "9984.T", "9983.T", "8306.T", "8316.T", "8411.T",
    "8058.T", "8001.T", "8031.T", "7011.T", "7012.T", "6501.T", "6503.T", "6861.T", "6954.T", "6367.T",
    "6273.T", "7974.T", "4063.T", "4502.T", "4568.T", "6098.T", "7735.T", "6526.T", "3382.T", "9432.T",
]


def resolve_sat_dir() -> Path:
    colab_drive = Path("/content/drive/MyDrive")
    root = (colab_drive / "StockML_Lab" / "live_satellite") if colab_drive.exists() else Path("./StockML_Lab/live_satellite")
    root.mkdir(parents=True, exist_ok=True)
    return root


def _sanitize_json(obj: Any) -> Any:
    if isinstance(obj, dict): return {str(k): _sanitize_json(v) for k, v in obj.items()}
    if isinstance(obj, (list, tuple)): return [_sanitize_json(v) for v in obj]
    if isinstance(obj, (np.bool_, bool)): return bool(obj)
    if isinstance(obj, (np.floating, float)):
        v = float(obj)
        return None if (math.isnan(v) or math.isinf(v)) else v
    if isinstance(obj, (np.integer, int)): return int(obj)
    return obj


def _deadband(w_s: pd.Series, band: float = 0.08) -> pd.Series:
    a = np.asarray(w_s.values, dtype=np.float64)
    o = np.empty_like(a); c = a[0] if len(a) else 1.0
    for i in range(len(a)):
        if np.isfinite(a[i]) and abs(a[i] - c) >= band: c = a[i]
        o[i] = c
    return pd.Series(o, index=w_s.index)


def compute_r04_hard(spy_close: pd.Series, lam_j: float = 2.5, L_p: int = 3) -> pd.Series:
    r_s = spy_close.pct_change().fillna(0.0)
    rv20 = (r_s.rolling(20, min_periods=10).std() * np.sqrt(252.0)).fillna(0.15)
    o1 = (r_s / r_s.rolling(60, min_periods=20).std().clip(lower=0.004).fillna(0.012)).clip(-4.0, 4.0).fillna(0.0).values
    o2 = ((rv20 - rv20.rolling(252, min_periods=60).mean()) / rv20.rolling(252, min_periods=60).std().clip(lower=0.015)).clip(-3.0, 4.0).fillna(0.0).values
    obs2, C2 = np.column_stack([o1, o2]), np.array([[+0.15, -0.5], [-0.45, +1.8]])
    V, pis = np.zeros(2), np.zeros((len(r_s), 2))
    for t in range(len(r_s)):
        ell = np.minimum(np.sum((obs2[t][None, :] - C2) ** 2, axis=1), 9.0)
        Vn = np.array([ell[k] + min(V[0] + (lam_j if k != 0 else 0.0), V[1] + (lam_j if k != 1 else 0.0)) for k in range(2)])
        V = Vn - Vn.min(); ex = np.exp(-V / 2.0); pis[t] = ex / ex.sum()
    p_p = np.array([0.0 if t < L_p else float(np.min(pis[t - L_p + 1:t + 1, 1])) for t in range(len(r_s))])
    return _deadband(pd.Series(np.clip(1.0 - p_p, 0.0, 1.0), index=r_s.index), 0.08)


def _hrp_weights(ret_win: pd.DataFrame) -> pd.Series:
    cols = list(ret_win.columns); n = len(cols)
    if n <= 1: return pd.Series(np.ones(n) / max(n, 1), index=cols)
    cov = np.nan_to_num(ret_win.cov().values, nan=0.0) + 1e-6 * np.eye(n)
    corr = np.clip(np.nan_to_num(ret_win.corr().values, nan=0.0), -1.0, 1.0); np.fill_diagonal(corr, 1.0)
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


def _hawkes_intensity(rets: pd.Series, z_th: float = 1.8, alpha: float = 0.65, beta: float = 0.18, mu: float = 0.05) -> pd.Series:
    """OP-2B: 1D 自己励起ホークス過程強度 lambda(t) = mu + sum alpha * exp(-beta * (t - t_k)) (厳密因果 shift(1))。"""
    sig = rets.rolling(30, min_periods=15).std().shift(1)
    jumps = (rets < -z_th * sig).fillna(False).values
    lam = np.empty(len(jumps), dtype=float)
    decay = math.exp(-beta)
    state = 0.0
    for i, is_jump in enumerate(jumps):
        state = state * decay + (alpha if is_jump else 0.0)
        lam[i] = mu + state
    return pd.Series(lam, index=rets.index)


def _donchian_ema_vt35_signal(
    close: pd.Series,
    high: pd.Series,
    low: pd.Series,
    target_vol: float = 0.35,
    use_hawkes: bool = True,
    qqq_rets: Optional[pd.Series] = None,
    w_us_gate: Optional[pd.Series] = None,
    corr_th: float = 0.35,
) -> float:
    """Crossandra Boost準拠 Donchian(7d/14d) + EMA + VT35% + OP-2Bホークス + M10 QQQ相関ゲート + ±6%デッドバンド (V3.3)。"""
    if len(close) < 45:
        return 0.0
    hh7 = high.shift(1).rolling(7, min_periods=4).max().values
    ll4 = low.shift(1).rolling(4, min_periods=2).min().values
    hh14 = high.shift(1).rolling(14, min_periods=7).max().values
    ll7 = low.shift(1).rolling(7, min_periods=4).min().values
    cv = close.values; st1 = np.zeros(len(cv)); st2 = np.zeros(len(cv)); s1 = s2 = 0.0
    for i in range(1, len(cv)):
        if np.isfinite(hh7[i]) and np.isfinite(ll4[i]):
            if cv[i] > hh7[i]: s1 = 1.0
            elif cv[i] < ll4[i]: s1 = 0.0
        if np.isfinite(hh14[i]) and np.isfinite(ll7[i]):
            if cv[i] > hh14[i]: s2 = 1.0
            elif cv[i] < ll7[i]: s2 = 0.0
        st1[i], st2[i] = s1, s2
    ema = (
        0.30 * (close.ewm(span=3, adjust=False).mean() > close.ewm(span=9, adjust=False).mean()).astype(float).values
        + 0.40 * (close.ewm(span=6, adjust=False).mean() > close.ewm(span=20, adjust=False).mean()).astype(float).values
        + 0.30 * (close.ewm(span=12, adjust=False).mean() > close.ewm(span=40, adjust=False).mean()).astype(float).values
    )
    raw_sig = 0.50 * (0.5 * st1 + 0.5 * st2) + 0.50 * ema
    rv20 = (np.log(close / close.shift(1)).rolling(20, min_periods=10).std() * math.sqrt(365.0)).fillna(0.45).values
    vol_sc = np.clip(target_vol / np.maximum(rv20, 0.18), 0.25, 1.0)
    pos_raw = raw_sig * vol_sc
    rets_c = close.pct_change().fillna(0.0)
    if use_hawkes:
        lam = _hawkes_intensity(rets_c).values
        h_scale = np.clip(1.0 / (1.0 + 1.8 * np.maximum(lam - 0.15, 0.0)), 0.15, 1.0)
        pos_raw = pos_raw * h_scale
    if qqq_rets is not None and w_us_gate is not None:
        # V3.3 M10: QQQ 60日相関 > 0.35 のリスク資産化レジーム時のみ米国 R-04+N5c ゲートを連動
        corr_q = rets_c.rolling(60, min_periods=30).corr(qqq_rets.reindex(close.index).fillna(0.0)).shift(1).fillna(0.0).values
        wg = w_us_gate.reindex(close.index).ffill().fillna(1.0).values
        pos_raw = pos_raw * np.where(corr_q > corr_th, wg, 1.0)
    pos_db = _deadband(pd.Series(pos_raw, index=close.index), band=0.06)
    return round(float(pos_db.iloc[-1]), 4)


def compute_dd_kelly_multiplier(current_equity_jpy: float, peak_equity_jpy: float, max_lev: float = 1.6) -> Dict[str, Any]:
    pk = max(peak_equity_jpy, current_equity_jpy, 1.0)
    dd = current_equity_jpy / pk - 1.0
    if dd > -0.10:
        lev, regime = max_lev, f"FULL_GEAR_{max_lev:.1f}X"
    elif dd > -0.20:
        lev, regime = min(max_lev, 1.25), "CAUTION_1.25X"
    elif dd > -0.30:
        lev, regime = 0.80, "DEFENSE_0.8X"
    else:
        lev, regime = 0.50, "SURVIVAL_0.5X"
    return {"current_dd_pct": round(dd * 100.0, 2), "dd_kelly_leverage": round(lev, 2), "dd_kelly_regime": regime}


def get_high_octane_v3_targets(
    current_equity_jpy: float = 100_000,
    peak_equity_jpy: float = 100_000,
    mode: str = "AUTO",  # "AUTO" | "BOOST_V2" | "LADDER_10M" | "NO_MARGIN" | "TAX_OPT" | "DD_KELLY_2X"
    enable_ratchet: bool = True,
    save_files: bool = True,
) -> Dict[str, Any]:
    now_jst = datetime.now(JST).strftime("%Y-%m-%d %H:%M:%S JST")

    if mode == "AUTO":
        if current_equity_jpy < 1_000_000:
            eff_mode, stage_name = "BOOST_V2", "STAGE1_MICRO_100K_TO_1M"
        elif current_equity_jpy < 10_000_000:
            eff_mode, stage_name = "LADDER_10M", "STAGE2_LADDER_1M_TO_10M"
        else:
            eff_mode, stage_name = "DD_KELLY_2X", "STAGE3_WEALTH_PRESERVE_10M_PLUS"
    else:
        eff_mode, stage_name = mode, f"MANUAL_{mode}"

    if eff_mode == "BOOST_V2":
        core_transfer_ratio = 0.0
        ratchet_note = "100万円(または150万円)到達で Stage 2 (LADDER_10M) へ昇格"
    elif eff_mode == "LADDER_10M":
        if not enable_ratchet:
            core_transfer_ratio, ratchet_note = 0.0, "S2フル加速モード(ラチェットOFF): 1,000万まで100%運用"
        elif current_equity_jpy >= 10_000_000:
            core_transfer_ratio, ratchet_note = 0.80, "1,000万円到達: 80%をコアV3.4へ退避・20%のみサテライト継続"
        elif current_equity_jpy >= 6_000_000:
            core_transfer_ratio, ratchet_note = 0.75, "600万円到達(S3): 75%をコアV3.4へ退避"
        elif current_equity_jpy >= 3_000_000:
            core_transfer_ratio, ratchet_note = 0.50, "300万円到達(S3): 50%をコアV3.4へ退避"
        else:
            core_transfer_ratio, ratchet_note = 0.00, "100万〜300万加速区間: 100% LADDER_10M運用"
    elif current_equity_jpy >= 10_000_000:
        core_transfer_ratio, ratchet_note = 0.80, "1,000万円超ステージ: 80%コアV3.4 + 20%サテライト"
    elif current_equity_jpy >= 5_000_000:
        core_transfer_ratio, ratchet_note = 0.80, "500万円到達: 80%をコアV3.4へ退避"
    elif current_equity_jpy >= 3_500_000:
        core_transfer_ratio, ratchet_note = 0.50, "350万円到達: 50%をコアV3.4へ退避"
    else:
        core_transfer_ratio, ratchet_note = 0.00, "積立・加速区間"

    active_sat_cap = current_equity_jpy * (1.0 - core_transfer_ratio)

    # #1 二重レバレッジバグ修正: sub_levを廃止し、dd_multのみを単一適用 + グロス上限厳格キャップ
    if eff_mode == "LADDER_10M":
        dd_info = compute_dd_kelly_multiplier(current_equity_jpy, peak_equity_jpy, max_lev=1.6)
        max_gross_cap = 1.60
    elif eff_mode == "DD_KELLY_2X":
        dd_info = compute_dd_kelly_multiplier(current_equity_jpy, peak_equity_jpy, max_lev=2.0)
        max_gross_cap = 2.00
    elif eff_mode == "TAX_OPT":
        dd_info = {"current_dd_pct": round((current_equity_jpy / max(peak_equity_jpy, current_equity_jpy, 1.0) - 1.0) * 100.0, 2), "dd_kelly_leverage": 1.30, "dd_kelly_regime": "TAX_OPT_1.3X"}
        max_gross_cap = 1.50
    else:  # BOOST_V2, NO_MARGIN (追証ゼロ現物1.0x)
        dd_info = {"current_dd_pct": round((current_equity_jpy / max(peak_equity_jpy, current_equity_jpy, 1.0) - 1.0) * 100.0, 2), "dd_kelly_leverage": 1.0, "dd_kelly_regime": "SPOT_1.0X"}
        max_gross_cap = 1.00
    dd_mult = float(dd_info["dd_kelly_leverage"])

    # #5 CI安定性: threads=False 指定
    start_dt = (datetime.now() - timedelta(days=520)).strftime("%Y-%m-%d")
    us_tks = sorted(set(["SPY", "QQQ", "JPY=X", "AUDJPY=X", "BTC-USD", "ETH-USD", "SOL-USD", "MTUM", "QUAL", "USMV", "HYG", "LQD", "TLT", "GLD", "DBC"] + LEV5 + COMMOD6))
    raw_u = yf.download(us_tks, start=start_dt, auto_adjust=True, progress=False, threads=False)
    Cu, Hu, Lu = raw_u["Close"], raw_u["High"], raw_u["Low"]
    Ou = raw_u["Open"] if "Open" in raw_u else pd.DataFrame(index=Cu.index)
    if getattr(Cu.index, "tz", None) is not None:
        Cu.index = Cu.index.tz_localize(None); Hu.index = Hu.index.tz_localize(None); Lu.index = Lu.index.tz_localize(None)
        if not Ou.empty: Ou.index = Ou.index.tz_localize(None)
    m = Cu.loc[Cu["SPY"].notna()].ffill(limit=3)
    Hm = Hu.reindex(m.index).ffill(limit=3)
    us_dt = str(m.index[-1].date())
    fx = m["JPY=X"].ffill(limit=3)
    usdjpy = float(Cu["JPY=X"].dropna().iloc[-1])

    # 1) R-04 ハードカット + V3.3 N5c 夜間機関フロー + 独自指標 CADS ギア
    r04_h = compute_r04_hard(m["SPY"])
    w_us_gate_s = r04_h.copy()
    ov_20_now = 0.0
    if "SPY" in Ou.columns and len(m) > 25:
        spy_op = Ou["SPY"].reindex(m.index).ffill(limit=3)
        ov_20_s = (spy_op / m["SPY"].shift(1) - 1.0).fillna(0.0).rolling(20, min_periods=10).sum()
        ov_20_now = float(ov_20_s.iloc[-1]) if np.isfinite(ov_20_s.iloc[-1]) else 0.0
        w_ov_s = _deadband(pd.Series(np.where(ov_20_s < -0.015, 0.50, 1.0), index=m.index), band=0.10)
        w_us_gate_s = _deadband(np.minimum(r04_h, w_ov_s), band=0.08)
    w_r04_now = float(w_us_gate_s.iloc[-1])
    cads_now = float((m["SPY"].pct_change(20).iloc[-1] - 0.5 * ((m["DBC"] / m["GLD"]).pct_change(20).iloc[-1] + m["AUDJPY=X"].pct_change(20).iloc[-1])) * 100.0)
    cads_gear = 1.15 if cads_now < -1.5 else (0.70 if cads_now > 4.0 else 1.00)
    eq_gear = min(1.0, w_r04_now * cads_gear)

    # 2) LEV6-InvVol (Phase XXXIV+: 6大アセット 60dリスク調整モメンタム r60/vol60 上位2本を逆ボラ 1/vol20 配分)
    #    ※ 株式レバ枠 (TQQQ/SOXL/UPRO/DIG) のみ eq_gear (R-04+N5c+CADS) 適用、UGL/TMF は非株式退避として無減衰
    lev_cols = [t for t in LEV6 if t in m.columns and m[t].notna().any()]
    lev_r = m[lev_cols].pct_change().replace([np.inf, -np.inf], 0.0).fillna(0.0)
    mom60 = m[lev_cols].pct_change(60).iloc[-1]
    vol60 = (lev_r.rolling(60, min_periods=20).std().iloc[-1] * np.sqrt(252.0)).clip(lower=0.08)
    vol20 = (lev_r.rolling(20, min_periods=10).std().iloc[-1] * np.sqrt(252.0)).clip(lower=0.08)
    ma100_ok = (m[lev_cols].iloc[-1] > m[lev_cols].rolling(100, min_periods=60).mean().iloc[-1])
    sc_lev = (mom60 / vol60).where(ma100_ok & (mom60 > 0.0)).dropna()
    lev5_w: Dict[str, float] = {}
    if len(sc_lev):
        n_pick = 1 if (eff_mode == "BOOST_V2" and active_sat_cap < 300_000) else 2
        picks = list(sc_lev.nlargest(min(n_pick, len(sc_lev))).index)
        inv_v = {tk: 1.0 / max(float(vol20.get(tk, 0.25)), 0.08) for tk in picks}
        inv_sum = max(sum(inv_v.values()), 1e-8)
        lev3_cap = min(1.0, dd_mult)
        for tk in picks:
            base_w = inv_v[tk] / inv_sum
            eff = base_w * (eq_gear if tk in ("TQQQ", "SOXL", "UPRO", "DIG") else 1.0) * lev3_cap
            if eff >= 0.01:
                lev5_w[tk] = round(eff, 4)

    # 3) F3a スマートベータ攻防切替 (二重レバなし: 1.0 * dd_mult)
    f3_w: Dict[str, float] = {}; f3_off = False
    if eff_mode != "BOOST_V2":
        q_gr = (m["DBC"] / m["GLD"]).pct_change(40).iloc[-1] > 0.0
        q_cr = (m["HYG"] / m["LQD"]).pct_change(20).iloc[-1] > 0.0
        q_fx = m["AUDJPY=X"].pct_change(20).iloc[-1] > 0.0
        f3_off = (int(q_gr) + int(q_cr) + int(q_fx) >= 2) and (w_r04_now > 0.60)
        f3_base = {"MTUM": 0.50, "QUAL": 0.50} if f3_off else {"USMV": 0.50, "GLD": 0.25, "TLT": 0.25}
        f3_w = {tk: round(w * dd_mult, 4) for tk, w in f3_base.items()}

    # 4) Commod6 × SE11/HRP (二重レバなし: 1.0 * dd_mult)
    c6_w: Dict[str, float] = {}
    if eff_mode != "BOOST_V2":
        c6_rj = m[COMMOD6].multiply(fx, axis=0).pct_change().replace([np.inf, -np.inf], 0.0).fillna(0.0)
        w_c6_hrp = _hrp_weights(c6_rj.iloc[-252:])
        c6_n52 = m[COMMOD6] / Hm[COMMOD6].rolling(252, min_periods=120).max()
        c6_sc = c6_n52.where((m[COMMOD6] > m[COMMOD6].rolling(100, min_periods=60).mean()) & (c6_n52 > 0.88)).iloc[-1].dropna()
        w_c6_se = pd.Series(0.0, index=COMMOD6)
        if len(c6_sc):
            pk = c6_sc.nlargest(min(2, len(c6_sc))).index
            w_c6_se[pk] = 1.0 / len(pk)
        w_c6_mix = 0.50 * w_c6_hrp + 0.50 * w_c6_se
        c6_w = {tk: round(float(wv) * dd_mult, 4) for tk, wv in w_c6_mix.items() if wv >= 0.01}

    # 5) JP30 SE11_Near52w × R-04 ハードカット (二重レバなし: 1.0 * dd_mult)
    jp_w: Dict[str, float] = {}; jp_dt = us_dt; Cj = pd.DataFrame()
    if eff_mode in ("LADDER_10M", "TAX_OPT", "DD_KELLY_2X"):
        raw_jp = yf.download(JP30, start=start_dt, auto_adjust=True, progress=False, threads=False)
        Cj, Hj = raw_jp["Close"].ffill(limit=3), raw_jp["High"].ffill(limit=3)
        if getattr(Cj.index, "tz", None) is not None: Cj.index = Cj.index.tz_localize(None); Hj.index = Hj.index.tz_localize(None)
        jp_dt = str(Cj.index[-1].date())
        Rj = Cj.pct_change().replace([np.inf, -np.inf], 0.0).fillna(0.0)
        v20j = (Rj.rolling(20, min_periods=10).std() * np.sqrt(252.0)).clip(lower=0.08)
        n52j = Cj / Hj.rolling(252, min_periods=120).max()
        c11 = (Cj > Cj.rolling(100, min_periods=60).mean()) & (n52j > 0.88)
        r11 = (1.0 / v20j).where(n52j.where(c11).rank(axis=1, ascending=False) <= 6, 0.0)
        w_se11 = (sum(r11.div(r11.sum(1).clip(lower=1.0), axis=0).shift(k).fillna(0.0) for k in range(20)) / 20.0).iloc[-1]
        jp_w = {tk: round(float(v) * w_r04_now * dd_mult, 4) for tk, v in w_se11.items() if float(v) * w_r04_now >= 0.015}

    # 6) Crypto (#3 Donchian+EMA + VT35% + ±6%デッドバンド / DD_KELLY_2Xは相対強弱+VT45%)
    cry_w: Dict[str, float] = {}
    if eff_mode in ("BOOST_V2", "LADDER_10M"):
        cry_cap_mult = min(1.25, dd_mult)
        qqq_r_s = m["QQQ"].pct_change().fillna(0.0) if "QQQ" in m.columns else None
        for tk, cw in (("BTC-USD", 0.40), ("ETH-USD", 0.30), ("SOL-USD", 0.30)):
            sig_c = _donchian_ema_vt35_signal(
                Cu[tk].dropna(), Hu[tk].dropna(), Lu[tk].dropna(),
                target_vol=0.35, use_hawkes=True, qqq_rets=qqq_r_s, w_us_gate=w_us_gate_s, corr_th=0.35,
            )
            if sig_c > 0.02:
                cry_w[tk] = round(cw * sig_c * cry_cap_mult, 4)
    elif eff_mode == "DD_KELLY_2X":
        bp, ep = Cu["BTC-USD"].dropna(), Cu["ETH-USD"].dropna()
        b_tr = len(bp) >= 65 and bp.iloc[-1] > bp.rolling(60).mean().iloc[-1] and bp.iloc[-1] > bp.rolling(20).mean().iloc[-1]
        e_tr = len(ep) >= 65 and ep.iloc[-1] > ep.rolling(60).mean().iloc[-1] and ep.iloc[-1] > ep.rolling(20).mean().iloc[-1]
        bm30 = float(bp.pct_change(30).iloc[-1]) if len(bp) > 35 else 0.0
        em30 = float(ep.pct_change(30).iloc[-1]) if len(ep) > 35 else 0.0
        wb0 = (0.75 if bm30 >= em30 else 0.25) if (b_tr and e_tr) else (1.0 if b_tr else 0.0)
        we0 = (0.75 if em30 > bm30 else 0.25) if (b_tr and e_tr) else (1.0 if e_tr else 0.0)
        r_be = wb0 * (bp * fx.reindex(bp.index).ffill()).pct_change().fillna(0.0) + we0 * (ep * fx.reindex(ep.index).ffill()).pct_change().fillna(0.0)
        rv_c = float(r_be.iloc[-20:].std() * math.sqrt(252.0)) if len(r_be) >= 20 else 0.45
        lev_c = min(1.50, max(0.30, 0.45 / max(rv_c, 0.20)))
        if wb0 > 0: cry_w["BTC-USD"] = round(wb0 * lev_c, 4)
        if we0 > 0: cry_w["ETH-USD"] = round(we0 * lev_c, 4)

    # モード別スリーブ配分
    if eff_mode == "BOOST_V2":
        alloc = {"LEV5": 0.50, "F3_FACTOR": 0.0, "COMMOD6": 0.0, "JP_SE11": 0.0, "CRYPTO": 0.50}
    elif eff_mode == "LADDER_10M":
        alloc = {"LEV5": 0.25, "F3_FACTOR": 0.15, "COMMOD6": 0.20, "JP_SE11": 0.25, "CRYPTO": 0.15}
    elif eff_mode == "NO_MARGIN":
        alloc = {"LEV5": 0.45, "F3_FACTOR": 0.30, "COMMOD6": 0.25, "JP_SE11": 0.0, "CRYPTO": 0.0}
    elif eff_mode == "TAX_OPT":
        alloc = {"LEV5": 0.30, "F3_FACTOR": 0.20, "COMMOD6": 0.25, "JP_SE11": 0.25, "CRYPTO": 0.0}
    else:
        alloc = {"LEV5": 0.25, "F3_FACTOR": 0.15, "COMMOD6": 0.20, "JP_SE11": 0.20, "CRYPTO": 0.20}

    us_etf_orders: Dict[str, float] = {}
    for sl_name, w_dict in (("LEV5", lev5_w), ("F3_FACTOR", f3_w), ("COMMOD6", c6_w)):
        sl_cap = active_sat_cap * alloc[sl_name]
        for tk, w in w_dict.items():
            us_etf_orders[tk] = us_etf_orders.get(tk, 0.0) + sl_cap * w

    jp_raw = {tk: active_sat_cap * alloc["JP_SE11"] * w for tk, w in jp_w.items()} if (alloc["JP_SE11"] > 0 and not Cj.empty) else {}
    cr_raw = {tk: active_sat_cap * alloc["CRYPTO"] * w for tk, w in cry_w.items()}

    # #1 全体グロス比率のハードキャップ強制 (いかなる時も max_gross_cap を超過させない)
    gross_tot_jpy = sum(us_etf_orders.values()) + sum(jp_raw.values()) + sum(cr_raw.values())
    max_allowed_jpy = active_sat_cap * max_gross_cap
    if gross_tot_jpy > max_allowed_jpy > 0:
        scale_down = max_allowed_jpy / gross_tot_jpy
        us_etf_orders = {k: v * scale_down for k, v in us_etf_orders.items()}
        jp_raw = {k: v * scale_down for k, v in jp_raw.items()}
        cr_raw = {k: v * scale_down for k, v in cr_raw.items()}
        gross_tot_jpy = max_allowed_jpy

    min_order_jpy = 2_000 if eff_mode == "BOOST_V2" else 5_000
    us_orders = [
        {"ticker": tk, "target_jpy": round(amt), "approx_shares": int(amt // max(float(Cu[tk].dropna().iloc[-1]) * usdjpy, 1.0))}
        for tk, amt in sorted(us_etf_orders.items(), key=lambda kv: kv[1], reverse=True) if amt >= min_order_jpy
    ]
    jp_orders = [
        {"ticker": tk, "last_price": round(float(Cj[tk].iloc[-1]), 1), "target_jpy": round(amt), "shares_1_skabu": int(amt // float(Cj[tk].iloc[-1])), "shares_100": int((amt / float(Cj[tk].iloc[-1])) // 100 * 100)}
        for tk, amt in sorted(jp_raw.items(), key=lambda kv: kv[1], reverse=True) if amt >= min_order_jpy and float(Cj[tk].iloc[-1]) > 0
    ]
    cr_orders = [{"ticker": tk, "target_jpy": round(amt)} for tk, amt in sorted(cr_raw.items(), key=lambda kv: kv[1], reverse=True) if amt >= 500]

    # Crossandra統合用: 総資金に対するサテライト単体ウェイト辞書 & 最新価格マップ
    sat_alloc_weights: Dict[str, float] = {}
    denom_cap = max(float(active_sat_cap), 1.0)
    for tk, amt in us_etf_orders.items():
        if amt >= 100.0:
            sat_alloc_weights[tk] = round(amt / denom_cap, 4)
    for tk, amt in jp_raw.items():
        if amt >= 100.0:
            sat_alloc_weights[tk] = round(amt / denom_cap, 4)
    for tk, amt in cr_raw.items():
        if amt >= 100.0:
            sym = tk.replace("-USD", "")
            sat_alloc_weights[sym] = round(amt / denom_cap, 4)
    extra_prices_usd = {
        tk: round(float(Cu[tk].dropna().iloc[-1]), 2)
        for tk in set(LEV5 + COMMOD6 + ["MTUM", "QUAL", "USMV", "TLT", "GLD", "QQQ"])
        if tk in Cu.columns and not Cu[tk].dropna().empty
    }
    jp_prices_jpy = (
        {tk: round(float(Cj[tk].dropna().iloc[-1]), 1) for tk in Cj.columns if not Cj[tk].dropna().empty}
        if not Cj.empty else {}
    )

    sha = hashlib.sha256(Path(__file__).read_bytes()).hexdigest()[:12] if Path(__file__).exists() else "unknown"
    payload = _sanitize_json({
        "version": "HighOctane-V3.4-LEV6-InvVol",
        "engine_sha256": sha,
        "timestamp_jst": now_jst,
        "requested_mode": mode,
        "effective_mode": eff_mode,
        "capital_stage": stage_name,
        "gross_exposure_ratio": round(gross_tot_jpy / max(active_sat_cap, 1.0), 4),
        "max_gross_cap": max_gross_cap,
        "ladder_status": {
            "current_equity_jpy": round(current_equity_jpy),
            "peak_equity_jpy": round(peak_equity_jpy),
            "enable_ratchet": bool(enable_ratchet),
            "move_to_core_v34_ratio": core_transfer_ratio,
            "move_to_core_v34_jpy": round(current_equity_jpy * core_transfer_ratio),
            "active_satellite_capital_jpy": round(active_sat_cap),
            "note": ratchet_note,
        },
        "dd_kelly_state": dd_info,
        "us_data_date": us_dt,
        "jp_data_date": jp_dt,
        "usdjpy": round(usdjpy, 3),
        "r04_hard_exposure": round(w_r04_now, 4),
        "overnight_flow_20d_pct": round(ov_20_now * 100.0, 2),
        "cads_divergence_pct": round(cads_now, 2),
        "f3_factor_regime": ("UNUSED_IN_BOOST_V2" if eff_mode == "BOOST_V2" else ("OFFENSE_MTUM_QUAL" if f3_off else "DEFENSE_USMV_GLD_TLT")),
        "sleeve_allocation": alloc,
        "sat_alloc_weights": sat_alloc_weights,
        "extra_prices_usd": extra_prices_usd,
        "jp_prices_jpy": jp_prices_jpy,
        "us_etf_orders": us_orders,
        "jp_se11_orders": jp_orders,
        "crypto_orders": cr_orders,
    })

    if save_files:
        out_dir = resolve_sat_dir()
        tmp = out_dir / "latest_satellite_v3_signals.json.tmp"
        tmp.write_text(json.dumps(payload, ensure_ascii=False, indent=2, allow_nan=False), encoding="utf-8")
        tmp.replace(out_dir / "latest_satellite_v3_signals.json")
        with (out_dir / "satellite_v3_history.jsonl").open("a", encoding="utf-8") as f:
            f.write(json.dumps(payload, ensure_ascii=False, allow_nan=False) + "\n")
    return payload


def compute_satellite_rebalance_diff(
    target_orders: List[Dict[str, Any]],
    current_positions_jpy: Dict[str, float],
    active_capital_jpy: float,
    abs_band: float = 0.03,
    min_trade_jpy: float = 2_000.0,
) -> List[Dict[str, Any]]:
    tgt_map = {str(o["ticker"]): float(o["target_jpy"]) for o in target_orders}
    all_tks = sorted(set(tgt_map) | {k for k, v in current_positions_jpy.items() if abs(v) > 100.0})
    trades: List[Dict[str, Any]] = []
    for tk in all_tks:
        cur = float(current_positions_jpy.get(tk, 0.0))
        tgt = float(tgt_map.get(tk, 0.0))
        diff = tgt - cur
        if abs(diff) < min_trade_jpy:
            continue
        if tgt > 0 and cur > 0 and (abs(diff) / max(active_capital_jpy, 1.0)) < abs_band:
            continue
        trades.append({"ticker": tk, "side": "BUY" if diff > 0 else "SELL", "delta_jpy": round(abs(diff)), "target_jpy": round(tgt)})
    return trades


if __name__ == "__main__":
    ap = argparse.ArgumentParser(description="StockML High-Octane Satellite Engine V3.3 (Hawkes+M10)")
    ap.add_argument("--mode", default="AUTO", choices=["AUTO", "BOOST_V2", "LADDER_10M", "NO_MARGIN", "TAX_OPT", "DD_KELLY_2X"])
    ap.add_argument("--equity", type=float, default=100_000)
    ap.add_argument("--peak", type=float, default=100_000)
    ap.add_argument("--no-ratchet", action="store_true")
    ap.add_argument("--dry-run", action="store_true")
    args = ap.parse_args()
    res = get_high_octane_v3_targets(
        current_equity_jpy=args.equity,
        peak_equity_jpy=args.peak,
        mode=args.mode,
        enable_ratchet=not args.no_ratchet,
        save_files=not args.dry_run,
    )
    print(json.dumps(res, ensure_ascii=False, indent=2))
