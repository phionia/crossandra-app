# 📱 Crossandra モバイルアプリ＆毎朝自動通知 セットアップ手順書（完全無料・約10分）

Google Colab・Google Drive は **完全不要** です。
一度だけ設定すれば、**毎朝 07:30 JST に自動計算 → スマホ通知 → ホーム画面のアプリから1タップで保有更新** が永久に無料で動きます。

---

## Step 1: GitHub リポジトリ作成 & ファイルアップロード（3分）

1. [GitHub](https://github.com/) にログインし、右上の `+` → **New repository** を作成（例：`crossandra-app`）。
   - ※ GitHub Pages を無料プランで使う場合は **Public** に設定してください（個人情報・資産額はブラウザ内とDiscord通知にしか出ないよう設計済み。有料GitHub ProならPrivateでも可）。
2. このフォルダ `crossandra_app/` の中身すべて（`.github/`・`engine/`・`docs/`・`data/`・`daily_job.py`・`train_model.py`・`requirements.txt`）をリポジトリへプッシュまたはアップロードします。

---

## Step 2: スマホ専用アプリ（GitHub Pages）を有効化（1分）

1. GitHubリポジトリの **Settings** → 左メニュー **Pages** を開く。
2. **Build and deployment** の Source を `Deploy from a branch`、Branch を **`main`**、フォルダを **`/docs`** にして **Save**。
3. 1分ほど待つと上部にアプリURL（例：`https://あなたのID.github.io/crossandra-app/`）が表示されます！
4. **iPhoneでのホーム画面追加**: SafariでそのURLを開き、下の共有ボタン `□↑` → **「ホーム画面に追加」** を押すと、完全なネイティブアプリと同じ見た目（フルスクリーン＋下部4タブ）で使えます！

---

## Step 3: 毎朝の自動プッシュ通知（Discord推奨・2分）

### パターンA：Discord 通知（一番カンタン・完全無料）
1. Discordで自分だけの非公開サーバーを作成 → テキストチャンネルの歯車アイコン → **連携サービス → ウェブフック → 新しいウェブフック** → **ウェブフックURLをコピー**。
2. GitHubリポジトリの **Settings → Secrets and variables → Actions → New repository secret** を開き、以下を登録：
   - Name: `DISCORD_WEBHOOK_URL` / Secret: （コピーしたURL）
   - Name: `CROSSANDRA_APP_URL` / Secret: `https://あなたのID.github.io/crossandra-app/`（通知にアプリ直リンクが付きます）

### パターンB：LINE 通知（LINE Messaging API・月200通無料）
- LINE Developers でチャネルを作成し、GitHub Secrets に `LINE_CHANNEL_ACCESS_TOKEN` と `LINE_USER_ID` を登録するだけで自動切替されます（Discordと併用も可）。

---

## Step 4: 初回手動テスト実行（1分）

1. GitHubリポジトリの上部タブ **Actions** → 左の **Crossandra Daily Run & Notify** → **Run workflow** を押す。
2. 約40秒後に初回のFXモデル学習（`.pkl` 自動生成）＆最新データ計算が完了し、**スマホに最初の通知が届き、アプリ画面も最新リアル相場へ更新**されます！
3. 以降は何もしなくても **毎朝 07:30 JST** に自動実行・自動通知されます（さらに半年ごとに自動でFXモデルも再学習されます）。

---

## Step 5: スマホから「保有数」をGitHubと自動同期する（任意・2分）

- スマホだけで使う場合はそのまま **「保有」タブ → 数字を入力 → 保存** でスマホ内に即保存されます。
- さらに **「翌朝7:30の自動通知にも、スマホで更新した最新保有数を反映させたい」** 場合：
  1. GitHub右上のアイコン → **Settings → Developer settings → Personal access tokens → Fine-grained tokens → Generate new token**
  2. Repository access で `crossandra-app` のみ選択し、Permissions の **Contents** を `Read and write` にして発行。
  3. スマホアプリの **「設定」タブ → GitHub Cloud Sync** に `リポジトリ名` と `トークン` を1回だけ入力して保存！
  4. 以降は売買したあとに **「約定済にする」または「💾 保存」を1タップ** するだけで、GitHubの `data/holdings.json` が自動更新され、翌朝からの「全決済／一部決済／買い増し」通知が完璧に同期します！

---

## 将来、投資機能を増やしたいときの拡張構造

コードは将来の機能追加がしやすいように役割ごとに分離してあります：
- `engine/crossandra_engine.py`: 新しい戦略・指標・スクリーナーを追加する場所
- `docs/index.html` & `docs/app.js`: 新しいタブやカード（例：配当管理・新NISA枠カウンター・決算カレンダー・ウォッチリスト）を追加する場所
