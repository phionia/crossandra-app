# ==============================================================================
# 毎週日曜 自動データ取得・CSV蓄積 ＆ Google Drive 自動アップロード
#   - 毎週日曜 07:00 JST に GitHub Actions から自動実行
#   - 1) data/live_paper_signal_log.csv (4軸物理装甲・MOT・CTA_VT12・14本HRP・FX V3.0) 追記
#   - 2) data/crossandra_v3_signal_history.csv (FX V3.0 17特徴・Carry・月末・COT) 追記
#   - 3) GDRIVE_WEBHOOK_URL (無料GASウェブアプリ) が設定されていれば Google Drive へ自動保存!
# ==============================================================================

import json
import os
import sys
from datetime import datetime, timedelta, timezone
from pathlib import Path

import pandas as pd
import requests

ROOT_DIR = Path(__file__).resolve().parent
sys.path.insert(0, str(ROOT_DIR))

from engine.crossandra_engine import run_daily_pipeline

JST = timezone(timedelta(hours=9))
DATA_DIR = ROOT_DIR / "data"
DATA_DIR.mkdir(parents=True, exist_ok=True)

LIVE_LOG_CSV = DATA_DIR / "live_paper_signal_log.csv"
FX_V3_CSV = DATA_DIR / "crossandra_v3_signal_history.csv"
LATEST_JSON = ROOT_DIR / "docs" / "data" / "latest.json"


def _append_csv(path: Path, row: dict, dedup_col: str = "data_date"):
    new_df = pd.DataFrame([row])
    if path.exists():
        old_df = pd.read_csv(path)
        if dedup_col in old_df.columns:
            old_df = old_df[old_df[dedup_col].astype(str) != str(row[dedup_col])]
        out_df = pd.concat([old_df, new_df], ignore_index=True)
    else:
        out_df = new_df
    out_df.to_csv(path, index=False, encoding="utf-8-sig")
    print(f"[CSV Updated] {path} ({len(out_df)} rows)")


def upload_to_gdrive_webhook(files_payload: list) -> bool:
    webhook = os.environ.get("GDRIVE_WEBHOOK_URL", "").strip()
    if not webhook:
        print("[INFO] GDRIVE_WEBHOOK_URL 未設定のため Google Drive アップロードはスキップしました (GitHub側CSVには保存済)。")
        return False
    secret = os.environ.get("GDRIVE_WEBHOOK_SECRET", "").strip()
    ok_all = True
    batch_size = 4
    for i in range(0, len(files_payload), batch_size):
        batch = files_payload[i:i + batch_size]
        body = {"secret": secret, "files": batch}
        try:
            r = requests.post(webhook, json=body, timeout=60)
            print(f"[Google Drive Sync batch {i // batch_size + 1}] files={len(batch)} status={r.status_code} resp={r.text[:160]}")
            if r.status_code != 200:
                ok_all = False
        except Exception as e:
            print(f"[WARN] Google Drive Sync batch {i // batch_size + 1} failed (non-fatal): {e}")
            ok_all = False
    return ok_all


def run_weekly_sync():
    now_jst = datetime.now(JST).strftime("%Y-%m-%d %H:%M JST")
    payload, _ = run_daily_pipeline()

    v3 = payload.get("v3", {})
    arm = v3.get("armors", {})
    cta = v3.get("cta_vt12", {})
    hrp = v3.get("hrp14", {})
    fxp = v3.get("fx_v3_positions", {})
    fxr = v3.get("fx_v3_rules", {})
    mac = payload.get("macro", {})

    w_outer = float(arm.get("w_mot") if arm.get("w_mot") is not None else 1.0)
    w_us_final = float(arm.get("w_us_final") if arm.get("w_us_final") is not None else 1.0)
    w_er_n225 = float(arm.get("w_er_n225") if arm.get("w_er_n225") is not None else 1.0)
    w_p1_eff = round(0.35 * w_us_final * w_outer, 4)
    w_p2_eff = round(0.30 * w_us_final * w_outer, 4)
    w_p3_eff = round(0.15 * w_er_n225 * w_outer, 4)
    w_p4_eff = round(0.20 * w_outer, 4)
    w_cash_buffer = round(max(0.0, 1.0 - (w_p1_eff + w_p2_eff + w_p3_eff + w_p4_eff)), 4)

    top3_hrp = ", ".join(f"{k}:{v*100:.1f}%" for k, v in list(hrp.get("sleeve_weights", {}).items())[:3])

    # 1. live_paper_signal_log.csv (事前登録プロトコルと完全同一カラム)
    live_row = {
        "timestamp_jst": now_jst,
        "data_date": payload["market_date"],
        "usdjpy": mac.get("usdjpy"),
        "credit_z": arm.get("credit_z"),
        "vix_ratio": arm.get("vix_ratio"),
        "w_armor_2axis": arm.get("w_armor_2axis"),
        "w_spd": arm.get("w_spd"),
        "w_koop": arm.get("w_koop"),
        "hurst_spy": arm.get("hurst_spy"),
        "w_hurst_vr": arm.get("w_hurst_vr"),
        "w_nfci": arm.get("w_nfci"),
        "w_us_final": w_us_final,
        "mot_collapse": arm.get("mot_collapse"),
        "w_mot": w_outer,
        "w_p1_eff": w_p1_eff,
        "w_p2_eff": w_p2_eff,
        "w_p3_eff": w_p3_eff,
        "w_p4_eff": w_p4_eff,
        "w_cash_buffer": w_cash_buffer,
        "cta_alloc": json.dumps(cta.get("weights", {}), ensure_ascii=False),
        "hrp14_top3": top3_hrp,
        "net_etf_alloc_json": json.dumps(hrp.get("net_alloc", {}), ensure_ascii=False),
        "fx_usdjpy_net_pos": fxp.get("v3_full_jpy"),
    }
    _append_csv(LIVE_LOG_CSV, live_row, dedup_col="data_date")

    # 2. crossandra_v3_signal_history.csv (FX V3.0 専用ログ)
    fx_row = {
        "timestamp_jst": now_jst,
        "data_date": payload["market_date"],
        "usdjpy": mac.get("usdjpy"),
        "eurusd": mac.get("eurusd"),
        "vix": mac.get("vix"),
        "credit_z": arm.get("credit_z"),
        "jpy_z": mac.get("jpy_z"),
        "jpy_tail_brake": mac.get("jpy_tail_brake"),
        "v21_jpy_pos": fxp.get("v21_jpy"),
        "v3_simple_jpy": fxp.get("v3_simple_jpy"),
        "v3_full_jpy": fxp.get("v3_full_jpy"),
        "v21_eur_pos": fxp.get("v21_eur"),
        "g10_carry_sig": fxr.get("g10_carry_sig"),
        "eom_sig": fxr.get("eom_sig"),
        "cot_z": fxr.get("cot_z"),
        "cot_sig": fxr.get("cot_sig"),
    }
    _append_csv(FX_V3_CSV, fx_row, dedup_col="data_date")

    # 3. Google Drive 自動アップロード (StockML_Lab/masters & Crossandra_FX_Lab/masters へ自動振り分け)
    files_payload = [
        {
            "folder": "StockML_Lab/masters",
            "filename": "live_paper_signal_log.csv",
            "content": LIVE_LOG_CSV.read_text(encoding="utf-8-sig"),
            "mimeType": "text/csv",
        },
        {
            "folder": "Crossandra_FX_Lab/masters",
            "filename": "crossandra_v3_signal_history.csv",
            "content": FX_V3_CSV.read_text(encoding="utf-8-sig"),
            "mimeType": "text/csv",
        },
        {
            "folder": "Crossandra_FX_Lab/masters",
            "filename": "crossandra_v3_latest.json",
            "content": LATEST_JSON.read_text(encoding="utf-8"),
            "mimeType": "application/json",
        },
    ]
    for fname in ("paper_trades.csv", "paper_equity.csv", "jp_short_term_signal_log.csv", "jp_all_scores_log.csv", "v3_jp5_scores_log.csv", "tdnet_catalyst_log.csv", "pit_snapshots.jsonl", "health_log.jsonl", "weekly_research_report.md", "execution_lab_equity.csv", "execution_lab_trades.csv"):
        fpath = DATA_DIR / fname
        if fpath.exists():
            mime = "text/markdown" if fname.endswith(".md") else ("application/json" if fname.endswith(".jsonl") else "text/csv")
            files_payload.append({
                "folder": "StockML_Lab/masters",
                "filename": fname,
                "content": fpath.read_text(encoding="utf-8-sig"),
                "mimeType": mime,
            })
    for fname in ("latest_v3_signals.json", "signal_history_v3.csv", "signal_history_v3.jsonl", "live_trade_fills_v3.csv"):
        fpath = DATA_DIR / "live_v3" / fname
        if fpath.exists():
            mime = "application/json" if fname.endswith((".json", ".jsonl")) else "text/csv"
            files_payload.append({
                "folder": "StockML_Lab/live_v3",
                "filename": fname,
                "content": fpath.read_text(encoding="utf-8-sig"),
                "mimeType": mime,
            })
    research_dir = ROOT_DIR / "research"
    for fname in ("Crossandra_V3_System_Theory_and_Audit_Report.md", "formulas_and_trial_ledger.csv", "verify_crossandra_v3_theories.py", "replay_parity_audit.py", "crossandra_all_models_reconstruction.py", "build_full_system_bundle.py"):
        fpath = research_dir / fname
        if fpath.exists():
            mime = "text/markdown" if fname.endswith(".md") else ("text/csv" if fname.endswith(".csv") else "text/plain")
            files_payload.append({
                "folder": "StockML_Lab/research",
                "filename": fname,
                "content": fpath.read_text(encoding="utf-8-sig"),
                "mimeType": mime,
            })
    upload_to_gdrive_webhook(files_payload)


if __name__ == "__main__":
    run_weekly_sync()
