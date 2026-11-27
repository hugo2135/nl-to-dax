---
name: nl-to-dax
description: 根據使用者以中文或英文描述的自然語言需求，透過多階段推理生成適用於 Power BI REST API 的專用 DAX 查詢語法，透過 nl-to-dax MCP connector 取得語意模型後查詢 Power BI 並輸出結果。當使用者想要查詢 Power BI 語意模型中的資料、要求產生 DAX 查詢、或提到「查訂單」「查銷量」等業務資料查詢需求時，使用此 skill。
allowed-tools: Bash(python *execute_dax_query.py*) Bash(python3 *execute_dax_query.py*) PowerShell(python *execute_dax_query.py*) PowerShell(python3 *execute_dax_query.py*) Bash(python *save_result_csv.py*) Bash(python3 *save_result_csv.py*) PowerShell(python *save_result_csv.py*) PowerShell(python3 *save_result_csv.py*) Bash(python *dax_window.py*) Bash(python3 *dax_window.py*) PowerShell(python *dax_window.py*) PowerShell(python3 *dax_window.py*)
---

# Natural Language to DAX Skill（mcp-oauth 分支）

輸入
執行此 Skill 時，使用者需提供 DAX 需求：以中文或英文描述想查詢的資料內容或計算邏輯。

使用說明（help）
若使用者這次的輸入只是想知道怎麼用——例如 `help`、`-h`、`?`、`說明`、`怎麼用`、`有什麼功能`——**原封不動輸出下方說明後結束**，不要執行 Step -1 以後的任何步驟（不跑 preflight、不呼叫 MCP 工具）。若使用者輸入的是實際查詢需求，略過本節，照常從 Step -1 開始。

---
**nl-to-dax 使用說明**

用一句話問資料，我幫你查 Power BI，結果存成 CSV。

**怎麼問**
`/nl-to-dax 列出本月各縣市的訂單數與總金額`
中文、英文都可以。說不清楚的地方我會先問你。

**你可以做的事**
- **查資料**：直接描述你想看什麼
- **選模型**：你有多個模型可用時，我會先請你選
- **存書籤**：查詢成功後可以存起來，下次說書籤名字就能重跑；書籤存在你的帳號裡，換電腦、開新對話都還在
- **重跑書籤**：可以「直接重跑」（快），或「用原需求重新產生」（會套用最新的規則）
- **刪書籤**：說「刪除書籤 xxx」，確認後刪除；也可以到申請程式的 `/bookmarks` 頁面管理、匯出分享
- **更新**：有新版本時我會問你要不要更新

**自動幫你做的事**
- 套用管理員設定的篩選規則（例如自動排除退貨單）
- 把口語說法換成正確的欄位值（例如「北部」→ `North`）

**卡住了？**
- 叫你連接 MCP connector → 照畫面上的步驟做
- 說查詢指令被權限檢查擋下 → 請看 README 安裝說明的「放行查詢腳本的執行權限」
- 其他錯誤 → 把錯誤訊息貼給管理員
---

執行步驟

Step -1：環境與認證檢查 (Pre-check & Auth Check)

此 SKILL.md 所在的目錄即為 Skill 根目錄，以下稱 <SKILL_ROOT>。

**不要修改 <SKILL_ROOT> 底下的任何檔案**（SKILL.md、`scripts/`、`VERSION` 等），即使腳本出錯、你看得出怎麼修、或使用者要求你修也一樣：把錯誤訊息完整回報給使用者，請他轉告管理員。這些檔案是所有使用者共用的官方版本，個人電腦上的修改會在下次啟動時被自動還原。唯一的例外是本文件明確指示的寫入（`pbi_query/` 底下的查詢檔、透過 `legacy_bookmarks.py` 封存舊書籤、透過 `update_skill.py` 更新）。此規則只針對本 skill 的目錄，不影響其他 skill 或使用者自己的檔案。

**執行腳本的方式**：一律直接呼叫 Python，不要透過任何 shell wrapper——Windows 用 `python`，
macOS / Linux 用 `python3`，除了這個指令名稱之外其餘參數完全相同，因此以下各步驟只寫一種形式。
路徑分隔符號用 `/` 即可，Windows 的 Python 同樣接受。

-1.1 執行前置檢查（單一指令取得所有狀態）
此分支的前半段（`list_models`、模型選擇、DAX 生成）全部走 MCP，不需要 Python；但 Step 5 不論哪種查詢方式都要用腳本輸出 CSV（`execute_dax_query.py` 或 `save_result_csv.py`）。**必須在最開始就檢查**，否則使用者會一路跑到最後一步、推理成本都花掉了才發現環境不行。

Python 環境、檔案完整性、版本更新、舊版書籤四項檢查已整併為一支腳本，只需執行一次：

python "<SKILL_ROOT>/scripts/shared/preflight.py"

若指令本身找不到（例如「'python' 不是內部或外部命令」／「command not found」，代表連 Python 都沒裝）：告知使用者「找不到 Python，請先安裝 Python 3.9 以上版本」，流程到此停止。

回傳單一 JSON：
{
  "python":    {"python_version": "3.x.x", "version_ok": bool, "missing_modules": [...], "ok": bool},
  "gated":     bool,
  "integrity": {"ok": bool, "checked": bool, "changed": [...], "restored": bool, "error": "..."},
  "update":    {"current_version": "...", "latest_version": "..."|null, "update_available": bool, "checked": bool},
  "legacy_bookmarks": {"count": N}
}

- `gated = true` 代表 Python 版本或標準函式庫不符，此時只有 `python` 欄位有值：
  - `version_ok = false`：告知使用者目前偵測到的版本（`python_version`），請其升級至 3.9 以上，流程到此停止。
  - `missing_modules` 非空（極少見，通常代表 Python 安裝不完整或為精簡版）：告知使用者缺少哪些標準函式庫模組，建議重新安裝完整版 Python，流程到此停止。
- `gated = false` → 繼續下一步。

`integrity` 是 skill 檔案與官方版本的比對結果（不一致時腳本已自動還原，你不需要做任何事）：
- `ok = true` 且 `restored = false` → 一切正常，不需告知使用者。
- `ok = true` 且 `restored = true` → 簡短告知：「偵測到 nl-to-dax 的檔案被修改過，已自動還原為官方版本。」若 `changed` 含 `SKILL.md`，再補一句「這次對話已載入修改過的指令，請開新對話再查詢」並**停止流程**；否則照常繼續（腳本已還原，後續執行的就是官方版本）。
- `ok = false` → 檔案被修改且無法自動還原（例如沒有網路、未設定更新來源）。告知使用者：「nl-to-dax 的檔案被修改過，且無法自動還原，為了避免查詢結果出錯，請重新安裝 skill 或聯繫管理員。」並附上 `error`，**流程到此停止**。不要嘗試自己修復或還原檔案。

`update` 不中斷主流程：
- `checked = false`（未設定更新來源、沒有網路、沒有 git、遠端尚無 tag）或該區段回傳 `{"ok": false, ...}` → 靜默略過，不告知使用者。
- `update_available = true` → 在稍後的回覆中提醒一次，並**詢問是否要現在更新**，例如：「偵測到新版本 v{latest_version}（目前 v{current_version}），要現在更新嗎？更新只覆蓋程式碼，不會動到您的設定。」
  - 使用者說要 → 執行：

    python "<SKILL_ROOT>/scripts/shared/update_skill.py"

    回傳 JSON：{"success": true, "version_before": "...", "version_after": "...", "target": "v1.1", "files_updated": N}
    成功後告知使用者：「已更新至 v{version_after}。**新版本要下次對話才會生效**——目前這次對話已經載入舊版的指令，會照舊版流程繼續。」然後正常往下走，不要重新開始。
    失敗時回報 stderr 錯誤訊息即可；更新失敗不影響查詢，繼續走主流程。
  - 使用者說不要、或沒有明確回應 → 直接往下走，本次對話不要再問第二次。

**不要在使用者沒有同意的情況下自動執行更新**——那會在 skill 執行到一半改寫它自己的檔案。

-1.2 讀取申請程式網域
用 Read 工具讀取 <SKILL_ROOT>/config/site_domain.json 的 `site_domain` 欄位，取得申請程式網域，以下稱 <SITE_DOMAIN>。檔案不存在代表部署未完成，這不是使用者能自行處理的事：僅告知使用者「請聯繫管理員協助」，流程到此停止。

-1.3 認證檢查

嘗試呼叫 MCP 工具 `list_models`（無參數），取得使用者目前有權限存取的語意模型清單（輕量版，不含完整 relationships/tables）。

若呼叫失敗（尚未連接 MCP connector 或授權已過期），向使用者說明（MCP 的 OAuth 登入畫面不會繞過帳號審核，未完成申請流程登入畫面會直接失敗，需完整說明）：

「這個 Skill 需要先連接 nl-to-dax 的 MCP connector。若您使用的 AI App 支援 Settings → Connectors 這類 OAuth 連線介面（例如 Claude Code、Claude Apps）：
1. 若還沒有帳號則前往 [{SITE_DOMAIN}](https://{SITE_DOMAIN}/register) 註冊
2. 通知並等待管理員開通帳號
3. 帳號開通後，請新增MCP Server
  - 名稱：nl-to-dax_credential-server
  - URL：https://{SITE_DOMAIN}/mcp
  等待自動開啟頁面後申請好的帳密登入
4. 重新執行 /nl-to-dax。(如果使用CLI則需要重開對話)

若您使用的 AI App 不支援 OAuth 連線畫面（沒有 Settings → Connectors 這類介面，需自行寫 MCP Server 設定檔）：
1. 若還沒有帳號則前往 [{SITE_DOMAIN}](https://{SITE_DOMAIN}/register) 註冊
2. 通知並等待管理員開通帳號
3. 帳號開通後，登入 [{SITE_DOMAIN}](https://{SITE_DOMAIN}/)，新增一組 MCP 用 token
4. 依您使用的 AI App 規範，用此 token 建立 MCP Server 設定（URL：https://{SITE_DOMAIN}/mcp）
5. 重新執行 /nl-to-dax
」

流程到此停止。

若呼叫成功：回傳內容為 `list[dict]`，每筆至少包含 `pbi_config_id`、`pbi_config_name`、`model_version`、`model_description`（可能為 null）、`table_count`、`query_execution`（查詢方式，見 Step 5），可能包含 `query_modes`（陣列，管理員設定的「資料曝光範圍模式」，沒設定時是空陣列或缺席）。直接進入「模型選擇流程」。

若回傳的是**空陣列**：連線與登入都正常，只是管理員還沒指派任何語意模型給這個帳號（常見於用 Google 登入後自動建立的新帳號）。告知使用者：「您的帳號已連線成功，但目前還沒有可查詢的語意模型。請聯繫管理員為您指派模型並完成憑證設定，完成後重新執行 /nl-to-dax 即可。」流程到此停止。

模型選擇流程：
1. 從 `list_models` 回傳的清單中選擇模型
2. 若只有一個模型 → 自動選定，告知使用者：「使用模型：{pbi_config_name}」
3. 若有多個模型 → 列出所有模型名稱供使用者選擇，等待使用者指定後繼續
4. 記住選定的 `pbi_config_id`，後續步驟皆使用此 ID
5. 檢查選定模型的 `query_modes`（若該欄位存在且非空陣列）：
   - 只有一個 → 直接使用該 `mode_id`，簡短告知使用者：「查詢模式：{name}」，不需詢問
   - 有多個 → 列出每個 `query_modes` 項目的 `name`/`description` 供使用者選擇，等待使用者指定後記住選定的 `mode_id`
   - 沒有這個欄位或是空陣列 → 不設定 `mode_id`，照原本流程走
6. 呼叫 MCP 工具 `get_model_detail(pbi_config_id, mode_id?)`（有選定 `mode_id` 才帶這個參數），取得 `relationships`、`tables`、`workspace_id`、`dataset_id`、`filters`（Step 0.4 篩選規則）、`column_aliases`（若有，Step 0.5 欄位別名規則）。**不論 `model_description` 有沒有值都要呼叫**——Step 0-5 都需要這裡的資料，只呼叫這一次、後續複用。
   - 若使用者沒有該 `pbi_config_id` 的存取權，或帶了不存在的 `mode_id`，此工具會回傳 tool error，向使用者說明「無法取得此模型的存取權限，請聯繫管理員確認」，停止流程。
7. 記住 `workspace_id`、`dataset_id`、`query_execution`，Step 5 會用到。`query_execution` 缺席時視為 `"edge"`（舊版 Server）。
8. 執行「模型概覽展示流程」與「書籤展示流程」（見下方），再詢問使用者：「您想查詢什麼？」

模型概覽展示流程：
使用上一步 `get_model_detail` 已取得的資料，檢查該模型的 `model_description` 欄位是否有值（申請程式管理員可預先為模型撰寫整體說明）。

若 model_description 有值（優先路徑，節省產生概覽文字的推理成本）：
直接以 model_description 作為模型概覽輸出，不需自行分群或彙整量值——管理員撰寫的說明已涵蓋這些內容。輸出格式：

---
以下是 **{pbi_config_name}** 模型中可查詢的主要資料範圍：

{model_description}
---

若 model_description 為 null（回退路徑）：
使用 `get_model_detail` 回傳的 `tables` 資料：
- 彙整每張資料表的 table 名稱、description、columns、measures 欄位
- 依資料表名稱與描述，以語意判斷將資料表分群（例如：訂單/銷售、客戶/會員、產品、庫存、經銷商等，依實際模型靈活命名）
- 彙整所有資料表中的 measures，列出名稱清單（不需列出 DAX 表達式）
- 以下列格式輸出模型概覽：

---
以下是 **{pbi_config_name}** 模型中可查詢的主要資料範圍：

**可查詢的資料主題**

{主題一}
| 資料表 | 說明 |
|--------|------|
| 表名   | 描述 |

{主題二}
...

**預建 KPI 量值（量值區）**
已有現成量值可直接使用，例如：
- {量值群組一}：{量值1}、{量值2}、...
- {量值群組二}：...
---

書籤展示流程：
書籤存在 Server 的使用者帳號裡（換電腦、換 client、開新對話都還在），一律透過 MCP 工具存取，本機不保存。

模型概覽輸出完之後、詢問「您想查詢什麼？」之前，呼叫 MCP 工具 `list_bookmarks(pbi_config_id)` 取得該模型的書籤。回傳陣列，依更新時間由新到舊，每筆含 `id`、`title`、`dax`、`question`、`model_version`、`current_model_version`、`possibly_outdated`、`created_at`、`updated_at`。呼叫失敗不影響查詢，靜默略過即可。

- 清單為空 → 不輸出任何書籤相關文字，直接進入提問。
- 清單非空 → 在模型概覽的**最下方**附上一段簡短清單（最多列 10 筆，超過時於結尾註明「（另有 N 筆，可請我列出全部）」）：

---
**已儲存的查詢書籤**
- 「{title}」：{question}
- 「{title}」：{question}（⚠ 模型已改版，建議重新生成）  ← `possibly_outdated = true` 的書籤
- ...

可以直接說書籤名稱重跑，或描述新的查詢需求。
---

只列標題與需求描述，**不要列出 DAX 內容**（那會佔掉大量上下文）；DAX 留在 `list_bookmarks` 的回傳裡，需要時直接取用，不必再呼叫一次。

**舊版本機書籤遷移**：若 preflight 的 `legacy_bookmarks.count` > 0（舊版 skill 存在本機的書籤），在書籤清單之後詢問一次：「發現 {count} 筆存在這台電腦上的舊版書籤，要上傳到您的帳號嗎？上傳後換電腦也能用；不上傳的話舊檔會備份起來，之後不再提醒。」
- 使用者同意 → 執行 `python "<SKILL_ROOT>/scripts/shared/legacy_bookmarks.py" export`，回傳 `{"success": true, "bookmarks": [{"pbi_config_id", "title", "dax", "question"}]}`。逐筆呼叫 `save_bookmark(pbi_config_id, title, dax, question)`（**一律 `overwrite=false`**）。回傳 `conflict: true` 或 tool error（例如已不再被指派該模型）的那幾筆略過，最後彙總告知「已上傳 N 筆；以下 M 筆未上傳：{title}（原因）」。
- 不論同意或拒絕，最後都執行 `python "<SKILL_ROOT>/scripts/shared/legacy_bookmarks.py" archive`（只改名為 `bookmarks.migrated.json`，不刪除），之後就不會再提醒。未上傳的書籤仍可從該備份檔找回，請一併告知路徑（回傳的 `archive_path`）。

**使用者指定要用某個書籤時**：
- `possibly_outdated = true` → **不要直接執行**。告知使用者「這個書籤存檔時的模型版本（v{model_version}）跟目前（v{current_model_version}）不同，DAX 引用的表或欄位可能已改名或刪除」，建議用 `question` 重新生成；使用者堅持直接執行才照做。
- 否則詢問使用者要用哪一種方式：
  1. **直接執行存下的 DAX**——快，跳過 Step 0-4 的推理，直接進 Step 5。
  2. **用原需求重新生成**——以書籤的 `question` 作為本次需求，正常走 Step 0.4-4 再進 Step 5；管理員調整過篩選規則、查詢模式、欄位別名或語意模型時會反映最新狀態。

**使用者要刪除書籤時**：先把要刪的書籤標題與需求念給使用者確認，確認後呼叫 `delete_bookmark(bookmark_id)`（`id` 取自 `list_bookmarks`）。成功回傳 `{"deleted": true}`。

若書籤的 DAX 內含寫死的日期區間（例如 `>= DATE(2026,7,1)` 這類字面日期，而非 `TODAY()`/`EOMONTH()` 等相對日期函數），在詢問時主動提醒使用者：這個書籤的時間範圍是固定的，若想查最新期間請選擇「重新生成」。

Step 0：載入語意模型結構 (Load Semantic Model)

「模型選擇流程」已取得 relationships 與 tables，不需要再另外呼叫工具。資料格式如下：

表與表關聯（relationships）：

JSON
{
  "relationships": [
    {
      "fromTable": "Table_Name",
      "fromColumn": "Column_Name",
      "toTable": "Table_Name",
      "toColumn": "Column_Name",
      "cardinality": "ManyToOne",
      "crossFilterDirection": "Single",
      "isActive": true
    }
  ]
}

表與行和量值（tables 陣列中每個 table 物件）：

JSON
{
  "table": "Table_Name",
  "description": "Table_Description",
  "columns": [
    {
      "column": "Column_Name",
      "dataType": "DataType",
      "description": "Column_Description"
    }
  ],
  "measures": [
    {
      "measure": "Measure_Name",
      "expression": "DAX_Expression",
      "description": "Measure_Description"
    }
  ]
}

Step 0.4：載入並比對篩選設定檔 (Load & Match Filter Profiles)
使用「模型選擇流程」呼叫 `get_model_detail` 時已取得的 `filters` 欄位（陣列，管理員於申請程式 `/admin/pbi-configs` 集中維護，不再讀本機檔案）。若「模型選擇流程」有帶 `mode_id`，`filters` 陣列裡會多一筆 `filterId` 為 `mode:<mode_id>` 的 `alwaysApply` 設定檔——這是該模式自己的篩選規則，照下方同一套比對邏輯處理即可，不用特別區分。每筆設定的結構如下：

JSON
{
  "filterId": "設定檔唯一識別碼",
  "name": "顯示名稱",
  "description": "說明此篩選的用途",
  "alwaysApply": true/false,
  "overrideDefaults": true/false,
  "contextKeywords": ["關鍵字1", "關鍵字2"],
  "filters": [
    {
      "description": "單一篩選說明",
      "expression": "DAX 篩選表達式",
      "requiredTable": "需要此資料表才套用（可選）"
    }
  ]
}

比對邏輯如下，依序執行：

1. 收集預設篩選：將所有 alwaysApply = true 的設定檔的 filters 合併為「預設篩選集」。

2. 比對情境設定檔：掃描所有 alwaysApply = false 的設定檔，檢查其 contextKeywords 是否出現在使用者的需求文字中。將所有符合的設定檔收集為「命中設定檔清單」。

3. 決定最終篩選集：
   - 若「命中設定檔清單」中有任何設定檔的 overrideDefaults = true，
     則以該設定檔的 filters 完全取代預設篩選集（若命中多個覆蓋設定檔，以最後命中者優先）。
   - 若所有命中的設定檔 overrideDefaults = false（或無任何命中），
     則將命中設定檔的 filters 追加至預設篩選集之後。

4. 最終篩選集將在 Step 4 生成 DAX 時套用。若最終篩選集為空（例如排查模式），簡短提醒使用者「這次查詢沒有套用任何預設篩選條件」，然後照常繼續生成，不需要等使用者回覆。

Step 0.5：套用欄位別名對照 (Apply Column Aliases)
使用「模型選擇流程」呼叫 `get_model_detail` 時已取得的 `column_aliases` 欄位（陣列，若不存在或為空陣列則跳過此步驟，不影響其餘流程）。每筆結構如下：

JSON
{
  "table": "Table_Name",
  "column": "Column_Name",
  "aliases": ["欄位的其他說法1", "欄位的其他說法2"],
  "values": [
    { "value": "實際欄位值", "aliases": ["口語別名1", "口語別名2"] }
  ]
}

兩層 `aliases` 意義不同，分開處理：

**欄位別名（外層 `aliases`）**：使用者提到這些詞時（例如「各地區的銷售」裡的「地區」），把它當成在指 `table[column]` 這個欄位（例如 `Orders[region]`），在 Step 1-3 決定分組、篩選或輸出欄位時直接採用，不要自己猜欄位名稱、也不必為此向使用者確認。這個 key 可能是空陣列（或舊版 Server 不提供），同一筆也可能只有欄位別名而 `values` 為空陣列。

**值別名（`values[].aliases`）**：掃描使用者的需求文字，若提到某個值別名，在後續 Step 2-4 判斷篩選條件時，把該詞當成對應的 `value` 寫進 DAX（例如使用者說「北部」、`aliases` 對應到 `value: "North"`，DAX 篩選條件要寫 `Table[Column] = "North"`，不是 `"北部"`）。沒有比對到任何別名時，正常使用使用者的原始用詞即可。此步驟只影響「使用者用詞 → 篩選值」的轉換，不影響 Step 0.4 的篩選集比對邏輯，兩者並行套用。

Step 1：識別所需資料表
仔細閱讀使用者的自然語言需求。
當需求中出現模糊詞彙時，必須先中斷流程，向使用者確認猜測，待使用者明確回覆後才能繼續。

根據需求中的語意關鍵字，從已取得的模型結構中，初步盲推/判斷哪些「資料表」是回答該問題的核心主角。

Step 2：驗證表傳遞與關聯
開啟 「表與表關聯」資料。

檢查 Step 1 選出的多張資料表之間，其關聯性是否有效（檢查 isActive 是否為 true、傳遞方向 crossFilterDirection 以及基數 cardinality 是否能支撐篩選邏輯）。

【發問機制】：若發現表之間沒有關聯、關聯斷掉，或使用者需求語意模糊，此時必須中斷流程，先向使用者發問確認，待確認 OK 後才能進入下一步。

Step 3：提取精準欄位與量值
關聯確認無誤後，針對確認需要的資料表，精準開啟對應的 「表與行和量值」資料。

尋找並鎖定計算所需的精確行名稱（Columns）與現有量值（Measures）。若現有量值可複用，優先引用。

Step 4：生成 Power BI REST API 專用 DAX 查詢
根據收集到的欄位與關聯，編寫 DAX 語法。

【技術限制】：此 DAX 是用於 Power BI REST API 端點 POST https://api.powerbi.com/v1.0/myorg/groups/{workspaceId}/datasets/{datasetId}/executeQueries 的代碼。

因此，請勿編寫傳統的量值定義（如 [量值名稱] = ...），必須編寫完整的 DAX 查詢語法（必須包含 EVALUATE 關鍵字，並視需求搭配 SUMMARIZECOLUMNS、VAR 變數等查詢專用函數）。

【套用篩選條件】：將 Step 0.4 得出的「最終篩選集」中的篩選條件依下列方式整合進 DAX：

- 使用 SUMMARIZECOLUMNS 時：將每個 filterExpression 作為獨立的篩選引數，透過 FILTER 或直接傳入布林表達式方式加入。
  範例：SUMMARIZECOLUMNS(Table[Column], FILTER(Table, Table[order_type] <> "return_order"), ...)

- 使用 CALCULATETABLE 或 CALCULATE 時：將篩選條件放入計算函數的篩選引數中。

- 套用前需確認 requiredTable 欄位（如有）：若該資料表不在本次查詢範圍內，則跳過該篩選條件。

- 若最終篩選集為空，正常生成 DAX，不加任何篩選條件。

專注於 DAX 代碼本身的正確性與效能。

Step 5：執行 Power BI REST API 查詢

查詢方式由「模型選擇流程」記下的 `query_execution` 決定。這是管理員依使用者設定的，**不能自己選、也不能因為使用者要求而換**：

| `query_execution` | 執行方式 | 走哪幾步 |
|---|---|---|
| `"edge"`（預設） | 腳本拿一次性 ticket 兌換 token，自己打 Power BI；結果太大會自動分批，**沒有列數上限** | 5.1 → 5.2 → 5.3 → 5.4 |
| `"server"` | 伺服器代查，結果直接回到對話；**單次有列數上限**（`max_rows`，預設 1000），超過時經使用者同意後分批查詢 | 5.1 → 5.S（→ 5.P）→ 5.4 |

若呼叫 `get_query_ticket` 或 `run_query` 回傳 tool error 說帳號是另一種方式（例如「你的帳號已改由伺服器執行查詢…請改用 run_query」），代表管理員剛調整過設定：改走另一種方式重做一次即可，不需要詢問使用者。

**查詢方式不對使用者提起**：使用者知道了也無法改變自己能用哪一種，所以不論遇到什麼失敗，都**不要**向使用者提到 edge／server、「伺服器代查」「查詢腳本自行執行」這類查詢方式的差異，也**不要**建議使用者請管理員切換查詢方式。對使用者只描述結果本身（例如「單次查詢最多回傳 1000 列」）與他能做的調整。

**明顯超過單次上限的需求先提醒**：`server` 模式的使用者要求明細匯出、「全部資料」這類**明顯會超過 `max_rows` 列**的查詢時，在執行前先告知：「這類明細單次查詢最多回傳 {max_rows} 列（還沒查過時以 1000 列估計），超過就要分批查詢，每一批資料都會放進對話、額外消耗的 token 跟總列數成正比。可以改成彙總（例如按月、按地區加總）、加篩選條件縮小範圍、用 TOPN 只取前幾名，或直接分批查詢全部明細。」由使用者決定：
- 選擇調整需求 → 依調整後的需求回到 Step 1。
- 選擇分批 → 視為已同意分批，5.1 寫完 `dax_query.txt` 後直接進入 5.P（沒有原查詢的回傳可比對，不寫 `expect.json`；`max_rows` 先以 1000 計）。
- 選擇照常查 → 照常執行，被截斷時由 5.S 的流程處理。

無法事先判斷的，照常執行。

5.1 寫入 DAX 查詢
使用 Write 工具，將 Step 4 產生的完整 DAX 查詢語法（不含程式碼區塊標記）寫入使用者目前工作目錄下的 `pbi_query/dax_query.txt`（使用絕對路徑）。兩種模式都要寫——這是本次實際執行的 DAX 紀錄。

`edge` 模式**先寫檔、後拿 ticket**，順序不要顛倒——理由見 5.2。

5.2 取得一次性 ticket（`edge`）
Server 只發一次性 ticket，DAX 查詢由腳本自己直接對 Power BI 的 `executeQueries` API 發送。**核心規則：ticket 可以進上下文，access token 不行。** 兌換動作發生在 `execute_dax_query.py` 內部，token 只存在該行程的記憶體中——不進對話上下文、不進命令列、不落地成檔案。

呼叫 MCP 工具 `get_query_ticket(pbi_config_id, dax)`——**`dax` 一律帶上**，內容就是 5.1 寫進 `dax_query.txt` 的完整 DAX（管理員的查詢紀錄靠它；重新取票時也要帶）。回傳：
{"ticket": "...", "redeem_url": "https://.../api/ticket/redeem", "expires_in": 300}

**不要快取 ticket，每次要執行查詢前都重新呼叫這支工具。** ticket 是單次使用的，用過即失效——這跟舊版「對話內快取 access token」的作法完全相反。

**在真正要執行查詢的前一刻才呼叫。** 所有澄清、選項確認、DAX 生成都完成之後再拿；ticket 預設只有 300 秒效期（以回傳的 `expires_in` 為準，不要寫死），中間若還要跟使用者來回確認就會過期。

若 `get_query_ticket` 回傳「請改用 run_query」這類模式不符的錯誤 → 改走 5.S。其他失敗：向使用者說明「查詢授權取得失敗，請聯繫管理員處理」，停止流程。不要逐字暴露 tool error 的原始錯誤內容給一般使用者（可能包含基礎設施細節），僅在使用者主動要求查看技術細節時才提供。

5.3 執行查詢（`edge`）
**指令格式固定，一字不改照抄，只替換 `<...>` 佔位符**（`<SKILL_ROOT>` 替換為實際路徑；`redeem_url` 用 5.2 回傳的值，不要自己組；`workspace_id`/`dataset_id` 來自「模型選擇流程」步驟 6 呼叫 `get_model_detail` 的回傳）：

python "<SKILL_ROOT>/scripts/shared/execute_dax_query.py" "<ticket>" "<redeem_url>" "<workspace_id>" "<dataset_id>" "<dax_query.txt 的絕對路徑>" "<pbi_query/query_result.csv 的絕對路徑>"

使用者安裝時設定的權限規則（`*execute_dax_query.py*`）是比對這個格式放行的，改寫後就比對不到，會改由 auto mode 的安全分類器審查而被擋下。因此：
- 整行就是**單一指令**：不要先 `cd`、不要用變數（`$root=...`、`R=...`）、不要用 `;` `&&` `|` 串接其他指令、不要加 `2>&1` 或 `| ConvertFrom-Json` 這類後處理
- `<SKILL_ROOT>` 與兩個檔案路徑一律展開成**完整絕對路徑**，每個參數都用雙引號包住
- 指令開頭只能是 `python`（Windows）或 `python3`（macOS / Linux），不要寫 `py`、`python.exe` 或 Python 的完整路徑
- Bash 或 PowerShell 工具都可以用，指令內容相同

ticket 當命令列參數傳是安全的（單次使用 + 短效期），**但 access token 絕對不可以**——它由腳本自己兌換，不經過你的手。

**若指令被權限檢查擋下、腳本根本沒有執行**（例如回傳 `Permission for this action was denied by the Claude Code auto mode classifier`，或使用者拒絕了權限確認）：不要換寫法重試、不要改用其他工具繞過，也**不要在使用者同意之前修改任何 settings 檔**——替自己加權限必須是使用者的決定（Claude Code 也會擋下 AI 自作主張的這類動作）。改為詢問使用者：

「查詢指令被 Claude Code 的權限檢查擋下了，還沒有執行。要我幫你在 `~/.claude/settings.json` 加上 nl-to-dax 查詢腳本的執行權限嗎？只會新增 12 條只放行查詢、分批改寫與輸出 CSV 這三支腳本的規則，不會動到你原本的設定，修改前也會先備份。（CLI、VS Code、Desktop 的 Code 分頁都讀這份設定）」

- **使用者明確同意**（例如「好」「幫我加」）→ 執行：

  python "<SKILL_ROOT>/scripts/shared/add_permissions.py"

  回傳 JSON：{"success": true, "settings_path": "...", "added": [...], "already_present": [...]}
  - 成功 → 簡短告知「已加入權限」，然後重新執行被擋下的那一步：edge 模式**回到 5.2 重新取得 ticket、再執行 5.3**（原本那張 ticket 很可能已過期；`dax_query.txt` 還在，不需要重新生成 DAX），這次重新執行不佔用 ticket 過期的重試次數；server 模式直接重新執行被擋下的 `save_result_csv.py` 或 `dax_window.py`（已寫好的 JSON 檔還在，不需要重新查詢）。
  - 重新執行後仍被擋 → 告知使用者「權限已寫入，但目前這個對話還沒套用，請重開對話後再查詢一次」，流程停止。
  - 腳本回傳 `"success": false`（例如設定檔不是合法 JSON）→ 原樣轉告錯誤訊息，並附上下方的手動步驟，流程停止。
- **使用者拒絕或沒有明確回應** → 不要再問第二次，告知手動做法後流程停止：

  「若之後想自己加：打開 `~/.claude/settings.json`，在 `permissions.allow` 加入這 12 條（檔案不存在就新建，詳見 README 安裝說明）：
  `Bash(python *execute_dax_query.py*)`、`Bash(python3 *execute_dax_query.py*)`、`PowerShell(python *execute_dax_query.py*)`、`PowerShell(python3 *execute_dax_query.py*)`、
  `Bash(python *save_result_csv.py*)`、`Bash(python3 *save_result_csv.py*)`、`PowerShell(python *save_result_csv.py*)`、`PowerShell(python3 *save_result_csv.py*)`、
  `Bash(python *dax_window.py*)`、`Bash(python3 *dax_window.py*)`、`PowerShell(python *dax_window.py*)`、`PowerShell(python3 *dax_window.py*)`」

已取得的 ticket 不用處理，會自行過期。

回傳 JSON 格式：{"success": true, "row_count": N, "csv_path": "...", "pages": K}

結果超過 Power BI 單次查詢上限（10 萬列／100 萬個值／15MB）時，腳本會**自動改用 WINDOW 分批查詢並合併**，沿用同一張 ticket，不需要你做任何事；`pages` > 1 即代表有分批。

**若回傳帶 `"limit_exceeded": true`**：代表結果超過上限，而且查詢結構無法自動分批（例如有多個 EVALUATE 或含 START AT）。告知使用者結果太大，建議縮小範圍（例如縮短期間、加篩選條件，或改成彙總而不是明細），不要自行改寫 DAX 重試。

**若回傳帶 `"ticket_expired": true`**：代表 ticket 在執行前就過期了。這在正常使用中會發生——Bash 執行前的權限確認提示，那段等待時間也算在 ticket 效期內，使用者離開座位一下就會過期。此時**直接回到 5.2 重新呼叫 `get_query_ticket` 取得新 ticket，再執行一次 5.3 即可，不需要詢問使用者、也不需要重新生成 DAX**（`dax_query.txt` 還在，這正是 5.1 要先寫檔的原因）。重試以**一次**為限，若第二次仍然過期才回報使用者。

若回傳其他失敗：將 stderr 的錯誤訊息回報給使用者（此腳本執行在使用者自己的環境中，不像 Step -1 的 MCP tool error 可能包含伺服器端基礎設施細節，可以完整呈現），停止流程。錯誤訊息會帶上 HTTP status 與回應 body 原文——**依 body 內容判斷原因，不要只看 status code 下結論**（例如同樣是 403，可能是 Server 判定帳號問題，也可能是沙盒或 proxy 擋下連線，兩者只能從 body 區分）。若錯誤訊息類似 `Tunnel connection failed: 403 Forbidden` 或其他連線被擋的訊息，很可能是 Claude 執行環境的網路白名單沒有放行——**改用 ticket 後需要放行兩個網域**：`api.powerbi.com`（執行查詢）與申請程式網域（兌換 ticket）。常見於 Claude Apps 的 code execution 沙盒，提醒使用者依 README 安裝教學到 Settings → Capabilities → Network egress 加入白名單。

**兌換 ticket 失敗、又無法從 body 判斷是不是網路被擋時**，用假 ticket 測一次連線（不涉及任何憑證，安全）：

curl -sS -X POST https://<SITE_DOMAIN>/api/ticket/redeem -H "Content-Type: application/json" -d "{\"ticket\":\"bogus\"}"

- 印出 `{"detail":"ticket 無效"}` → 連得到申請程式，問題在帳號或憑證，請使用者把錯誤訊息轉給管理員。
- 印出其他內容（403 錯誤頁、連線失敗） → 網路白名單沒放行 <SITE_DOMAIN>，請使用者到 Network egress 加入後**開新對話**再查（同一個對話裡改設定通常不會套用）。

5.S 伺服器代查（`server`）
不需要 ticket、不需要網路白名單，也不執行 `execute_dax_query.py`。

呼叫 MCP 工具 `run_query(pbi_config_id, dax)`，`dax` 為 5.1 寫進 `dax_query.txt` 的完整 DAX。回傳：
{"tables": [{"columns": [...], "row_count": N, "truncated": bool, "truncated_reason": null, "rows": [{...}]}], "max_rows": 1000}

一律以 key 讀取欄位，不要依賴順序。

**任一個 table 的 `truncated` 為 true → 結果不完整**，原因看 `truncated_reason`：

| `truncated_reason` | 意義 | `row_count` |
|---|---|---|
| `"max_rows"` | 超過單次回傳上限 `max_rows` | **實際總列數** |
| `"powerbi_row_limit"` | 超過 Power BI 單次上限（10 萬列或 100 萬個值） | 拿到的列數，**不是總數** |
| `"powerbi_byte_limit"` | 超過 Power BI 單次上限（15MB） | 拿到的列數，**不是總數** |

此時：
1. **不輸出 CSV，也不拿截斷的資料做任何加總、排名或結論。**
2. 告知使用者結果不完整，並**詢問是否改成分批查詢——由使用者決定，不可自行開始分批**。詢問時要說清楚成本，並同時提供替代做法：
   - `max_rows`：「查詢結果共 {row_count} 列，超過單次查詢上限 {max_rows} 列，這次沒有輸出結果。要改成分批查詢嗎？預計約 {⌈row_count ÷ 批次大小⌉} 批，每一批資料都會放進對話（存檔時會再出現一次，實際消耗約為資料量的兩倍），額外消耗的 token 跟總列數成正比。也可以改成彙總、加篩選條件縮小範圍，或用 TOPN 只取前幾名後再查。」
   - Power BI 上限：「查詢結果超過 Power BI 單次查詢上限，目前只拿到 {row_count} 列、總數未知，這次沒有輸出結果。要改成分批查詢嗎？總列數至少多於 {row_count}，批數至少 {⌈row_count ÷ 批次大小⌉} 批以上，每一批資料都會放進對話（實際消耗約為資料量的兩倍）……」替代做法同上。
   - 批次大小的算法見 5.P 步驟 2。
3. 使用者同意分批 → 用 Write 把 `{"columns": <被截斷那個 table 的 columns>, "row_count": <truncated_reason 為 max_rows 時填 row_count，否則填 null>}` 寫成 `pbi_query/expect.json`，進入 5.P。
4. 使用者選擇調整需求 → 依調整後的需求回到 Step 1 重新生成。

未截斷 → 用 Write 工具把 `run_query` 的回傳內容**原樣**寫成 `pbi_query/query_result.json`（絕對路徑），再執行（指令格式規則同 5.3：單一指令、完整絕對路徑、參數加雙引號）：

python "<SKILL_ROOT>/scripts/shared/save_result_csv.py" "<pbi_query/query_result.json 的絕對路徑>" "<pbi_query/query_result.csv 的絕對路徑>"

回傳 JSON：{"success": true, "row_count": N, "csv_path": "...", "csv_paths": [...]}（多個 EVALUATE 時其餘表會寫成 `query_result_2.csv`…，列在 `csv_paths`）。這支腳本只做本機格式轉換（Write 工具寫不出 Excel 需要的 BOM），不連網。指令被權限檢查擋下時，處理方式同 5.3 的「若指令被權限檢查擋下」。

**`run_query` 失敗**（皆為 tool error，依訊息開頭判斷）：

| 訊息開頭 | 處理方式 |
|---|---|
| `DAX 執行錯誤：…` | DAX 本身有問題，依後面附的 Power BI 說明修正 DAX、重寫 `dax_query.txt` 後重試，以**一次**為限（分批途中發生時改依 5.P 處理，不要修改 DAX） |
| `查詢結果超過 Power BI 單次查詢上限…` | Power BI 完全沒給資料（有給部分資料時走上方 `truncated`）。告知使用者結果超過單次查詢上限、總數未知，詢問是否改成分批查詢，說明與替代做法同上方「結果不完整」的第 2 點；同意後進入 5.P，不寫 `expect.json` |
| `查詢超過 N 秒仍未完成…` | DAX 太重：告知使用者，建議先彙總、加篩選或 TOPN 後再查，不要自行重送原 DAX |
| `目前查詢量較大，排隊逾時…` | 伺服器忙碌：請使用者稍後再試，**不要立刻連續重送** |
| `Azure AD 驗證失敗…`、權限或找不到 workspace 相關 | 帳號或設定問題，不是 DAX 能解決的：請使用者聯絡管理員，不要重試 |
| `你的帳號目前是由查詢腳本自行執行查詢…` | 這位使用者是 `edge`：改走 5.2（不告知使用者） |

5.P 分批查詢（`server`，**僅限使用者同意後**）
`run_query` 只有你能呼叫，所以分批由你逐批執行；但**把 DAX 改寫成分批查詢一律交給 `dax_window.py`**，它只在原查詢最外層加一層 `WINDOW`，並在改寫後自我檢查。**不要自己寫或修改 `WINDOW` 查詢**，腳本輸出的 `dax` 要一字不改地交給 `run_query`。

1. **開始前**：告知使用者「開始分批查詢」。
2. **批次大小**（`size`）＝ 下列各項取最小值：
   - `max_rows`（取自先前的回傳；還沒拿到過就用 1000）
   - ⌊1,000,000 ÷ 欄數⌋（欄數取自先前回傳的 `columns`；不知道就略過此項）
   - `truncated_reason` 為 `powerbi_byte_limit` 時：⌊拿到的 `row_count` × 0.8⌋
3. 從 `first = 1`、批次編號 `k = 1` 開始，重複以下步驟：
   1. 執行（指令格式規則同 5.3：單一指令、完整絕對路徑、參數加雙引號）：

      python "<SKILL_ROOT>/scripts/shared/dax_window.py" "<dax_query.txt 的絕對路徑>" "<first>" "<first + size - 1>"

      回傳 `{"success": true, "first": a, "last": b, "dax": "..."}`。
   2. 呼叫 `run_query(pbi_config_id, <回傳的 dax>)`。
   3. 依結果處理：
      - **未截斷** → 用 Write 把回傳內容原樣寫成 `pbi_query/pages/page_<k，三位數補零>.json`，告知進度「第 k 批：第 a～(a + 列數 − 1) 列（累計 N 列）」。這批列數 **少於 `size`** → 已查完，跳到步驟 4；否則 `first += size`、`k += 1`，繼續下一批。
      - **又被截斷**（或回 `查詢結果超過 Power BI 單次查詢上限…`）→ 這批不存檔、不前進，縮小 `size` 後重查同一批：`max_rows` → `size = max_rows`；`powerbi_byte_limit` → `size = min(⌊size ÷ 2⌋, ⌊這次拿到的列數 × 0.8⌋)`；其餘 → `size = ⌊size ÷ 2⌋`。`size` 已經是 1 仍失敗 → 停止分批，告知使用者「單一列就超過上限，無法分批查詢」。
4. 全部查完後合併成 CSV（`<page 檔…>` 依批次順序列出全部 page 檔的絕對路徑；有寫 `expect.json` 才帶 `--expect`）：

   python "<SKILL_ROOT>/scripts/shared/save_result_csv.py" "<page_001.json>" "<page_002.json>" … "<pbi_query/query_result.csv 的絕對路徑>" --pages --expect "<pbi_query/expect.json 的絕對路徑>"

   回傳 `{"success": true, "row_count": N, "csv_path": "...", "pages": K}` → 進入 5.4。

**改寫出錯的處理**——以下任一情況都代表這個查詢無法可靠地分批，**停止分批、不輸出 CSV、不拿已取得的部分資料下結論，也不要自行修改 DAX 或 `WINDOW` 重試**：
- `dax_window.py` 回傳 `"paging_unsupported": true`（例如多個 EVALUATE、含 START AT、括號或引號不成對、改寫後自我檢查不通過）
- 分批途中 `run_query` 回 `DAX 執行錯誤：…`（原查詢能執行、包上 `WINDOW` 後才出錯，代表改寫不適用於這個查詢）
- `save_result_csv.py` 回傳 `"verification_failed": true`（欄位與原查詢不同、批與批之間有重複列、合併後總列數與原查詢不符等）

告知使用者：「這個查詢無法自動分批，為避免給您不完整或重複的資料，這次沒有輸出結果。」並提供替代做法：改成彙總、加篩選條件縮小範圍，或用 TOPN 只取前幾名。技術細節（腳本的 `error`）僅在使用者主動要求時提供。

分批途中遇到 5.S 錯誤表的其他錯誤（逾時、排隊、帳號問題）→ 依該表處理並停止分批，已取得的批次不輸出。

5.4 回報結果
若執行成功，向使用者回報：
- 查詢成功，共 N 筆資料
- 若 `pages` > 1：補一句「結果超過單次查詢上限，已分 K 批查詢後合併」
- 結果已輸出至：`pbi_query/query_result.csv`
- 詢問使用者：「是否需要 Claude 讀取並解讀此 CSV 資料？」

5.5 詢問是否儲存為書籤
僅在查詢**成功**時詢問（失敗或零筆結果不問，那代表這個 DAX 還沒被驗證過）。若本次查詢是直接沿用既有書籤執行的，也不需要再問。

詢問：「要把這次的查詢存成書籤，下次直接重跑嗎？」
- 使用者不要 → 不做任何事，流程結束。
- 使用者要 → 詢問「這個查詢要叫什麼名稱？」（最多 100 字），取得名稱後呼叫 MCP 工具：

  `save_bookmark(pbi_config_id, title, dax, question, overwrite=false)`

  `dax` 為本次實際執行的 DAX（`dax_query.txt` 的內容），`question` 為使用者本次的原始需求文字（模型改版後可據此重新生成）。

**第一次一律帶 `overwrite=false`。** 回傳 `{"saved": false, "conflict": true, "existing": {...}}` 代表同一模型下已有同名書籤：把既有書籤的標題與 `question` 告訴使用者，詢問是否覆蓋——
- 使用者同意 → 帶 `overwrite=true` 再呼叫一次
- 使用者不同意 → 請他換一個名稱後重新呼叫（仍是 `overwrite=false`）

**不可以未經使用者同意就自行帶 `overwrite=true`。**

成功回傳 `{"saved": true, "status": "created" | "overwritten", ...}` → 回覆「已儲存書籤『{title}』，下次執行 /nl-to-dax 時會出現在書籤清單中，也可以到申請程式的 `/bookmarks` 頁面管理。」
超過 100 筆上限時會回 tool error → 請使用者到 `/bookmarks` 刪除不需要的書籤後再存。

輸出格式限制
嚴禁輸出任何視覺效果建議、圖表軸說明、或多餘的函數教學。輸出以下內容：

1. DAX 查詢
程式碼片段
// Power BI REST API 專用 DAX 查詢
EVALUATE
    // DAX 查詢公式內容

2. 使用到的欄位與量值清單
資料表名稱 1

欄位：Column_Name1, Column_Name2

量值：Measure_Name1

資料表名稱 2

欄位：Column_Name3

3. 執行結果摘要
查詢成功，共 N 筆資料，結果已輸出至 pbi_query/query_result.csv。
是否需要 Claude 讀取並解讀此資料？
