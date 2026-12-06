# Google Drive 毎週自動アップロード設定ガイド（完全無料・3分で完了）

毎週日曜 07:00 JST に GitHub Actions (`weekly_drive.yml`) が自動でデータを取得し、以下の3ファイルをあなたの Google Drive へ自動上書き保存します：
- `マイドライブ/StockML_Lab/masters/live_paper_signal_log.csv`
- `マイドライブ/Crossandra_FX_Lab/masters/crossandra_v3_signal_history.csv`
- `マイドライブ/Crossandra_FX_Lab/masters/crossandra_v3_latest.json`

## 手順1: Google Apps Script (GAS) を1回だけデプロイ
1. ブラウザで https://script.google.com/ を開き、**「新しいプロジェクト」** をクリック
2. 中身をすべて消して、下のコードを丸ごと貼り付けて保存（Ctrl+S）：

```javascript
const SECRET_TOKEN = ""; // 任意（空のままでもOK。設定する場合はGitHub Secretsにも同じ文字列を入れる）

function getOrCreateFolderPath(pathStr) {
  let cur = DriveApp.getRootFolder();
  pathStr.split("/").filter(Boolean).forEach((name) => {
    const it = cur.getFoldersByName(name);
    cur = it.hasNext() ? it.next() : cur.createFolder(name);
  });
  return cur;
}

function doPost(e) {
  try {
    const data = JSON.parse(e.postData.contents);
    if (SECRET_TOKEN && data.secret !== SECRET_TOKEN) {
      return ContentService.createTextOutput("Unauthorized").setMimeType(ContentService.MimeType.TEXT);
    }
    (data.files || []).forEach((f) => {
      const folder = getOrCreateFolderPath(f.folder || "Crossandra_Backup");
      const existing = folder.getFilesByName(f.filename);
      while (existing.hasNext()) existing.next().setTrashed(true);
      folder.createFile(f.filename, f.content, f.mimeType || "text/plain");
    });
    return ContentService.createTextOutput("OK").setMimeType(ContentService.MimeType.TEXT);
  } catch (err) {
    return ContentService.createTextOutput("ERR: " + err.message).setMimeType(ContentService.MimeType.TEXT);
  }
}
```

3. 右上の **「デプロイ」→「新しいデプロイ」**
   - 種類の選択（歯車アイコン）→ **「ウェブアプリ」**
   - 次のユーザーとして実行：**「自分」**
   - アクセスできるユーザー：**「全員」**
   - **「デプロイ」** を押して権限を承認し、発行された **ウェブアプリのURL (`https://script.google.com/macros/s/.../exec`)** をコピー

## 手順2: GitHub Secrets にURLを登録
1. GitHub の `phionia/crossandra-app` → **`Settings`** → **`Secrets and variables`** → **`Actions`**
2. **`New repository secret`** をクリック：
   - Name: `GDRIVE_WEBHOOK_URL`
   - Secret: 手順1でコピーした URL を貼り付けて **`Add secret`**

これで完了です！あとは毎週日曜 07:00 JST に自動で Google Drive へ保存されます（`Actions → Crossandra Weekly Data & Google Drive Sync → Run workflow` で今すぐテストも可能）。
