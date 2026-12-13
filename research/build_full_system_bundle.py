#!/usr/bin/env python3
"""
Crossandra 全システム 自己解凍バンドル ビルダー
  git 管理下の「実際に稼働しているソース一式」(engine/*, daily/weekly job, GitHub Actions,
  PWA(docs/), research/ 一式, 設定ファイル) を zlib+base64 で1ファイルへ封入し、
  SHA-256 マニフェスト付きの自己解凍スクリプト research/Crossandra_Full_System_Bundle.py を生成する。

生成物の使い方 (リポジトリ無しで全システムを再現):
  python Crossandra_Full_System_Bundle.py --list              # 収録ファイル一覧とハッシュ
  python Crossandra_Full_System_Bundle.py --extract ./restore # 全ファイルを復元 (ハッシュ検証つき)
  python Crossandra_Full_System_Bundle.py --verify  ./repo    # 既存ディレクトリがバンドルと完全一致か検証
  復元後: pip install -r requirements.txt ; python train_model.py ; python daily_job.py

ビルド: python research/build_full_system_bundle.py
"""
from __future__ import annotations

import base64
import hashlib
import json
import subprocess
import zlib
from datetime import datetime, timedelta, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
OUT = ROOT / "research" / "Crossandra_Full_System_Bundle.py"
EXCLUDE_SUFFIX = (".pkl", ".png", ".jpg", ".ico")
EXCLUDE_PREFIX = ("data/", "notebooks/")
EXCLUDE_EXACT = {"docs/data/latest.json", "research/Crossandra_Full_System_Bundle.py"}

TEMPLATE = '''#!/usr/bin/env python3
# ==============================================================================
# Crossandra Full System Bundle (自動生成: {built_at})
#   収録 {n_files} ファイル / 合計 {total_bytes:,} bytes / git commit {commit}
#   構成: 全19モデル(新V3.6-MiniAladdin 7 + HighOctane V3.3サテライト 2 + 旧モデル10) + Crossandra V3.5-A FX
#         + 自動売買ペーパートレーダー + 執行ラボV2.0 + 日曜ダッシュボード + 研究監査OS + スマホPWA + GitHub Actions + 理論書/失敗台帳
#   使い方: --list / --extract DIR / --verify DIR
# ==============================================================================
import argparse, base64, hashlib, json, sys, zlib
from pathlib import Path

MANIFEST = json.loads(r"""{manifest}""")
BLOBS = {{
{blobs}
}}


def _read(rel):
    return zlib.decompress(base64.b64decode(BLOBS[rel]))


def cmd_list():
    for m in MANIFEST:
        print(f"{{m['sha256'][:12]}}  {{m['bytes']:>8,}}  {{m['path']}}")
    print(f"-- {{len(MANIFEST)}} files")


def cmd_extract(dst):
    dst = Path(dst)
    for m in MANIFEST:
        data = _read(m["path"])
        if hashlib.sha256(data).hexdigest() != m["sha256"]:
            sys.exit(f"HASH MISMATCH: {{m['path']}}")
        p = dst / m["path"]
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_bytes(data)
    for d in ("data", "models", "docs/data"):
        (dst / d).mkdir(parents=True, exist_ok=True)
    print(f"Extracted {{len(MANIFEST)}} files -> {{dst.resolve()}} (all SHA-256 verified)")
    print("Next: pip install -r requirements.txt && python train_model.py && python daily_job.py")


def cmd_verify(src):
    src, bad = Path(src), 0
    for m in MANIFEST:
        p = src / m["path"]
        ok = p.exists() and hashlib.sha256(p.read_bytes()).hexdigest() == m["sha256"]
        if not ok:
            bad += 1
            print("DIFF/MISSING:", m["path"])
    print("VERIFY:", "ALL_MATCH" if bad == 0 else f"{{bad}} mismatches")
    sys.exit(0 if bad == 0 else 1)


if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    ap.add_argument("--list", action="store_true")
    ap.add_argument("--extract", metavar="DIR")
    ap.add_argument("--verify", metavar="DIR")
    a = ap.parse_args()
    if a.extract:
        cmd_extract(a.extract)
    elif a.verify:
        cmd_verify(a.verify)
    else:
        cmd_list()
'''


def tracked_files():
    out = subprocess.check_output(["git", "ls-files"], cwd=ROOT).decode("utf-8", "replace").splitlines()
    res = []
    for f in out:
        f = f.strip().strip('"')
        if not f or f in EXCLUDE_EXACT or f.startswith(EXCLUDE_PREFIX) or f.endswith(EXCLUDE_SUFFIX):
            continue
        if (ROOT / f).is_file():
            res.append(f)
    return sorted(res)


def main():
    files = tracked_files()
    manifest, blobs, total = [], [], 0
    for rel in files:
        data = (ROOT / rel).read_bytes()
        total += len(data)
        manifest.append({"path": rel, "bytes": len(data), "sha256": hashlib.sha256(data).hexdigest()})
        b64 = base64.b64encode(zlib.compress(data, 9)).decode("ascii")
        blobs.append(f'    {json.dumps(rel)}: "{b64}",')
    try:
        commit = subprocess.check_output(["git", "rev-parse", "--short=10", "HEAD"], cwd=ROOT).decode().strip()
    except Exception:
        commit = "unknown"
    built = datetime.now(timezone(timedelta(hours=9))).strftime("%Y-%m-%d %H:%M JST")
    src = TEMPLATE.format(
        built_at=built, n_files=len(files), total_bytes=total, commit=commit,
        manifest=json.dumps(manifest, ensure_ascii=False), blobs="\n".join(blobs),
    )
    OUT.write_text(src, encoding="utf-8")
    print(f"Built {OUT} | {len(files)} files | {total:,} bytes raw | {OUT.stat().st_size:,} bytes bundle")


if __name__ == "__main__":
    main()
