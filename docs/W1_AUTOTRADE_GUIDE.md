# W1 本番 1時間足 自動売買（ペーパー）運用ガイド

## 概要
- エンジン: `engine/w1_realtime_1h_signal_engine.py`（Phase LXII ゼロリーク確定仕様）
- 自動実行: `.github/workflows/w1_hourly.yml`（毎時05分 UTC、確定1時間足のみ使用）
- 構成: FamA 70%（USD/JPY・Gold・ETH・BTC 一律シンプル1h初動爆発）＋ Overnight Drift 15%（SPY/QQQ/GLD）＋ RSI2 15%（SPY/QQQ/IWM）

## 自動で記録されるファイル（`data/w1_live/`）
| ファイル | 内容 |
| --- | --- |
| `w1_latest_signals.json` | 最新シグナル・建値・+2.5ATR利確価格・EMA20撤退ライン・推奨ロット |
| `w1_signal_history.csv` | 毎時のシグナル履歴 |
| `w1_paper_state.json` | ペーパー口座の現在保有・資産 |
| `w1_paper_trades.csv` | 自動約定ログ（リバランス差分） |
| `w1_paper_equity.csv` | 資産推移（損益・コスト・累積リターン） |

## 通知
- リポジトリ Secrets に `DISCORD_WEBHOOK_URL` を設定すると、新規エントリー／決済発生時と毎日07:00 JSTに通知。

## 手動実行
- GitHub → Actions → 「W1 Hourly 1h Signal & Paper Auto-Trade」→ Run workflow（元本・目標ボラ指定可）
- ローカル: `python engine/w1_realtime_1h_signal_engine.py --capital-jpy 1000000 --target-vol 0.30 --paper`

## 運用ルール（必須）
1. 最初の3ヶ月はペーパー（目標ボラ30%）で実測SRを確認。後半OOS基準 SR +2.0 前後が出るかを検証。
2. 実弾移行後も Event Guard（米CPI・雇用統計・FOMC・日銀の発表1h前〜15分後は新規見送り）を厳守。
3. 暗号は必ず Maker 指値（Post-Only）。成行ではエッジが消える。
4. 実ブローカー発注（OANDA / Bybit 等のAPI）はペーパー実測確認後に別途接続する（APIキーは Secrets 管理）。

## 注意
- GitHub Actions の cron は数分〜十数分遅延することがある。1時間足戦略なので許容範囲。
- 本ペーパー損益は終値ベースの近似（スリッページ・Funding未反映）。
