# CLAUDE.md

This file provides guidance to Claude Code (claude.ai/code) when working with code in this repository.

## Running the server

```bash
REFRESH_API_KEY=mysecret WEATHER_LOCATION="Taipei" uv run python server.py
```

The server listens on port 5555 by default; override with `PORT=<n>`. AnkiConnect must be running inside Anki on the same machine (port 8765).

Env vars:
- `REFRESH_API_KEY` — protects `/sync` and `/api/podcasts/sync`; if unset, both endpoints are unprotected
- `WEATHER_LOCATION` — city name passed to wttr.in (default: `Taipei`)
- `OVERCAST_DB` — path to overcast-to-sqlite database (default: `overcast.db`)
- `OVERCAST_AUTH` — path to overcast-to-sqlite auth cookie file (default: `auth.json`)
- `OVERCAST_CLI` — overcast-to-sqlite binary name/path (default: `overcast-to-sqlite`)
- `DASHBOARD_DB` — app-owned SQLite file for package tracking (default: `dashboard.db`)
- `USPS_CLIENT_ID` / `USPS_CLIENT_SECRET` — USPS APIs consumer key/secret from developers.usps.com; when either is unset the Packages widget degrades to stored numbers + links, with no carrier calls
- `USPS_CACHE_TTL` — seconds before a package's status is re-fetched from USPS (default: `900`)
- `ANKI_BUSY_TIMEOUT` — seconds `anki_request()` keeps retrying while AnkiConnect reports a sync/import/profile switch in progress ("Collection lifecycle operation is active.") before giving up (default: `45`)
- `ANKI_SYNC_TIMEOUT` — seconds `POST /sync` waits for the AnkiWeb sync to finish before returning an error (default: `120`)
- `PORT` — server port (default: `5555`)
- `CLAUDE_PROJECTS_DIR` — Claude Code transcript dir scanned for token usage (default: `~/.claude/projects`)
- `CLAUDE_WINDOW_HOURS` — rolling usage-window length in hours (default: `5`)
- `CLAUDE_WINDOW_TOKEN_LIMIT` — approximate per-window token budget for the progress bar (default: `20000000`); set to `0` to hide the bar
- `VLLM_BASE_URL` — inference endpoint; accepts a host root *or* a base already ending in `/v1`
- `VLLM_API_KEY` — sent as `Authorization: Bearer …`; for a Modal Endpoint this is the combined `wk-<id>.ws-<secret>` proxy token
- `VLLM_MODEL` — served model id (default: `Qwen/Qwen3.6-35B-A3B`)
- `VLLM_WARM_TIMEOUT` — total seconds to keep polling a cold endpoint (default: `720`)
- `VLLM_POLL_INTERVAL` — seconds between warm-up polls (default: `5`)

The `VLLM_*` group is read from `.env` *before* the ambient shell (`env_file_first()` in `server.py`), because `~/.zshenv` exports a stale `VLLM_API_KEY` for a different endpoint and `load_dotenv()` will not overwrite an already-exported variable. Every other var uses normal precedence, so `FOO=bar uv run python server.py` still works.

## Architecture

`server.py` is the entire backend — Flask routes proxying AnkiConnect, wttr.in, and an Overcast SQLite database:

| Route | Description |
|---|---|
| `GET /` | Serves the dashboard SPA |
| `GET /favicon.ico` | Serves `static/favicon.ico` for browsers that ask for it unprompted |
| `GET /health` | Pings AnkiConnect, unauthenticated |
| `POST /sync` | Runs an AnkiWeb sync via `anki_sync()` and returns only once it has finished; `require_api_key` decorator |
| `GET /api/decks` | Returns sorted deck names from `deckNames` AnkiConnect action |
| `GET /api/stats?deck=X&year=Y` | Heatmap only — daily review counts for the year; `deck` accepts a comma-separated list and includes subdecks |
| `GET /api/today?deck=X` | Today's session stats, always anchored to current-day midnight UTC; same `deck` handling |
| `GET /api/total-time?deck=X` | All-time total hours (fetches all reviews with `startID=0`); same `deck` handling |
| `GET /api/weather` | Proxies `wttr.in/{WEATHER_LOCATION}?format=j1`; no external API key needed |
| `GET /api/podcasts?year=Y` | Per-show totals (all-time) + daily listening heatmap for the year |
| `POST /api/podcasts/sync` | Shells out to `overcast-to-sqlite save`; pulls fresh data from Overcast; `require_api_key` |
| `GET /api/packages` | Lists tracked packages, opportunistically refreshing stale non-delivered ones; returns `live` = whether USPS credentials are configured |
| `POST /api/packages` | Adds a tracking number (`{tracking_number, label}`); normalizes and validates it, `409` on duplicate; `require_api_key` |
| `DELETE /api/packages/<id>` | Removes a tracked package; `require_api_key` |
| `POST /api/packages/refresh` | Force-refreshes all non-delivered packages; `require_api_key` |
| `POST /api/anki/start-sync` | Opens Anki if AnkiConnect doesn't answer, syncs, then reads the new lines of AnkiLock's log for its result and goal; fails if AnkiLock logs nothing within `ANKILOCK_WAIT`; `require_api_key` |
| `POST /api/garden/refresh?data=real\|mock` | Shells out to `uv run pipeline refresh` in `GARDEN_PIPELINE_DIR` (pull from Drive, start servers; `mock` adds `--mock`, which skips the pull) and returns its output; `require_api_key` |
| `POST /api/garden/restart` | Shells out to `uv run pipeline restart` (restarts the sorter and canvas on the data they're using, no pull); `require_api_key` |
| `POST /api/garden/stop` | Shells out to `uv run pipeline stop` (stops the sorter and canvas, not the dashboard); `require_api_key` |
| `GET /api/usage/claude-code` | Reconstructs the current rolling token-usage window from `~/.claude/projects/**/*.jsonl` and returns totals + per-model breakdown; unauthenticated |

All AnkiConnect calls go through `anki_request(action, **params)`, which POSTs to `http://localhost:8765` using the AnkiConnect v6 JSON protocol. Responses are flat lists: `[reviewTime_ms, cardId, usn, ease, ivl, lastIvl, factor, time_ms, type]` — key indices are `[0]` ts, `[3]` ease, `[5]` lastIvl, `[7]` time_ms, `[8]` type.

The one exception is sync. The legacy `sync` action now only queues the sync and returns right away, so widgets refreshed after it read pre-sync data. `anki_sync()` uses AnkiConnect's JSON-RPC endpoint (`POST /api/v1`) instead: `collection.sync` returns an `operationId`, which it polls with `operations.get` until the state is `succeeded`/`failed`/`cancelled`.

That AnkiConnect sync path never fires Anki's `sync_will_start`/`sync_did_finish` hooks, so add-ons that act after a sync (AnkiLock) do nothing on a dashboard sync. `anki_addon/ankiconnect_sync_hooks/` is a tiny Anki add-on that wraps AnkiConnect's `Gui.collection_sync` to fire them; it's installed by symlinking that folder into `~/Library/Application Support/Anki2/addons21/`. Check `~/Library/Application Support/AnkiLock/ankilock.log` for `Trigger: 'ankiweb_sync_finish'` after a dashboard sync to confirm it's working.

`/api/stats` and `/api/today` are intentionally separate so year navigation in the heatmap never resets the today's stats display.

### The `deck` parameter

`/api/stats`, `/api/today` and `/api/total-time` all take `deck` and route it through
`_expand_decks()`, which does two things AnkiConnect will not:

- **Subdecks are included.** `cardReviews` matches one deck name *exactly* — unlike Anki's
  own `deck:X` search it does not recurse — so `LifeLongLearning::Evan Chinese Vocab` alone
  returns only ~1.7k of its ~9k reviews; the rest live in its subdecks.
- **Multiple decks, comma-separated.** No deck name currently contains a comma; that's the
  separator. Rows are concatenated with no dedupe, which is safe because a card lives in
  exactly one deck.

A name that doesn't exist in `deckNames` yields `404 no such deck` instead of a silent
zero — decks get moved and renamed, and a reorg previously blanked every Anki widget with
no visible error. The dashboard's deck list lives in one place, `state.deck` in
`templates/index.html`; `DEMO_DECK` in `server.py` mirrors it for the static snapshot.

### Podcast data (`/api/podcasts`)

Reads from `overcast.db` (produced by `overcast-to-sqlite`). Episode durations are not stored in the Overcast export, so they are fetched from RSS XML on first load and cached permanently in a `episode_durations` table (`enclosureUrl PK, duration_seconds`). The gap query (`NOT EXISTS`) ensures each feed's RSS is only fetched when it has uncached played/in-progress episodes — subsequent requests are pure SQL.

Daily heatmap values use `DATE(e.userUpdatedDate)` for day assignment. Totals per day are capped at 86400s (24h) to prevent bulk "mark as played" sync events from inflating a single day.

### Package tracking (`/api/packages`)

Stored in **`dashboard.db`**, a separate app-owned SQLite file — deliberately *not*
`overcast.db`, which the external `overcast-to-sqlite` CLI rebuilds and could clobber.
`_dashboard_con()` creates the `packages` table on every connect, mirroring
`_ensure_duration_cache()`. Both files are already covered by the `*.db` gitignore rule.

Status comes from the official USPS APIs: `POST /oauth2/v3/token`
(`client_credentials`, bearer cached until 60s before expiry) then
`GET /tracking/v3/tracking/{number}`. **Scraping `tools.usps.com` server-side does not
work** — it returns `403` behind a bot wall — so the API is the only live-status path.

`_refresh_package()` skips the network when credentials are unset, when `checked_at` is
newer than `USPS_CACHE_TTL`, or when the status is already `Delivered` (unless forced),
so a dashboard reload never re-hits USPS. Carrier failures are written to the row as
status `Lookup failed` rather than raised, so one bad number can't break the list.

The v3 response schema is behind the USPS developer portal, so `_usps_track()` matches
keys permissively via `_pick()` and prints the raw payload once per process
(`[usps] raw tracking payload:`) — use that dump to pin the mapping if a field reads wrong.

## Frontend (`templates/index.html`)

Self-contained SPA — vanilla JS, no framework, Gruvbox dark color scheme via CSS variables (`:root` block at top of `<style>`).

**Favicon**: `static/favicon.svg` (three Gruvbox tiles on a `--bg` card) is the tab icon, linked in `<head>` with `static/apple-touch-icon.png` (180×180). `/favicon.ico` serves `static/favicon.ico`. All three are generated by `uv run --no-project --with pillow python scripts/make_icons.py` — edit its `SHAPES` and rerun rather than hand-editing the files. `snapshot_publish()` copies them into the snapshot dir via `copy_snapshot_assets()` so the demo's links resolve.

**Widget system**: Each widget is a plain JS object `{ init(), refresh() }` registered in the `WIDGETS` array at the bottom of the `<script>` block. `Promise.all(WIDGETS.map(w => w.init()))` boots them all in parallel. To add a new widget: add its HTML container, implement the object, push to `WIDGETS`.

**Current widgets** (in render order):
- `WeatherWidget` — fetches `/api/weather`, renders conditions + contextual alert chips
- `TodayWidget` — fetches `/api/today`, renders session stats; never re-fetches on year changes
- `ChineseTotalWidget` — fetches `/api/total-time` + `/api/podcasts` in parallel; shows combined hours with Anki/listening breakdown
- `PodcastWidget` — fetches `/api/podcasts?year=Y`; renders daily listening heatmap (orange/yellow) + per-show bar chart; year nav + ↺ button in header. The ↺ button calls `syncAndRefresh()`: hits `POST /api/podcasts/sync` first, then refreshes both `PodcastWidget` and `ChineseTotalWidget` in parallel.
- `AnkiWidget` — fetches `/api/stats` for heatmap + `/api/total-time`; year nav only re-calls `refresh()` which updates the heatmap only
- `PackagesWidget` — fetches `/api/packages`; renders saved tracking numbers with status, an add row (number + optional label), and a ↺ button. Its `syncAndRefresh()` (`POST /api/packages/refresh`) also runs from the header sync button. When the payload's `live` is false (no USPS credentials), each row shows a hint instead of a status line — the numbers and their links out to `tools.usps.com` still work.
- `ClaudeCodeWidget` — fetches `/api/usage/claude-code`; renders current-window token total, an optional progress bar (only when `CLAUDE_WINDOW_TOKEN_LIMIT > 0`), a reset countdown, and per-category/per-model chips. Lives in the Usage tab.

**Tabs**: A `.tab-bar` of `.tab-btn[data-tab=…]` toggles `.tab-pane#tab-<name>`. Tabs: `main` (the dashboard widgets), `tools` (button-only actions: Slack Backup, Obsidian Publish — these are wired via direct `addEventListener`, NOT in the `WIDGETS` array), and `usage` (`ClaudeCodeWidget` + a static link card to `modal.com/settings/usage`, since Modal exposes no API for remaining credits). The Claude Code window/limit are *reconstructed/approximate* — transcripts don't store Anthropic's real reset time or token cap.

**Heatmap**: Both the Anki and podcast heatmaps share `buildHeatmapGrid(gridEl, monthsEl, year, data, levelFn, cellClass, tooltipFmt)`. CSS class `.hm-grid` sets the 53×7 grid layout. `.hm-cell` uses a blue scale; `.phm-cell` uses an orange/yellow scale (thresholds: 0.5/1/1.5/2h). `startDow = (jan1.getDay() + 6) % 7` aligns Jan 1 to the correct day-of-week.

**Mobile**: `min-width: 0` on `.widget` prevents grid items from overflowing the viewport. `width: 100%` on `.heatmap-wrap` gives `overflow-x: auto` a definite width to scroll within. Breakpoint at 600px.

**Sync button** (header): fires Anki sync (`POST /sync`) and Overcast sync (`POST /api/podcasts/sync`) in parallel via `Promise.allSettled`. Each updates its own widgets on completion without blocking the other. The button re-enables and shows ✓/✗ once both settle.

`main.py` is an unused scaffold from `uv init`.
