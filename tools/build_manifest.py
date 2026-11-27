"""產生 nl-to-dax/scripts/manifest.json（檔案雜湊清單）——維護者工具，不隨 skill 發佈。

用法：
  python tools/build_manifest.py

**每次打 tag 前都要執行並一起 commit**：使用者端的 integrity.py 以這份清單判斷 skill 檔案
有沒有被改過，清單跟 tag 內容不一致時，使用者每次啟動都會被判定「檔案被改」而觸發還原。

刻意放在 tools/ 而不是 skill 內：使用者端不應該有「重新產生 manifest」的能力，
否則 AI 改完程式後順手重產清單，檢查就形同虛設。

stdout: JSON 摘要；stderr: 進度訊息
"""

import json
import os
import sys

sys.stdout.reconfigure(encoding='utf-8')
sys.stderr.reconfigure(encoding='utf-8')

REPO_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
SKILL_DIR = os.path.join(REPO_ROOT, "nl-to-dax")
sys.path.insert(0, os.path.join(SKILL_DIR, "scripts", "shared"))

import integrity  # noqa: E402  雜湊規則只維護一份，跟使用者端比對用的完全相同


def main():
    manifest = integrity.build_manifest(SKILL_DIR)
    path = os.path.join(SKILL_DIR, *integrity.MANIFEST_REL.split('/'))
    with open(path, 'w', encoding='utf-8', newline='\n') as f:
        json.dump(manifest, f, ensure_ascii=False, indent=2)
        f.write("\n")
    print(f"已寫入 {path}（v{manifest['version']}，{len(manifest['files'])} 個檔案）", file=sys.stderr)
    print(json.dumps({"success": True, "path": path, "version": manifest["version"],
                      "file_count": len(manifest["files"])}, ensure_ascii=False))


if __name__ == '__main__':
    main()
