"""
Power BI REST API 執行端

用法: python execute_dax_query.py <ticket> <redeem_url> <workspace_id> <dataset_id> <dax_query_file> [output_csv_path]

**access token 全程不離開本行程的記憶體。** 呼叫端（Claude）只拿得到一次性 ticket，
由本腳本自己去兌換 token 再打 Power BI：

    ① POST <redeem_url>  {"ticket": ...}          → access_token（僅存在記憶體）
    ② POST api.powerbi.com/.../executeQueries     用 ① 的 token

這樣 token 不會進入對話上下文、不會出現在命令列、也不落地成檔案。
ticket 本身可以安全地當命令列參數傳遞——它是單次使用且短效（預設 300 秒），
兌換過或逾時即失效，就算外流價值也極低。

ticket 過期時（兌換回 401）會在 stdout 的 JSON 帶 `"ticket_expired": true`，
呼叫端據此重新呼叫 MCP 工具 `get_query_ticket` 取得新 ticket 後重跑即可——
腳本自己無法重取（它不能呼叫 MCP 工具）。這條路徑是必要的：Bash 執行前的
權限確認提示會把等待時間算進 ticket 效期內，使用者離開座位一下就會過期。

結果超過 Power BI 單次查詢上限（10 萬列／100 萬個值 → DaxRowCountNotSupported；
15MB → DaxByteCountNotSupported）時，API 仍回 HTTP 200 但只給部分資料。本腳本偵測到
這兩個錯誤碼就丟棄部分結果，改用 WINDOW 依位置分批查詢後合併，沿用同一個 token、
不需要再取 ticket。排序沿用原查詢的 ORDER BY；排序欄位不足以區分每一列時，
WINDOW 會自動補欄位（無法補足時 Power BI 回錯誤，原樣回報）。

stdout: JSON 摘要  {"success": true, "row_count": N, "csv_path": "...", "pages": K}
        pages = 1 代表單次查詢完成；> 1 代表分批後合併
stderr: 執行進度與錯誤訊息
"""

import sys
import json
import os
import csv
import time
import urllib.request
import urllib.error

from dax_window import PagingUnsupported, build_checked

sys.stdout.reconfigure(encoding='utf-8')
sys.stderr.reconfigure(encoding='utf-8')

LIMIT_CODES = ("DaxRowCountNotSupported", "DaxByteCountNotSupported")
MAX_ROWS = 100000
MAX_VALUES = 1000000
# 每位使用者每分鐘最多 120 次查詢，分批時兩次請求至少間隔 0.5 秒
MIN_REQUEST_INTERVAL = 0.5


class TicketExpired(RuntimeError):
    """ticket 無效／已使用／已過期——呼叫端重新取得一張即可重試。"""


class QueryLimitExceeded(RuntimeError):
    """結果超過 Power BI 單次上限；column_count / partial_rows 取自被截斷的部分結果，拿不到時為 None。"""

    def __init__(self, code: str, column_count=None, partial_rows=None):
        super().__init__(f"查詢結果超過 Power BI 單次查詢上限（{code}）")
        self.code = code
        self.column_count = column_count
        self.partial_rows = partial_rows

    def next_page_size(self, current: int) -> int:
        """下一批該取幾列。15MB 截斷時，被截斷前拿到的列數就是 15MB 裝得下的量，
        取其 80% 一次到位（實測從 10 萬列逐次減半要多白查 3 次完整運算）；拿不到才減半。"""
        if self.code == 'DaxByteCountNotSupported' and self.partial_rows:
            return max(1, min(current // 2, int(self.partial_rows * 0.8)))
        if self.column_count:
            return max(1, min(current // 2, MAX_VALUES // self.column_count))
        return max(1, current // 2)


def redeem_ticket(redeem_url: str, ticket: str) -> str:
    """用一次性 ticket 兌換 access token。回傳值只在記憶體中流動，不寫出去。"""
    payload = json.dumps({"ticket": ticket}).encode('utf-8')
    req = urllib.request.Request(redeem_url, data=payload, method='POST')
    req.add_header('Content-Type', 'application/json')

    try:
        with urllib.request.urlopen(req) as resp:
            data = json.loads(resp.read().decode('utf-8'))
    except urllib.error.HTTPError as e:
        body = e.read().decode('utf-8', errors='replace')
        if e.code == 401:
            raise TicketExpired(f"ticket 無效、已使用或已過期，需重新取得 (HTTP 401): {body}")
        # 不依 status code 自行推斷原因（例如把 403 一律講成「帳號已停用」）：
        # 沙盒／proxy 擋下的 403 跟 Server 判定帳號問題的 403 只能靠 body 區分
        raise RuntimeError(f"ticket 兌換失敗 (HTTP {e.code}): {body}")
    except urllib.error.URLError as e:
        raise RuntimeError(
            f"無法連線至 ticket 兌換端點：{e.reason}。"
            "若在 Claude Apps 沙盒中執行，請確認申請程式網域已加入 Network egress 白名單"
        )

    access_token = data.get('access_token')
    if not access_token:
        raise RuntimeError("兌換回應格式異常，缺少 access_token")
    return access_token


def execute_dax(access_token: str, workspace_id: str, dataset_id: str, dax_query: str) -> dict:
    url = (
        f"https://api.powerbi.com/v1.0/myorg/groups/{workspace_id}"
        f"/datasets/{dataset_id}/executeQueries"
    )
    payload = json.dumps({
        "queries": [{"query": dax_query}],
        "serializerSettings": {"includeNulls": True},
    }).encode('utf-8')

    req = urllib.request.Request(url, data=payload, method='POST')
    req.add_header('Authorization', f'Bearer {access_token}')
    req.add_header('Content-Type', 'application/json')

    try:
        with urllib.request.urlopen(req) as resp:
            result = json.loads(resp.read().decode('utf-8'))
    except urllib.error.HTTPError as e:
        body = e.read().decode('utf-8', errors='replace')
        code = next((c for c in LIMIT_CODES if c in body), None)
        if code:
            raise QueryLimitExceeded(code, None)
        raise RuntimeError(f"Power BI API 查詢失敗 (HTTP {e.code}): {body}")

    # 超過上限時仍是 HTTP 200，錯誤碼藏在回應的 error 裡，不檢查就會把部分資料當成完整結果
    code = find_limit_error(result)
    if code:
        try:
            rows = result['results'][0]['tables'][0]['rows']
            column_count, partial_rows = len(rows[0]), len(rows)
        except (KeyError, IndexError, TypeError):
            column_count, partial_rows = None, None
        raise QueryLimitExceeded(code, column_count, partial_rows)
    return result


def find_limit_error(obj):
    """在回應中（略過 rows 資料本身）尋找上限錯誤碼，找到就回傳該碼。"""
    if isinstance(obj, dict):
        for key, value in obj.items():
            if key == 'rows':
                continue
            if isinstance(value, str):
                code = next((c for c in LIMIT_CODES if c in value), None)
                if code:
                    return code
            else:
                code = find_limit_error(value)
                if code:
                    return code
    elif isinstance(obj, list):
        for value in obj:
            code = find_limit_error(value)
            if code:
                return code
    return None


def extract_rows(result: dict) -> tuple[list, list]:
    """回傳 (columns, rows)；回應帶有其他錯誤時直接報錯，不把殘缺結果當成功。"""
    try:
        query_result = result['results'][0]
        table = query_result['tables'][0]
    except (KeyError, IndexError, TypeError) as e:
        raise RuntimeError(f"API 回傳格式異常，無法轉換為 CSV：{e}\n完整回應：{json.dumps(result, ensure_ascii=False)}")

    for err in (result.get('error'), query_result.get('error'), table.get('error')):
        if err:
            raise RuntimeError(f"Power BI 回傳查詢錯誤：{json.dumps(err, ensure_ascii=False)}")

    rows_data = table.get('rows', [])
    if 'columns' in table:
        columns = [col['name'] for col in table['columns']]
    elif rows_data:
        columns = list(rows_data[0].keys())
    else:
        columns = []
    return columns, [[row.get(col, '') for col in columns] for row in rows_data]


def run_paged(access_token: str, workspace_id: str, dataset_id: str, dax_query: str,
              page_size: int, writer) -> tuple[int, int]:
    """依位置分批查詢，逐批寫入 writer（含表頭）。回傳 (總列數, 批次數)。

    某批超過上限（通常是 15MB）就縮小批次大小、重查同一批，不前進。
    """
    first, total, pages, header_written, last_call = 1, 0, 0, False, 0.0
    while True:
        wait = MIN_REQUEST_INTERVAL - (time.monotonic() - last_call)
        if wait > 0:
            time.sleep(wait)
        last_call = time.monotonic()

        last = first + page_size - 1
        try:
            result = execute_dax(access_token, workspace_id, dataset_id,
                                 build_checked(dax_query, first, last))
        except QueryLimitExceeded as e:
            if page_size == 1:
                raise RuntimeError(f"單一列就超過 Power BI 上限（{e.code}），無法分批")
            page_size = e.next_page_size(page_size)
            print(f"第 {first} 列起的批次超過上限（{e.code}），批次大小減為 {page_size} 重試", file=sys.stderr)
            continue

        columns, rows = extract_rows(result)
        pages += 1
        if not header_written and columns:
            writer.writerow(columns)
            header_written = True
        writer.writerows(rows)
        total += len(rows)
        print(f"第 {pages} 批：第 {first}～{first + len(rows) - 1} 列（累計 {total} 列）", file=sys.stderr)

        if len(rows) < page_size:
            return total, pages
        first = last + 1


def main():
    if len(sys.argv) < 6:
        print(
            "用法: python execute_dax_query.py <ticket> <redeem_url> <workspace_id> "
            "<dataset_id> <dax_query_file> [output_csv_path]",
            file=sys.stderr,
        )
        sys.exit(1)

    ticket = sys.argv[1]
    redeem_url = sys.argv[2]
    workspace_id = sys.argv[3]
    dataset_id = sys.argv[4]
    dax_file = sys.argv[5]
    csv_path = sys.argv[6] if len(sys.argv) > 6 else os.path.join("pbi_query", "query_result.csv")

    try:
        with open(dax_file, 'r', encoding='utf-8') as f:
            dax_query = f.read().strip()
        if not dax_query:
            raise RuntimeError(f"DAX 查詢檔案為空：{dax_file}")

        print("兌換 ticket...", file=sys.stderr)
        access_token = redeem_ticket(redeem_url, ticket)

        os.makedirs(os.path.dirname(os.path.abspath(csv_path)), exist_ok=True)
        # 先寫暫存檔，全部成功才換成正式檔名——分批中途失敗時，不會留下看似完整的殘缺 CSV
        partial_path = csv_path + '.partial'
        try:
            with open(partial_path, 'w', encoding='utf-8-sig', newline='') as f:
                writer = csv.writer(f)
                try:
                    print("執行 DAX 查詢...", file=sys.stderr)
                    columns, rows = extract_rows(
                        execute_dax(access_token, workspace_id, dataset_id, dax_query))
                    writer.writerow(columns)
                    writer.writerows(rows)
                    row_count, pages = len(rows), 1
                except QueryLimitExceeded as e:
                    page_size = e.next_page_size(MAX_ROWS * 2)
                    print(f"{e}，改為分批查詢（每批 {page_size} 列）", file=sys.stderr)
                    row_count, pages = run_paged(access_token, workspace_id, dataset_id,
                                                 dax_query, page_size, writer)
            os.replace(partial_path, csv_path)
        finally:
            del access_token
            if os.path.exists(partial_path):
                os.remove(partial_path)

        print(f"完成，共 {row_count} 筆資料（{pages} 批）→ {csv_path}", file=sys.stderr)
        print(json.dumps({"success": True, "row_count": row_count, "csv_path": csv_path, "pages": pages}))

    except TicketExpired as e:
        print(f"錯誤：{e}", file=sys.stderr)
        print(json.dumps({"success": False, "ticket_expired": True, "error": str(e)}, ensure_ascii=False))
        sys.exit(1)
    except PagingUnsupported as e:
        msg = f"查詢結果超過 Power BI 單次上限，且無法自動分批：{e}"
        print(f"錯誤：{msg}", file=sys.stderr)
        print(json.dumps({"success": False, "limit_exceeded": True, "error": msg}, ensure_ascii=False))
        sys.exit(1)
    except Exception as e:
        print(f"錯誤：{e}", file=sys.stderr)
        print(json.dumps({"success": False, "error": str(e)}, ensure_ascii=False))
        sys.exit(1)


if __name__ == '__main__':
    main()
