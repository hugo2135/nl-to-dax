"""產生可直接上傳到 Claude（Chat 分頁 / claude.ai）的 skill 壓縮檔——維護者工具，不隨 skill 發佈。

用法：
  python tools/build_skill_zip.py --site-domain <申請程式網域> [--out dist]

產出 dist/nl-to-dax-v<VERSION>.zip，內容為單一 `nl-to-dax/` 資料夾：
  SKILL.md、VERSION、scripts/shared/*.py、config/*.example，以及依參數產生的 config/site_domain.json

Chat 分頁的使用者沒辦法自己在沙盒裡建立 site_domain.json，所以網域必須在打包時就寫進去。
使用者資料（bookmarks.json、env_probe.json、update_*.json 等）一律不打包——只收白名單內的檔案。

打包前會檢查 SKILL.md frontmatter：claude.ai 只接受 Agent Skills 規格的六個欄位，
多一個欄位（例如 Claude Code 專屬的 hooks）上傳就會直接失敗。

stdout: JSON 摘要；stderr: 進度與錯誤訊息。
"""

import argparse
import json
import os
import re
import sys
import zipfile

sys.stdout.reconfigure(encoding='utf-8')
sys.stderr.reconfigure(encoding='utf-8')

REPO_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
SKILL_DIR = os.path.join(REPO_ROOT, "nl-to-dax")
SKILL_NAME = "nl-to-dax"

# claude.ai 上傳、Skills API 接受的 frontmatter 欄位（見 Claude Code skills 文件）
ALLOWED_FRONTMATTER = {"name", "description", "license", "compatibility", "metadata", "allowed-tools"}


def read_frontmatter_keys(skill_md: str) -> list:
    with open(skill_md, 'r', encoding='utf-8') as f:
        text = f.read()
    m = re.match(r'^---\r?\n(.*?)\r?\n---\r?\n', text, re.S)
    if not m:
        raise RuntimeError("SKILL.md 開頭找不到 frontmatter（--- 區塊）")
    # 只看頂層 key（不縮排的 `key:`），巢狀內容不影響判斷
    return re.findall(r'^([A-Za-z0-9_-]+)\s*:', m.group(1), re.M)


def collect_files() -> list:
    """回傳 [(來源絕對路徑, zip 內路徑)]，只收白名單內的檔案。"""
    files = []
    for name in ("SKILL.md", "VERSION"):
        files.append((os.path.join(SKILL_DIR, name), f"{SKILL_NAME}/{name}"))

    manifest = os.path.join(SKILL_DIR, "scripts", "manifest.json")
    if os.path.isfile(manifest):
        files.append((manifest, f"{SKILL_NAME}/scripts/manifest.json"))

    scripts_dir = os.path.join(SKILL_DIR, "scripts", "shared")
    for name in sorted(os.listdir(scripts_dir)):
        if name.endswith('.py'):
            files.append((os.path.join(scripts_dir, name), f"{SKILL_NAME}/scripts/shared/{name}"))

    config_dir = os.path.join(SKILL_DIR, "config")
    for name in sorted(os.listdir(config_dir)):
        if name.endswith('.example'):
            files.append((os.path.join(config_dir, name), f"{SKILL_NAME}/config/{name}"))
    return files


def main():
    parser = argparse.ArgumentParser(description="產生可上傳到 Claude 的 nl-to-dax skill 壓縮檔")
    parser.add_argument("--site-domain", required=True,
                        help="申請程式網域，不含 https://，例如 nl-to-dax.example.com")
    parser.add_argument("--out", default=os.path.join(REPO_ROOT, "dist"), help="輸出目錄（預設 dist/）")
    args = parser.parse_args()

    try:
        site_domain = args.site_domain.strip().rstrip('/')
        if re.match(r'^https?://', site_domain) or '/' in site_domain or not site_domain:
            raise RuntimeError(f"--site-domain 只填網域，不含 https:// 與路徑：{args.site_domain}")

        keys = read_frontmatter_keys(os.path.join(SKILL_DIR, "SKILL.md"))
        extra = [k for k in keys if k not in ALLOWED_FRONTMATTER]
        if extra:
            raise RuntimeError(
                f"SKILL.md frontmatter 含 claude.ai 不接受的欄位：{', '.join(extra)}；"
                f"只允許 {', '.join(sorted(ALLOWED_FRONTMATTER))}"
            )

        with open(os.path.join(SKILL_DIR, "VERSION"), 'r', encoding='utf-8') as f:
            version = f.read().strip()

        os.makedirs(args.out, exist_ok=True)
        zip_path = os.path.join(args.out, f"{SKILL_NAME}-v{version}.zip")
        files = collect_files()

        with zipfile.ZipFile(zip_path, 'w', zipfile.ZIP_DEFLATED) as zf:
            for src, arcname in files:
                zf.write(src, arcname)
            zf.writestr(f"{SKILL_NAME}/config/site_domain.json",
                        json.dumps({"site_domain": site_domain}, ensure_ascii=False, indent=2) + "\n")

        print(f"完成：{zip_path}（{len(files) + 1} 個檔案）", file=sys.stderr)
        print(json.dumps({"success": True, "zip_path": zip_path, "version": version,
                          "file_count": len(files) + 1}, ensure_ascii=False))
    except Exception as e:
        print(f"錯誤：{e}", file=sys.stderr)
        print(json.dumps({"success": False, "error": str(e)}, ensure_ascii=False))
        sys.exit(1)


if __name__ == '__main__':
    main()
