"""把 nl-to-dax 查詢腳本的執行權限加進 Claude Code 的使用者設定檔。

用法：
  python add_permissions.py [--settings-path <settings.json 路徑>]

預設寫入 ~/.claude/settings.json（使用者層級：CLI、VS Code、Desktop 的 Code 分頁共用同一份）。
專案層級的 .claude/settings.json 在未信任的資料夾不會載入，所以不寫那裡。

**只能在使用者明確同意後執行**——SKILL.md 會先詢問使用者，取得同意才呼叫本腳本。
AI 自行決定替自己加權限，Claude Code 的 auto mode 分類器也會擋下（Auto-Mode Bypass）。

只做最小變更：
  - 只在 permissions.allow 追加缺少的規則，其餘設定原封不動；已存在的規則不重複加
  - 寫入前備份原檔（settings.json.bak-nl-to-dax），以暫存檔 + os.replace 寫入，不會留下寫一半的檔案
  - 原檔不是合法 JSON 時直接報錯、不動檔案——那是使用者自己的設定，不能猜

stdout: JSON 摘要；stderr: 進度與錯誤訊息。
"""

import argparse
import json
import os
import shutil
import sys

sys.stdout.reconfigure(encoding='utf-8')
sys.stderr.reconfigure(encoding='utf-8')

# 與 SKILL.md、README 列出的規則一致；`.py` 後面不能有空格，否則路徑帶雙引號時比對不到
RULES = [
    "Bash(python *execute_dax_query.py*)",
    "Bash(python3 *execute_dax_query.py*)",
    "PowerShell(python *execute_dax_query.py*)",
    "PowerShell(python3 *execute_dax_query.py*)",
    "Bash(python *save_result_csv.py*)",
    "Bash(python3 *save_result_csv.py*)",
    "PowerShell(python *save_result_csv.py*)",
    "PowerShell(python3 *save_result_csv.py*)",
    "Bash(python *dax_window.py*)",
    "Bash(python3 *dax_window.py*)",
    "PowerShell(python *dax_window.py*)",
    "PowerShell(python3 *dax_window.py*)",
]

DEFAULT_SETTINGS_PATH = os.path.join(os.path.expanduser("~"), ".claude", "settings.json")


def load_settings(path: str) -> dict:
    if not os.path.exists(path):
        return {}
    # utf-8-sig：使用者用 Windows 記事本存檔時可能帶 BOM
    with open(path, 'r', encoding='utf-8-sig') as f:
        text = f.read()
    if not text.strip():
        return {}
    try:
        data = json.loads(text)
    except ValueError as e:
        raise RuntimeError(f"{path} 不是合法的 JSON（{e}），為避免弄壞你的設定，未做任何修改")
    if not isinstance(data, dict):
        raise RuntimeError(f"{path} 的最外層不是 JSON 物件，未做任何修改")
    return data


def main():
    parser = argparse.ArgumentParser(description="加入 nl-to-dax 查詢腳本的執行權限")
    parser.add_argument("--settings-path", default=DEFAULT_SETTINGS_PATH)
    args = parser.parse_args()
    path = args.settings_path

    try:
        settings = load_settings(path)
        permissions = settings.setdefault("permissions", {})
        if not isinstance(permissions, dict):
            raise RuntimeError(f"{path} 的 permissions 不是物件，未做任何修改")
        allow = permissions.setdefault("allow", [])
        if not isinstance(allow, list):
            raise RuntimeError(f"{path} 的 permissions.allow 不是陣列，未做任何修改")

        added = [r for r in RULES if r not in allow]
        present = [r for r in RULES if r in allow]

        if added:
            allow.extend(added)
            os.makedirs(os.path.dirname(os.path.abspath(path)), exist_ok=True)
            backup = None
            if os.path.exists(path):
                backup = path + ".bak-nl-to-dax"
                shutil.copy2(path, backup)
            tmp = path + ".tmp-nl-to-dax"
            try:
                with open(tmp, 'w', encoding='utf-8') as f:
                    json.dump(settings, f, ensure_ascii=False, indent=2)
                    f.write("\n")
                os.replace(tmp, path)
            finally:
                if os.path.exists(tmp):
                    os.remove(tmp)
            print(f"已加入 {len(added)} 條規則 → {path}" + (f"（原檔備份：{backup}）" if backup else ""),
                  file=sys.stderr)
        else:
            print(f"規則都已存在，未修改 {path}", file=sys.stderr)

        print(json.dumps({"success": True, "settings_path": path, "added": added,
                          "already_present": present}, ensure_ascii=False))
    except Exception as e:
        print(f"錯誤：{e}", file=sys.stderr)
        print(json.dumps({"success": False, "error": str(e)}, ensure_ascii=False))
        sys.exit(1)


if __name__ == '__main__':
    main()
