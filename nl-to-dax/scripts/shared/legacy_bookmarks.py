"""舊版本機書籤（config/bookmarks.json）遷移到 Server 用。

用法：
  python legacy_bookmarks.py export     列出全部舊書籤（含 DAX），供 Claude 逐筆呼叫 save_bookmark
  python legacy_bookmarks.py archive    把 bookmarks.json 改名為 bookmarks.migrated.json，之後不再提醒

書籤改由 Server 保存（MCP 工具 list_bookmarks / save_bookmark / delete_bookmark）之後，
本機只剩一次性的遷移需求，所以這支腳本只讀不寫：不新增、不修改任何書籤內容。
`archive` 只改名不刪除，遷移失敗的書籤仍可從備份檔找回。

stdout: JSON 摘要；stderr: 進度與錯誤訊息
"""

import json
import os
import sys

sys.stdout.reconfigure(encoding='utf-8')
sys.stderr.reconfigure(encoding='utf-8')

SKILL_ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
BOOKMARKS_PATH = os.path.join(SKILL_ROOT, "config", "bookmarks.json")
ARCHIVE_PATH = os.path.join(SKILL_ROOT, "config", "bookmarks.migrated.json")


def _load() -> dict:
    if not os.path.isfile(BOOKMARKS_PATH):
        return {}
    with open(BOOKMARKS_PATH, 'r', encoding='utf-8') as f:
        return json.load(f)


def summary() -> dict:
    """供 preflight 使用：只回筆數，不帶 DAX，避免每次對話開頭灌爆上下文。"""
    data = _load()
    return {"count": sum(len(entries) for entries in data.values())}


def cmd_export() -> dict:
    bookmarks = [
        {
            "pbi_config_id": model_key,
            "title":         name,
            "dax":           entry.get("dax"),
            "question":      entry.get("request"),
        }
        for model_key, entries in _load().items()
        for name, entry in entries.items()
    ]
    return {"success": True, "bookmarks": bookmarks}


def cmd_archive() -> dict:
    if not os.path.isfile(BOOKMARKS_PATH):
        return {"success": True, "archived": False}
    target = ARCHIVE_PATH
    n = 2
    while os.path.exists(target):   # 不覆蓋先前的備份
        target = os.path.join(SKILL_ROOT, "config", f"bookmarks.migrated.{n}.json")
        n += 1
    os.replace(BOOKMARKS_PATH, target)
    print(f"舊書籤已備份至 {target}", file=sys.stderr)
    return {"success": True, "archived": True, "archive_path": target}


def main() -> None:
    command = sys.argv[1] if len(sys.argv) > 1 else None
    if command == "export":
        result = cmd_export()
    elif command == "archive":
        result = cmd_archive()
    else:
        print(__doc__, file=sys.stderr)
        sys.exit(1)
    print(json.dumps(result, ensure_ascii=False))


if __name__ == "__main__":
    try:
        main()
    except Exception as e:
        print(f"錯誤：{e}", file=sys.stderr)
        print(json.dumps({"success": False, "error": str(e)}, ensure_ascii=False))
        sys.exit(1)
