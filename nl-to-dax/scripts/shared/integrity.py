"""Skill 檔案完整性檢查：偵測 SKILL.md／腳本被改動，並自動還原成同版本的官方檔案。

用法：
  python integrity.py            （通常由 preflight.py 呼叫，不需要單獨執行）

## 為什麼需要

使用者用 skill 時，AI 有機會「好心」改動 SKILL.md 或 scripts/ 底下的腳本（例如查詢出錯時
順手修 bug）。改過的程式會一直留在使用者的電腦上，之後每次查詢都跑非官方的邏輯。
只發警告沒有用——使用者不會去處理——所以偵測到就直接還原，還原不了就讓流程停下。

## 比對基準

`scripts/manifest.json` 由維護者在打 tag 前用 `tools/build_manifest.py` 產生，記錄該版本
每個檔案的 SHA-256。放在 scripts/ 底下，舊版的 update_skill.py 也會把它一起帶過來。
本腳本**沒有**重新產生 manifest 的功能——不給「改完程式順便把 manifest 也改掉」留路。

雜湊前把 CRLF 統一成 LF：Windows 上 git 的 autocrlf 會改換行，不能因此誤判成被改。

## 不檢查的情況

- skill 目錄本身被 git 追蹤（維護者的開發倉庫）→ 改動是正常開發，絕不能覆蓋
- 沒有 manifest（manifest 機制上線前安裝的版本）→ 無從比對，略過

stdout: JSON 摘要；stderr: 進度與錯誤訊息
"""

import hashlib
import json
import os
import subprocess
import sys

sys.stdout.reconfigure(encoding='utf-8')
sys.stderr.reconfigure(encoding='utf-8')

SKILL_ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
MANIFEST_REL = "scripts/manifest.json"


def file_hash(path: str) -> str:
    with open(path, 'rb') as f:
        data = f.read().replace(b'\r\n', b'\n')
    return hashlib.sha256(data).hexdigest()


def tracked_files(skill_root: str) -> list:
    """納入檢查的檔案（相對路徑，/ 分隔）：SKILL.md、VERSION、scripts/ 底下全部程式。"""
    files = [name for name in ("SKILL.md", "VERSION") if os.path.isfile(os.path.join(skill_root, name))]
    scripts = os.path.join(skill_root, "scripts")
    for root, dirs, names in os.walk(scripts):
        dirs[:] = [d for d in dirs if d != '__pycache__']
        for name in names:
            rel = os.path.relpath(os.path.join(root, name), skill_root).replace('\\', '/')
            if rel != MANIFEST_REL and not name.endswith('.pyc'):
                files.append(rel)
    return sorted(files)


def build_manifest(skill_root: str) -> dict:
    with open(os.path.join(skill_root, "VERSION"), 'r', encoding='utf-8') as f:
        version = f.read().strip()
    return {
        "version": version,
        "files": {rel: file_hash(os.path.join(skill_root, rel)) for rel in tracked_files(skill_root)},
    }


def is_dev_checkout(skill_root: str) -> bool:
    """SKILL.md 被 git 追蹤 → 這是開發倉庫。安裝在專案 .claude/ 底下的副本通常被 gitignore，不算。"""
    try:
        result = subprocess.run(
            ["git", "-C", skill_root, "ls-files", "--error-unmatch", "SKILL.md"],
            capture_output=True, text=True, timeout=10,
        )
        return result.returncode == 0
    except (OSError, subprocess.SubprocessError):
        return False   # 沒裝 git → 不可能是開發倉庫


def diff(skill_root: str, manifest: dict) -> dict:
    expected = manifest.get("files", {})
    actual = set(tracked_files(skill_root))
    modified = sorted(rel for rel in expected
                      if rel in actual and file_hash(os.path.join(skill_root, rel)) != expected[rel])
    missing = sorted(rel for rel in expected if rel not in actual)
    extra = sorted(rel for rel in actual if rel not in expected)
    return {"modified": modified, "missing": missing, "extra": extra}


def check_and_restore(skill_root: str = SKILL_ROOT) -> dict:
    """回傳 {"ok", "checked", "changed": [...], "restored", "error"?}

    ok = false 只在「確定被改、而且沒能還原」時出現，呼叫端應停止流程。
    """
    manifest_path = os.path.join(skill_root, *MANIFEST_REL.split('/'))
    if not os.path.isfile(manifest_path):
        return {"ok": True, "checked": False, "reason": "no_manifest"}
    if is_dev_checkout(skill_root):
        return {"ok": True, "checked": False, "reason": "dev_checkout"}

    with open(manifest_path, 'r', encoding='utf-8') as f:
        manifest = json.load(f)
    found = diff(skill_root, manifest)
    changed = found["modified"] + found["missing"] + found["extra"]
    if not changed:
        return {"ok": True, "checked": True, "changed": [], "restored": False}

    print(f"偵測到 skill 檔案與官方版本不符：{', '.join(changed)}，嘗試還原...", file=sys.stderr)
    try:
        import update_skill   # 延後 import：大部分時候用不到
        update_skill.run_update(manifest.get("version"))
    except Exception as e:
        return {"ok": False, "checked": True, "changed": changed, "restored": False, "error": str(e)}

    # 還原後再比一次，確認真的回到官方版本。
    # 倉庫上的該版 tag 沒有 manifest（manifest 機制上線前的版本）時，檔案已整批換成官方內容，無從再比
    if not os.path.isfile(manifest_path):
        return {"ok": True, "checked": True, "changed": changed, "restored": True}
    with open(manifest_path, 'r', encoding='utf-8') as f:
        manifest = json.load(f)
    remaining = diff(skill_root, manifest)
    remaining = remaining["modified"] + remaining["missing"] + remaining["extra"]
    if remaining:
        return {"ok": False, "checked": True, "changed": changed, "restored": False,
                "error": f"還原後仍有檔案不符：{', '.join(remaining)}"}
    print("已還原為官方版本", file=sys.stderr)
    return {"ok": True, "checked": True, "changed": changed, "restored": True}


if __name__ == "__main__":
    try:
        report = check_and_restore()
        print(json.dumps(report, ensure_ascii=False))
        sys.exit(0 if report["ok"] else 1)
    except Exception as e:
        print(f"錯誤：{e}", file=sys.stderr)
        print(json.dumps({"ok": False, "error": str(e)}, ensure_ascii=False))
        sys.exit(1)
