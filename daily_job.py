# ==============================================================================
# 毎朝自動実行 & スマホプッシュ通知 (Discord Webhook / LINE Messaging API 両対応)
# ==============================================================================

import os
import sys
import requests

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from engine.crossandra_engine import run_daily_pipeline, classify_trade_action


def _num(val, default=0.0):
    return default if val is None else float(val)


def _fmt(val, spec, na="--"):
    if val is None:
        return na
    try:
        return format(float(val), spec)
    except (TypeError, ValueError):
        return na


def build_notification_message(payload, cfg):
    strat_key = cfg.get("active_strategy", "v2_hrp")
    if strat_key not in payload["strategies"]:
        strat_key = "v2_hrp"
    strat = payload["strategies"][strat_key]
    alloc_tgt = strat["alloc"]
    is_boost = (strat["mode"] == "BOOST")
    cap = float(cfg.get("boost_capital_jpy", 100000) if is_boost else cfg.get("capital_jpy", 3000000))
    th = float(cfg.get("rebalance_threshold", 0.05))
    holdings = cfg.get("holdings", {})
    prices = payload["prices"]

    action_lines = []
    hold_names = []
    urgent_reasons = []
    for asset, tgt_w in alloc_tgt.items():
        if asset not in prices:
            continue
        unit_yen = prices[asset]["jpy_unit"]
        unit_lbl = prices[asset]["unit"]
        cur_qty = float(holdings.get(asset, 0.0))
        cur_w = (cur_qty * unit_yen) / max(cap, 1.0)
        tgt_qty = (tgt_w * cap) / max(unit_yen, 1e-6)
        diff_qty = tgt_qty - cur_qty
        diff_yen = diff_qty * unit_yen
        code, ja_label = classify_trade_action(cur_w, tgt_w, threshold=th)

        if code == "HOLD":
            hold_names.append(asset)
        else:
            if code in ("CLOSE_ALL", "REVERSE"):
                urgent_reasons.append(f"{asset}:{ja_label}")
            icon = "🔴" if code in ("CLOSE_ALL", "REVERSE") else ("🟠" if code == "TRIM" else "🟢")
            fmt = "+.2f" if unit_lbl == "万通貨" else ("+.1f" if unit_lbl == "株" else ("+.4f" if asset == "BTC" else "+.3f"))
            action_lines.append(f"{icon} **{asset}** {ja_label}: `{format(diff_qty, fmt)}{unit_lbl}` ({diff_yen:+,.0f}円)")

    rs = payload["risk_state"]
    rs_icon = "🟢" if rs["level"] == "ok" else ("🟡" if rs["level"] == "warn" else "🔴")
    m = payload["macro"]
    btc_tr = payload["triggers"]["BTC"]
    if rs["level"] == "danger":
        urgent_reasons.append("警戒モード発動")
    if not m["us3x_on"]:
        urgent_reasons.append("QQQ MA200割れ(3倍避難)")
    if _num(btc_tr.get("dist_stop"), -1.0) >= 0:
        urgent_reasons.append("BTC 3.5日撤退ライン割れ")
    app_url = os.environ.get("CROSSANDRA_APP_URL", "").strip()

    header_prefix = "🚨 【緊急アラート】" if urgent_reasons else "🌸 "
    lines = [
        f"{header_prefix}**{strat['name']}** ({payload['market_date']})",
        f"状態: {rs_icon} {rs['label']} | 資金: ¥{cap:,.0f} | USD/JPY: {m['usdjpy']}円 | VIX: {m['vix']}",
        "━━━━━━━━━━━━━━━━━━",
    ]
    if urgent_reasons:
        lines.append(f"🔥 **緊急トリガー**: {' / '.join(urgent_reasons)}")
    if action_lines:
        lines.append(f"⚡ **要アクション ({len(action_lines)}件)**")
        lines.extend(action_lines)
    else:
        lines.append("✅ **本日の売買アクションなし（全銘柄 維持OK）**")

    if hold_names:
        lines.append(f"✓ 放置OK: {', '.join(hold_names)}")

    lines.append("━━━━━━━━━━━━━━━━━━")
    lines.append(f"📌 QQQ vs MA200: {_fmt(m.get('qqq_dist_pct'), '+.1f')}% ({'ON' if m.get('us3x_on') else '避難'}) | BTC 4H撤退: ${_fmt(btc_tr.get('stop_3_5d'), ',.0f')} ({_fmt(btc_tr.get('dist_stop'), '+.1f')}%)")
    v3 = payload.get("v3")
    if v3:
        arm = v3.get("armors") or {}
        fxp = v3.get("fx_v3_positions") or {}
        fxr = v3.get("fx_v3_rules") or {}
        lines.append(
            f"🛡️ V3.0 4軸装甲: {_fmt(arm.get('w_us_final'), '.2f')} "
            f"(SPD:{_fmt(arm.get('w_spd'), '.2f')} / Koop:{_fmt(arm.get('w_koop'), '.2f')} / "
            f"H_VR:{_fmt(arm.get('w_hurst_vr'), '.2f')} / NFCI:{_fmt(arm.get('w_nfci'), '.2f')}) | MOT:{_fmt(arm.get('w_mot'), '.2f')}"
        )
        lines.append(
            f"💱 FX V3.0 USD/JPY: {_fmt(fxp.get('v3_full_jpy'), '+.2f')} "
            f"(V2.1:{_fmt(fxp.get('v21_jpy'), '+.2f')} / Carry:{_fmt(fxr.get('g10_carry_sig'), '.1f')} / COT:{_fmt(fxr.get('cot_z'), '+.1f')})"
        )
    pbs = payload.get("paper_bots", {})
    ra = payload.get("research_audit", {}) or {}
    hc = ra.get("daily_health", {}) or {}
    ec = ra.get("expectation_cone", {}) or {}
    sm = payload.get("stockml_v3", {}) or {}
    pi = sm.get("proprietary_indicators", {}) or {}
    al = sm.get("aladdin_risk", {}) or {}

    if hc:
        hc_st = hc.get("status", "OK")
        hc_icon = "🟢" if hc_st == "OK" else ("🟡" if hc_st == "WARN" else "🚨")
        lines.append(
            f"{hc_icon} **ヘルス**: `{hc_st}` (Code:`{hc.get('code_git_sha','--')}` | 遅延 US:{hc.get('us_lag_days',0)}d/JP:{hc.get('jp_lag_days',0)}d | 欠損 US:{hc.get('missing_us_count',0)}/JP:{hc.get('missing_jp_count',0)})"
        )
        if hc_st == "ALERT":
            urgent_reasons.append(f"ヘルス異常: {' / '.join(hc.get('issues', [])[:2])}")
    if al and pi:
        lines.append(
            f"🛡️ **Mini-Aladdin**: GCI `{pi.get('GCI_crisis_0_100', '--')}`({pi.get('GCI_regime', '--')}) | 1d 99%FHS-VaR `{_fmt(al.get('var99_1d_fhs_jpy', 0), '+,.0f')}円` | 加重N_eff `{al.get('effective_bets_rc_entropy', '--')}`"
        )
    if ec:
        ec_st = ec.get("status", "WARMUP")
        ec_icon = "🟢" if ec_st in ("OK", "WARMUP") else ("⚠️" if ec_st == "WARN" else "🚨")
        edet_st = (ra.get("sf_edet") or {}).get("status", "WARMUP")
        lines.append(f"{ec_icon} **期待レンジ(0.5x)**: `{ec_st}` | **SF-EDET**: `{edet_st}`" + (f" ({' / '.join(ec.get('alerts', [])[:2])})" if ec.get("alerts") else ""))
        if ec_st == "ALERT":
            urgent_reasons.append("期待レンジ下位5%割れ(要点検)")

    if pbs:
        tot_tr = sum(int(x.get("trades_today", 0)) for x in pbs.values())
        new_keys = ("stockml_v3_all", "stockml_v3_us_r04_cta", "stockml_v3_commod6", "stockml_v3_jp5", "stockml_v3_hrp14")
        sample_common = next((pbs[k] for k in new_keys if k in pbs and pbs[k].get("common_start_date")), None)
        if sample_common:
            c_hdr = f"共通期間 {sample_common['common_start_date']}〜{sample_common['common_end_date']} · 基準SPY {_fmt(sample_common.get('common_bench_ret_pct'), '+.2f')}%"
        else:
            c_hdr = f"全{len(pbs)}モデル稼働中"
        lines.append(f"🤖 **新V3.4-Hybrid 自動売買モニタ** ({c_hdr} | 本日計 {tot_tr}件約定)")
        for bk in new_keys:
            if bk in pbs:
                x = pbs[bk]
                if x.get("common_ret_pct") is not None:
                    lines.append(
                        f"  ・{x['label']}: {_fmt(x.get('common_ret_pct'), '+.2f')}% (対SPY {_fmt(x.get('common_alpha_vs_spy_pct'), '+.2f')}% / 通算 {_fmt(x.get('ret_pct'), '+.2f')}% / 約定{x.get('trades_today', 0)}件)"
                    )
                else:
                    lines.append(f"  ・{x['label']}: {_fmt(x.get('ret_pct'), '+.2f')}% (DD {_fmt(x.get('dd_pct'), '.1f')}% / 約定{x.get('trades_today', 0)}件)")
    td = payload.get("tdnet")
    if td and td.get("new_hits"):
        top_td = [h for h in td["new_hits"] if h["score"] >= 30][:4]
        if top_td:
            lines.append("⚡ **TDnet一次好材料 (新規検知)**")
            for h in top_td:
                lines.append(f"  ・[{h['tier']} {h['score']}] {h['code']} {h['name']} ({h['tags']}) {h['pdf_note']}")
    if app_url:
        lines.append(f"📱 スマホアプリを開く: {app_url}")
    return "\n".join(lines), bool(urgent_reasons)


def send_discord(message):
    webhook_url = os.environ.get("DISCORD_WEBHOOK_URL", "").strip()
    if not webhook_url:
        return False
    r = requests.post(webhook_url, json={"content": message}, timeout=15)
    print(f"[Discord Notify] status={r.status_code}")
    return r.status_code in (200, 204)


def send_line_messaging(message):
    token = os.environ.get("LINE_CHANNEL_ACCESS_TOKEN", "").strip()
    user_id = os.environ.get("LINE_USER_ID", "").strip()
    if not token or not user_id:
        return False
    plain_msg = message.replace("**", "").replace("`", "")
    r = requests.post(
        "https://api.line.me/v2/bot/message/push",
        headers={"Authorization": f"Bearer {token}", "Content-Type": "application/json"},
        json={"to": user_id, "messages": [{"type": "text", "text": plain_msg[:4900]}]},
        timeout=15,
    )
    print(f"[LINE Notify] status={r.status_code}")
    return r.status_code == 200


if __name__ == "__main__":
    payload, cfg = run_daily_pipeline()
    msg, is_urgent = build_notification_message(payload, cfg)
    print("\n" + msg + "\n")
    alert_only = bool(cfg.get("alert_only_notify", False)) or (os.environ.get("ALERT_ONLY_NOTIFY", "").lower() in ("1", "true", "yes"))
    if alert_only and not is_urgent:
        print("[INFO] 緊急アラートのみ通知モードがONかつ緊急イベントなしのため、プッシュ通知をスキップしました。")
    else:
        sent_d = send_discord(msg)
        sent_l = send_line_messaging(msg)
        if not sent_d and not sent_l:
            print("[INFO] 通知先環境変数 (DISCORD_WEBHOOK_URL / LINE_CHANNEL_ACCESS_TOKEN) 未設定のためコンソール出力のみ実行しました。")
