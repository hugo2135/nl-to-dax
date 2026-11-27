"""把 DAX 查詢包成只取第 first～last 列的 WINDOW 查詢（分批查詢用）。

用法：
  python dax_window.py <dax_query_file> <first> <last>

first / last 為 1 起算、含頭尾的列位置。

兩種查詢方式共用這份改寫邏輯：
  - edge：`execute_dax_query.py` 以模組方式 import，偵測到上限後自動分批
  - server：結果被截斷、使用者同意分批後，Claude 每批呼叫本腳本取得 DAX，
    再把輸出的 `dax` **原樣**交給 MCP 工具 `run_query`（腳本不能呼叫 MCP 工具）

只在原查詢最外層加上一層 WINDOW，不動原本的表格運算式、DEFINE 與 ORDER BY。
改寫錯誤的防護：
  - 括號、引號、`[欄名]`、區塊註解不成對 → 不改寫（拆錯位置會產生語意不同的查詢）
  - 多個 EVALUATE、START AT、EVALUATE 後沒有表格運算式 → 不改寫
  - 改寫完再拆一次自我檢查：必須恰好一個 EVALUATE、表格運算式是 WINDOW、
    原表格運算式一字不差地包在裡面、ORDER BY 項目與原查詢相同；不符就不輸出

stdout: {"success": true, "first": a, "last": b, "dax": "..."}
        {"success": false, "paging_unsupported": true, "error": "..."}
stderr: 錯誤訊息
"""

import json
import re
import sys

sys.stdout.reconfigure(encoding='utf-8')
sys.stderr.reconfigure(encoding='utf-8')


class PagingUnsupported(RuntimeError):
    """查詢結構無法自動改寫成分批查詢。"""


def _scan_dax(dax: str) -> tuple[str, str]:
    """回傳 (clean, mask)，兩者與原文等長。

    clean：註解換成空白，其餘不變——拿來組新查詢。
    mask：再把字串、'表名'、[欄名]、括號及括號內的內容全換成空白——只剩最外層的程式碼，
          用來找 EVALUATE / ORDER BY 這類關鍵字與最外層的逗號，不會被名稱或字串內容誤判。

    括號、引號或區塊註解不成對時丟 PagingUnsupported：這時無法確定哪裡才是最外層。
    """
    clean, mask = list(dax), list(dax)
    i, n, depth = 0, len(dax), 0
    while i < n:
        two = dax[i:i + 2]
        if two in ('//', '--'):
            j = dax.find('\n', i)
            j = n if j < 0 else j
            for k in range(i, j):
                clean[k] = mask[k] = ' '
            i = j
            continue
        if two == '/*':
            j = dax.find('*/', i + 2)
            if j < 0:
                raise PagingUnsupported("查詢的 /* 區塊註解沒有結尾，無法自動分批")
            j += 2
            for k in range(i, j):
                clean[k] = mask[k] = ' '
            i = j
            continue
        c = dax[i]
        if c in '"\'[':
            close = ']' if c == '[' else c
            j = i + 1
            while j < n:
                if dax[j] == close:
                    if j + 1 < n and dax[j + 1] == close:   # "" '' ]] 為跳脫
                        j += 2
                        continue
                    break
                j += 1
            if j >= n:
                raise PagingUnsupported(f"查詢的 {c} 沒有對應的 {close}，無法自動分批")
            j += 1
            for k in range(i, j):
                mask[k] = ' '
            i = j
            continue
        if c == '(':
            depth += 1
            mask[i] = ' '
        elif c == ')':
            depth -= 1
            if depth < 0:
                raise PagingUnsupported("查詢的右括號多於左括號，無法自動分批")
            mask[i] = ' '
        elif depth > 0:
            mask[i] = ' '
        i += 1
    if depth != 0:
        raise PagingUnsupported("查詢的左括號多於右括號，無法自動分批")
    return ''.join(clean), ''.join(mask)


def split_query(dax: str) -> tuple[str, str, list]:
    """拆成 (DEFINE 前段, EVALUATE 的表格運算式, ORDER BY 項目 [(運算式, ASC|DESC)])。"""
    clean, mask = _scan_dax(dax)
    upper = mask.upper()

    evaluates = [m.start() for m in re.finditer(r'\bEVALUATE\b', upper)]
    if len(evaluates) != 1:
        raise PagingUnsupported(f"查詢含 {len(evaluates)} 個 EVALUATE，只能自動分批恰好一個 EVALUATE 的查詢")
    if re.search(r'\bSTART\s+AT\b', upper):
        raise PagingUnsupported("查詢含 START AT，無法自動分批")

    body = evaluates[0] + len('EVALUATE')
    order_by = re.search(r'\bORDER\s+BY\b', upper[body:])
    table_end = body + order_by.start() if order_by else len(dax)
    table_expr = clean[body:table_end].strip()
    if not table_expr:
        raise PagingUnsupported("EVALUATE 後面沒有表格運算式")

    items = []
    if order_by:
        start = body + order_by.end()
        cuts = [start] + [k + 1 for k in range(start, len(dax)) if mask[k] == ','] + [len(dax) + 1]
        for a, b in zip(cuts, cuts[1:]):
            item = clean[a:b - 1].strip()
            if not item:
                continue
            m = re.match(r'(?is)^(.*?)\s+(ASC|DESC)$', item)
            items.append((m.group(1).strip(), m.group(2).upper()) if m else (item, 'ASC'))

    return clean[:evaluates[0]].strip(), table_expr, items


def build_window_query(parts: tuple, first: int, last: int) -> str:
    """把原查詢包成只取第 first～last 列（1 起算、含頭尾）的 WINDOW 查詢。"""
    prefix, table_expr, order_items = parts
    order_arg = ''
    if order_items:
        order_arg = ',\n    ORDERBY(' + ', '.join(f'{e}, {d}' for e, d in order_items) + ')'
    query = f'EVALUATE\nWINDOW(\n    {first}, ABS, {last}, ABS,\n    {table_expr}{order_arg}\n)'
    if order_items:
        query += '\nORDER BY ' + ', '.join(f'{e} {d}' for e, d in order_items)
    return f'{prefix}\n{query}' if prefix else query


def build_checked(dax: str, first: int, last: int) -> str:
    """改寫並自我檢查；任何一項不符就丟 PagingUnsupported，不交出可能錯誤的查詢。"""
    if first < 1 or last < first:
        raise ValueError(f"列位置不合法：first={first}, last={last}（須 1 ≤ first ≤ last）")
    parts = split_query(dax)
    query = build_window_query(parts, first, last)

    prefix, table_expr, order_items = parts
    try:
        new_prefix, new_expr, new_items = split_query(query)
    except PagingUnsupported as e:
        raise PagingUnsupported(f"改寫後的查詢無法通過自我檢查（{e}）")
    if (new_prefix != prefix or not new_expr.startswith('WINDOW(') or table_expr not in new_expr
            or new_items != order_items):
        raise PagingUnsupported("改寫後的查詢與原查詢結構不一致，未通過自我檢查")
    return query


def main():
    if len(sys.argv) != 4:
        print(__doc__, file=sys.stderr)
        sys.exit(1)
    dax_file = sys.argv[1]

    try:
        first, last = int(sys.argv[2]), int(sys.argv[3])
        with open(dax_file, 'r', encoding='utf-8') as f:
            dax = f.read().strip()
        if not dax:
            raise RuntimeError(f"DAX 查詢檔案為空：{dax_file}")
        query = build_checked(dax, first, last)
        print(json.dumps({"success": True, "first": first, "last": last, "dax": query},
                         ensure_ascii=False))
    except PagingUnsupported as e:
        print(f"錯誤：{e}", file=sys.stderr)
        print(json.dumps({"success": False, "paging_unsupported": True, "error": str(e)},
                         ensure_ascii=False))
        sys.exit(1)
    except Exception as e:
        print(f"錯誤：{e}", file=sys.stderr)
        print(json.dumps({"success": False, "error": str(e)}, ensure_ascii=False))
        sys.exit(1)


if __name__ == '__main__':
    main()
