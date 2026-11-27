"""把 `run_query`（伺服器代查模式）的回傳內容轉成 CSV。

用法：
  python save_result_csv.py <result.json> <output.csv>
  python save_result_csv.py <page1.json> [<page2.json> ...] <output.csv> --pages [--expect <expect.json>]

`<result.json>` 是 Claude 把 `run_query` 回傳內容原樣寫成的檔案：
  {"tables": [{"columns": ["T[c]", "[m]"], "rows": [{"T[c]": ..., "[m]": ...}], ...}], ...}

伺服器模式下結果已經在對話裡，不需要再打 Power BI；但 Write 工具寫不出 BOM，
直接寫 CSV 的話 Excel 開中文會亂碼，所以統一經過這支腳本輸出 `utf-8-sig`，
欄位順序與 `execute_dax_query.py`（edge 模式）一致，兩種模式的 CSV 長得一樣。

單一結果：多個 EVALUATE 時第一個表寫進 `<output.csv>`，其餘依序寫成 `<output>_2.csv`、`_3.csv`。

`--pages`：合併分批查詢（`dax_window.py` 改寫後逐批 `run_query`）的各批結果，依參數順序
串接成一份 CSV。合併前檢查分批有沒有出錯，任一項不符就不輸出：
  - 每批恰好一個表、沒有被截斷
  - 每批的欄位相同；有 `--expect` 時也要與原查詢的欄位相同
  - 不同批之間沒有完全相同的列（排序不穩定時，批與批的邊界會重複或漏列）
  - 有 `--expect` 且帶 `row_count` 時，合併後總列數必須相等
`<expect.json>`：{"columns": [...], "row_count": N 或 null}，取自原查詢被截斷的那次回傳。

stdout: JSON 摘要；驗證不通過時帶 `"verification_failed": true`
stderr: 進度與錯誤訊息
"""

import argparse
import csv
import json
import os
import sys

sys.stdout.reconfigure(encoding='utf-8')
sys.stderr.reconfigure(encoding='utf-8')


class VerificationFailed(RuntimeError):
    """分批結果與預期不符，合併出來的資料可能不完整或重複。"""


def table_path(csv_path: str, index: int) -> str:
    if index == 0:
        return csv_path
    base, ext = os.path.splitext(csv_path)
    return f"{base}_{index + 1}{ext}"


def table_columns(table: dict) -> list:
    columns = table.get("columns") or []
    rows = table.get("rows") or []
    if not columns and rows:
        columns = list(rows[0].keys())
    return columns


def row_values(row: dict, columns: list) -> list:
    return ["" if row.get(c) is None else row.get(c) for c in columns]


def write_csv(path: str, columns: list, rows: list):
    """先寫暫存檔再換名，中途失敗不會留下看似完整的殘缺 CSV。"""
    os.makedirs(os.path.dirname(os.path.abspath(path)), exist_ok=True)
    partial = path + '.partial'
    try:
        with open(partial, 'w', encoding='utf-8-sig', newline='') as f:
            writer = csv.writer(f)
            writer.writerow(columns)
            writer.writerows(rows)
        os.replace(partial, path)
    finally:
        if os.path.exists(partial):
            os.remove(partial)


def load_tables(json_path: str) -> list:
    with open(json_path, 'r', encoding='utf-8') as f:
        result = json.load(f)
    tables = result.get("tables") if isinstance(result, dict) else None
    if not tables:
        raise RuntimeError(f"{json_path} 裡沒有 tables，請確認寫入的是 run_query 的完整回傳內容")
    return tables


def save_single(json_path: str, csv_path: str) -> dict:
    tables = load_tables(json_path)
    if any(t.get("truncated") for t in tables):
        raise RuntimeError("結果被截斷（truncated: true），不輸出不完整的 CSV")

    paths, row_count = [], 0
    for i, table in enumerate(tables):
        path = table_path(csv_path, i)
        columns = table_columns(table)
        rows = table.get("rows") or []
        write_csv(path, columns, [row_values(r, columns) for r in rows])
        row_count += len(rows)
        paths.append(path)
    return {"success": True, "row_count": row_count, "csv_path": paths[0], "csv_paths": paths}


def save_pages(page_paths: list, csv_path: str, expect_path: str = None) -> dict:
    expect = {}
    if expect_path:
        with open(expect_path, 'r', encoding='utf-8') as f:
            expect = json.load(f) or {}

    columns, merged, seen = None, [], set()
    for n, page_path in enumerate(page_paths, 1):
        tables = load_tables(page_path)
        if len(tables) != 1:
            raise VerificationFailed(f"第 {n} 批（{page_path}）有 {len(tables)} 個表，分批查詢應該只有一個")
        table = tables[0]
        if table.get("truncated"):
            raise VerificationFailed(f"第 {n} 批（{page_path}）被截斷，批次大小太大，不能拿來合併")

        page_columns = table_columns(table)
        if columns is None:
            columns = page_columns
            expected = expect.get("columns")
            if expected and set(expected) != set(columns):
                raise VerificationFailed(f"分批結果的欄位 {columns} 與原查詢 {expected} 不同，改寫可能出錯")
        elif set(page_columns) != set(columns):
            raise VerificationFailed(f"第 {n} 批的欄位 {page_columns} 與第 1 批 {columns} 不同")

        page_keys = set()
        for row in table.get("rows") or []:
            values = row_values(row, columns)
            key = json.dumps(values, ensure_ascii=False, default=str)
            if key in seen:
                raise VerificationFailed(f"第 {n} 批有與前面批次完全相同的列，分批排序不穩定，結果可能重複或漏列")
            page_keys.add(key)
            merged.append(values)
        seen |= page_keys

    expected_rows = expect.get("row_count")
    if isinstance(expected_rows, int) and len(merged) != expected_rows:
        raise VerificationFailed(f"分批合併後共 {len(merged)} 列，與原查詢的 {expected_rows} 列不符")

    write_csv(csv_path, columns or [], merged)
    return {"success": True, "row_count": len(merged), "csv_path": csv_path,
            "csv_paths": [csv_path], "pages": len(page_paths)}


def main():
    parser = argparse.ArgumentParser(description="把 run_query 的回傳內容轉成 CSV")
    parser.add_argument("paths", nargs='+', help="結果 JSON（一或多個），最後一個是輸出的 CSV 路徑")
    parser.add_argument("--pages", action="store_true", help="合併分批查詢的各批結果")
    parser.add_argument("--expect", help="原查詢的欄位與總列數，用來驗證合併結果")
    args = parser.parse_args()

    try:
        if len(args.paths) < 2:
            raise RuntimeError("至少需要一個結果 JSON 與輸出的 CSV 路徑")
        *inputs, csv_path = args.paths
        if args.pages:
            summary = save_pages(inputs, csv_path, args.expect)
        else:
            if len(inputs) != 1 or args.expect:
                raise RuntimeError("多個結果檔或 --expect 需搭配 --pages")
            summary = save_single(inputs[0], csv_path)

        print(f"已輸出 {summary['row_count']} 列 → {', '.join(summary['csv_paths'])}", file=sys.stderr)
        print(json.dumps(summary, ensure_ascii=False))
    except VerificationFailed as e:
        print(f"錯誤：{e}", file=sys.stderr)
        print(json.dumps({"success": False, "verification_failed": True, "error": str(e)},
                         ensure_ascii=False))
        sys.exit(1)
    except Exception as e:
        print(f"錯誤：{e}", file=sys.stderr)
        print(json.dumps({"success": False, "error": str(e)}, ensure_ascii=False))
        sys.exit(1)


if __name__ == '__main__':
    main()
