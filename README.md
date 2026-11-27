# nl-to-dax (mcp-oauth branch)

A Claude Skill that turns natural-language requests into DAX queries, built for the Power BI REST API, generating and executing the query through multi-stage reasoning.

## Branches

This skill is maintained across three branches, split by how credentials are obtained, for different deployment scenarios:

| Branch | Use case | Authentication |
|---|---|---|
| `solo` | Personal/self-service use, no centralized Server | Azure AD Tenant ID / Client ID / Client Secret configured directly in the skill |
| `server-token` | Team/org use, current approach | Request a `PBI_MASK_KEY` from the Server, exchanged for an access token |
| `mcp-oauth` | Team/org use, next-generation approach | MCP connector + OAuth — the skill never touches any credential |

The following describes **this branch (`mcp-oauth`)**'s installation and usage. Authentication is MCP connector + OAuth — no key of any kind to apply for or fill in.

---

## Features

| Feature | Description |
|---|---|
| MCP authentication | OAuth authorization completes in Claude's Settings → Connectors; the skill never holds Azure AD secrets |
| Multi-model support | Supports multiple Power BI datasets; lists available models at startup |
| Model overview | Prefers the admin-authored model description (token-efficient); falls back to auto-summarizing tables and measures |
| Smart filter application | Matches request keywords against filter rules and applies them to the DAX query |
| Relationship validation | Automatically validates table relationships; asks the user when there's a gap |
| DAX generation | Emits complete, REST-API-compliant queries (including `EVALUATE`) |
| API execution | Runs the query the way your admin configured: **edge** (default) obtains a single-use, short-lived ticket via MCP; the query script redeems it for an access token in its own memory and calls the Power BI REST API directly — the token never enters the conversation, the command line, or disk, and oversized results are fetched in batches automatically. **server** has the credential server run the query (`run_query`), with a per-query row cap |
| Query bookmarks | Save a successful query under a name; it's stored in your credential-server account (survives new machines and new conversations), listed at the bottom of the model overview next time, ready to re-run directly or regenerate from the original request |

---

## Requirements

- Claude, in any MCP-connector-capable interface (e.g., Claude Code, Claude Apps)
- The nl-to-dax MCP connector added under Settings → Connectors
- Python 3.9+ (standard library only, no third-party packages). The MCP half of the flow doesn't need it, but query execution and CSV output do (in both query modes) — the skill checks this up front rather than failing at the last step
- Git (optional; used only for the skill's version-check feature, unrelated to authentication; silently skipped if unavailable or offline)
- **If running in Claude Apps with the edge query mode** (the default; server mode doesn't need this): its code execution sandbox blocks outbound connections to unknown domains by default. Go to Settings → Capabilities → Network egress and allow **both**:
  - `api.powerbi.com` — executing the DAX query
  - your credential server's domain — redeeming the query ticket

  Missing either produces an error like `Tunnel connection failed: 403 Forbidden`. Note the MCP connector itself still works (it doesn't go through the sandbox network), which makes this easy to misdiagnose as a credential problem.

---

## Installation

1. Place the entire `nl-to-dax/` directory in a path Claude reads for skills (project-level `.claude/skills/nl-to-dax/` or user-level `~/.claude/skills/nl-to-dax/`)
2. Copy `nl-to-dax/config/site_domain.json.example` to `nl-to-dax/config/site_domain.json`, and fill in the `site_domain` field with the credential application server's actual domain (e.g. `nl-to-dax.example.com`, no `https://` prefix)
3. *(Optional, enables self-update)* Copy `nl-to-dax/config/update_source.json.example` to `nl-to-dax/config/update_source.json` and fill in `repo_url` — the repository this skill is distributed from (SSH or HTTPS, whichever your local git credentials are set up for). Without it, version checking and self-update are silently skipped.

   The updater locates the skill inside the repository automatically, whether the repo *is* the skill (`SKILL.md` at its root) or nests it in a subdirectory of any name. Add `"skill_subdirectory"` only to override that — `""` for a repo that is the skill, or an explicit folder name.
4. **(Required for Claude Code users) Allow the query script to run**: add these rules to `~/.claude/settings.json` (create the file if needed; if you already have `permissions.allow`, merge the twelve rules in; if a query gets blocked, the skill also offers to add them for you):

   ```json
   {
     "permissions": {
       "allow": [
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
         "PowerShell(python3 *dax_window.py*)"
       ]
     }
   }
   ```

   The last eight are for the server query mode: `save_result_csv.py` converts results to CSV and `dax_window.py` rewrites a query into batches (both local only, no network). Edge mode doesn't use them, but adding them now saves reconfiguring if your admin switches your mode later.

   **Why**: the query script sends the one-time ticket to the credential server to redeem it, and Claude Code's auto mode classifier blocks that as `[Data Exfiltration]` — the script never runs (the server sees the ticket issued but never redeemed). Allow rules are evaluated before the classifier, so a match runs immediately.
   - SKILL.md declares the same rules in `allowed-tools`, but by design that grant **lasts only for the turn that invokes the skill** and clears on your next message. By the time this skill executes the query it's usually a later turn (model selection, clarifying the request), so this setting is still needed
   - Put it in **user-level** `~/.claude/settings.json`: project-level `.claude/settings.json` isn't loaded in folders you haven't trusted
   - Add both the `Bash(...)` and `PowerShell(...)` rules: on Windows Claude often runs commands through the PowerShell tool, where Bash rules don't apply
   - **No space** after `.py` (not `*execute_dax_query.py *`) — otherwise it fails to match when the path is double-quoted
   - Don't broaden this to something like `Bash(python *)`: auto mode drops interpreter wildcard rules that allow arbitrary code
   - **Admins can push this to everyone**: on Team / Enterprise plans, an Owner can paste the same `permissions` JSON into claude.ai → Organization settings → Claude Code → Managed settings, so members don't have to configure it individually
   - This is a Claude Code setting and doesn't apply to Claude Apps (which needs the Network egress setup from Requirements instead)

---

## First-time setup

Type `/nl-to-dax` in a conversation — if the MCP connector isn't connected yet, the skill walks you through it.

**If your AI app supports an OAuth connector UI (e.g., a Settings → Connectors screen, such as Claude Code or Claude Apps):**

1. If you don't have an account on the credential application server yet, register on the site
2. Notify and wait for admin approval
3. Once approved, add the MCP server in Claude:
   - Name: `nl-to-dax_credential-server`
   - URL: `https://{credential-server-domain}/mcp`
   - Wait for the login page that opens automatically, and log in with your credential-server account
4. Re-run `/nl-to-dax` (CLI users: start a new conversation for it to take effect)

**If your AI app doesn't support an OAuth connector UI (no Settings → Connectors screen — you configure MCP servers via a config file instead):**

1. If you don't have an account on the credential application server yet, register on the site
2. Notify and wait for admin approval
3. Once approved, log in at `https://{credential-server-domain}/` and issue an MCP-use token
4. Using that token, build an MCP server config per your AI app's own spec (URL: `https://{credential-server-domain}/mcp`)
5. Re-run `/nl-to-dax`

> **Note**: account approval is only one prerequisite — the admin must also complete Azure AD credential setup and semantic model assignment before login succeeds. If login fails after approval, it isn't a connection-setup issue, it's a backend-configuration matter — please check with the admin.

---

## Directory structure

```
nl-to-dax/
├── nl-to-dax/                    # Skill root directory (<SKILL_ROOT>)
│   ├── SKILL.md                  # Skill instructions (read by Claude)
│   ├── VERSION                   # Current version (major.build, e.g. 0.1)
│   ├── config/
│   │   ├── site_domain.json.example  # Credential-server domain template; copy to site_domain.json on install and fill in the actual domain
│   │   └── update_source.json.example # Source repository for self-update; copy to update_source.json and fill in repo_url
│   └── scripts/
│       └── shared/
│           ├── preflight.py            # Startup pre-check: Python env, file integrity, update status, legacy bookmarks pending migration
│           ├── integrity.py            # Compares against the manifest; restores the official files if the skill was modified
│           ├── check_update.py         # Daily version check (compares remote git tags), unrelated to authentication
│           ├── update_skill.py          # Updates the local skill to a given version; never touches your config
│           ├── execute_dax_query.py    # edge: redeems the one-time ticket for a token in memory, then calls the Power BI executeQueries API (batches oversized results)
│           ├── save_result_csv.py      # server: converts the run_query result to CSV (Excel-compatible encoding); verifies and merges batches
│           ├── dax_window.py           # Rewrites a query into a WINDOW batch for rows N–M (shared by both modes), self-checked after rewriting
│           ├── add_permissions.py      # With your consent, adds the query scripts' permission rules to ~/.claude/settings.json
│           └── legacy_bookmarks.py     # One-time migration of old local bookmarks to the credential server
└── README.md
```

Generated at runtime (not version controlled):

```
<your current working directory>/
└── pbi_query/
    ├── dax_query.txt             # The DAX that was run
    ├── query_result.json         # server mode: raw run_query result
    ├── expect.json               # server mode, batched: the original query's columns and row count, used to verify the merge
    ├── pages/page_001.json …     # server mode, batched: raw result of each batch
    └── query_result.csv          # Query result
```

> Semantic model structure (`relationships`/`tables`) and bookmarks are fetched in real time through the MCP connector — nothing is cached locally.

---

## Usage

Type `/nl-to-dax` in Claude and describe the data you need (Chinese or English):

```
Example: list monthly order count and total amount by city, sorted by city
```

Not sure what it can do? Type `/nl-to-dax help` to list every feature — it doesn't run any query.

The skill automatically runs: MCP auth check (`list_models`) → model selection and full structure retrieval (`get_model_detail`) → model overview → DAX generation → execution in the query mode your admin configured → CSV output:

| Query mode | Flow | Limits |
|---|---|---|
| **edge** (default) | One-time ticket (`get_query_ticket`, fetched fresh for every query, never cached) → the script redeems it and queries Power BI directly | Results over Power BI's per-query limit (100k rows / 1M values / 15MB) are batched and merged automatically; Claude Apps needs Network egress set up |
| **server** | The credential server runs the query (`run_query`) and returns the result to the conversation | At most `max_rows` rows per query (default 1000); over that, the skill withholds the incomplete result and asks whether to fetch it in batches (every batch enters the conversation, so token cost grows with the row count) or to aggregate, filter, or use TOPN instead |

The mode is set per user by the admin; the skill detects it automatically and users can't pick it themselves; the skill never brings up the query mode with users.

---

## Filter rules

Filter rules automatically apply business-rule filters when generating DAX. They're centrally maintained by admins at `/admin/pbi-configs` on the credential application server, and retrieved through the `filters` field of the `get_model_detail` MCP tool. To add or adjust filter rules, contact an admin — no modification to the skill itself is needed.

If an admin has configured multiple **query modes** for a model, the skill asks which one to use before fetching its structure (via `list_models`' `query_modes` field, passed as `mode_id` to `get_model_detail`). If an admin has configured **column aliases**, the skill maps the words you use for a column (e.g. "region") to the actual column, and translates colloquial terms (e.g. "the north region") into the actual underlying column value before generating DAX.

---

## Query bookmarks

After a query succeeds, the skill offers to save its DAX under a name you choose. Bookmarks are stored in your credential-server account, so they survive new machines, other AI apps, and new conversations (Claude Apps included). On subsequent runs, bookmarks for the selected model are listed at the bottom of the model overview — just name one to re-run it, or say "delete bookmark xxx" to remove it. You can also view, delete, or export them to share with colleagues on the credential server's `/bookmarks` page.

A bookmark with the same name is never silently overwritten: the skill shows you the existing one and asks first. Each user can keep up to 100.

Each bookmark stores both the **DAX** and the **original natural-language request**, so reusing it gives you two options:

- **Run the saved DAX** — skips the reasoning steps; fastest and most token-efficient
- **Regenerate from the original request** — re-runs DAX generation, picking up the latest filter rules, query modes, column aliases, and model structure

The second option exists because saved DAX is frozen: if it was generated with a literal date range (rather than a relative function like `TODAY()`), or an admin has since changed the filter rules, re-running it verbatim returns stale results. The skill flags bookmarks containing literal dates when you reuse them. After the semantic model changes version, bookmarks saved against an older version are marked "regenerate recommended" and the skill won't run them directly (tables or columns may have been renamed).

> **Upgrading from an older version**: older versions stored bookmarks locally in `<SKILL_ROOT>/config/bookmarks.json`. On the first run after upgrading, the skill offers to upload them to your account; either way the old file is renamed to `bookmarks.migrated.json` as a backup, and you won't be asked again.

---

## Updates

The skill checks the remote repository for a newer version tag at most once a day. All three branches share one repository and therefore one tag namespace, so tags are branch-prefixed (`mcp-oauth/v1.1`) and each branch only ever considers its own — a `solo` install can never be told that an `mcp-oauth` release is an update for it. When one is found it tells you and offers to update — it never updates on its own, since that would rewrite the skill's own files mid-run.

Accepting runs `update_skill.py`, which shallow-clones the target tag and overwrites only code (`SKILL.md`, `VERSION`, `scripts/`, and `config/*.example`). `scripts/` and `filters/` are mirrored exactly — files deleted upstream are deleted locally too, so old versions' leftovers don't accumulate. **Your own files are never touched**: `site_domain.json`, `update_source.json`, and in fact any non-`.example` `.json` under `config/`. Everything is backed up before being overwritten or removed and restored automatically if anything fails, so a failed update can't leave the skill half-broken.

The new version takes effect in your **next** conversation — the current one already has the old instructions loaded.

Requires `repo_url` in `config/update_source.json` (see Installation). Without it, both the check and the update are silently skipped.

---

## Notes

- The skill holds no underlying credentials such as Azure AD secrets. What reaches the conversation is only a single-use ticket (default 300s TTL); the access token itself is redeemed inside `execute_dax_query.py` and never leaves that process
- What the query script receives is the ticket, not the token. A ticket is single-use and expires in 300 seconds by default, so it's nearly worthless even if it shows up in a command line or the conversation log; the real access token stays inside the script's process from redemption to use — never written to disk, never on a command line
- Semantic models and query results are both fetched in real time; there's no local-cache staleness issue when admins change a user's assigned models
- In edge mode the Server does not execute queries — it only issues tickets; DAX queries are sent directly to the Power BI REST API by the skill via `execute_dax_query.py`, so concurrent queries from multiple users can't block the Server. In server mode the credential server runs the query, which makes the query log fully auditable at the cost of a per-query row cap
- Both modes leave a query record in the admin's access history (in edge mode, the DAX the skill declares when requesting the ticket)
