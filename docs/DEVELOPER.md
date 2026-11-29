# drupal-hunter: Developer Guide

How the code is organised, why it's built this way, and how to extend it.
For usage, see [USER_GUIDE.md](USER_GUIDE.md).

**Four ways in, one core.** Every entry point runs on the same modules and the
same SQLite file:

| Entry point | Code path | Claude? |
|---|---|---|
| `dh list` / `show` / `sync` / … | `cli.py` → `pool`, `dossier`, sources | none |
| `/hunt` in Claude Code | `.claude/skills/hunt/SKILL.md` → shells out to `dh` | Claude Code session |
| `dh judge` / `dh hunt` | `cli.py` → `judge.py` | Claude API (optional SDK) |
| `dh serve` | `web.py` + `web/index.html` → same functions | Claude API for Judge buttons |

## 1. Design principles

1. **Standard library core, optional AI extra.** Everything except
   `dh/judge.py` runs on plain Python 3.11+ (`tomllib` is the reason for 3.11),
   with no `pip`. The Claude API features need the `anthropic` SDK in `.venv`.
   `judge.py` is imported lazily, so a missing SDK only disables `judge`,
   `hunt` and the UI's Judge buttons. Ask before adding any other dependency.
2. **Cheap before expensive.** Metadata filtering (free) → heuristic score
   (free) → dossier (network) → Claude's judgement (tokens). Every feature
   should keep expensive steps limited to the few issues that survive the
   cheap ones.
3. **Bounded data.** The tool never walks a whole issue queue. Each group has a
   fixed-size pool that is replaced on every sync.
4. **Read-only and polite.** It never writes to drupal.org or GitLab. Requests
   are spaced out (`min_interval`) and retried with backoff.
5. **Claude judges; code ranks.** The heuristic only orders candidates. Effort,
   fit and "what's left to do" are decided by Claude reading the dossier,
   either in Claude Code (rubric in `.claude/skills/hunt/SKILL.md`) or through
   the API (rubric in `judge.SYSTEM`). Keep the two rubrics consistent.
6. **Every entry point keeps working.** New features are added beside the
   existing paths, never by replacing them. A missing optional piece (SDK,
   API key, GitLab token) degrades one feature with a clear message; it
   doesn't break the rest.

## 2. Layout

```
drupal-hunter/
├── dh.sh                    launcher: uses .venv/bin/python if present, else python3
├── pyproject.toml           metadata; console script dh = dh.cli:main
├── projects.toml            groups, pool size, version cut-off, pre-filter rules
├── profile.toml             the user's skills; read by scoring and by Claude
├── .claude/skills/hunt/     Claude Code skill: assessment rubric + guardrails
├── docs/                    USER_GUIDE.md, DEVELOPER.md
├── data/                    (git-ignored) hunter.db, dossiers/*.md
└── dh/
    ├── __main__.py          python -m dh
    ├── cli.py               argparse commands, plain-text tables
    ├── config.py            paths, TOML loading, token lookup
    ├── net.py               HTTP client (urllib), html_to_text, time helpers
    ├── db.py                SQLite schema + upsert / tracking helpers
    ├── drupalorg.py         drupal.org api-d7 adapter (core)
    ├── gitlab.py            git.drupalcode.org GitLab v4 adapter (AI projects, all MRs)
    ├── pool.py              pool refresh, old-version cut-off, pre-filter, candidates()
    ├── scoring.py           heuristic 0–100 score with reasons
    ├── dossier.py           issue reference parsing + Markdown dossier builder
    ├── judge.py             Claude API verdicts (optional anthropic SDK)
    ├── web.py               `dh serve`: stdlib HTTP server + JSON API
    └── web/index.html       the single-page UI (vanilla JS, no CDN)
```

## 3. Data flow

```
                 projects.toml
                      │
dh sync ──► pool.refresh(group)
              ├─ drupalorg.latest()   api-d7: per status, newest first, 50/page
              ├─ gitlab.latest()      /projects/:id/issues?state=opened, per project
              ├─ drop is_old_version()
              ├─ sort by changed, keep top `size`
              └─ upsert into issues, delete the rest of the group (unless tracked)

dh list ──► pool.candidates()          shared by dh list, dh hunt and /api/list
              ├─ SELECT pool ⨝ tracking
              ├─ pool.rejection()     metadata pre-filter (counts shown on stderr)
              └─ scoring.score()      sorted list of candidate dicts (same shape as --json)

dh show ──► dossier.resolve(ref)      DB hit, or fetch the single issue
              └─ dossier.build()
                   ├─ comments: drupalorg.comments() | gitlab.notes() (token)
                   ├─ MRs: gitlab.mrs_mentioning() (core) | gitlab.related_mrs() (AI)
                   │        └─ mr_detail() + mr_diffs() for open MRs
                   └─ Markdown → stdout + data/dossiers/<key>.md

/hunt (Claude Code) ──► dh list --json → dh show (top ~5) → dh assess

dh judge / dh hunt ──► pool.candidates() → judge.judge(row)
                         ├─ dossier.build() (brief)
                         ├─ Claude API: system = rubric + profile.toml (cached),
                         │              user = dossier, output = Verdict JSON schema
                         └─ db.update_tracking(effort, fit, decision, summary, verdict)

dh serve ──► web.Handler ──► same functions (candidates, dossier, judge, refresh, tracking)
```

## 4. External APIs

### 4.1 drupal.org api-d7 (`drupalorg.py`)

Base `https://www.drupal.org/api-d7`. Anonymous, slow, **max 50 items per
page**. The client waits 0.5s between requests.

| Need | Endpoint |
|---|---|
| Issues of a project | `/node.json?type=project_issue&field_project=<nid>&field_issue_status=<code>&sort=changed&direction=DESC&limit=50` |
| One issue | `/node/<nid>.json` |
| Comments | `/comment.json?node=<nid>&sort=created&direction=ASC&limit=50` |
| Tag name | `/taxonomy_term/<tid>.json` (cached in the `terms` table) |
| User lookup | `/user.json?name=<username>` |
| User's comments | `/comment.json?author=<uid>&sort=created&direction=DESC` |

Gotchas:

- `field_issue_status` takes **one** value, so `latest()` makes one query per
  status and merges the results.
- The `next` pagination link drops the `.json` suffix; we rewrite
  `/api-d7/node?` → `/api-d7/node.json?` (and the same for comments).
- `body` is `[]` (not `{}`) when empty.
- Tags arrive as term IDs (`taxonomy_vocabulary_9`). Names are resolved one by
  one and cached, which is why the first sync is the slowest. Only issues that
  make it into the pool are normalised, so we never look up tags for issues we
  throw away.
- Status codes: see `STATUS` in `drupalorg.py` (1 active, 8 needs review, 13
  needs work, 14 RTBC, …). Core project nid is `3060`.

### 4.2 GitLab v4 on git.drupalcode.org (`gitlab.py`)

Base `https://git.drupalcode.org/api/v4`. The client waits 0.2s between
requests. Projects are addressed as URL-encoded `project/<machine_name>`.

| Need | Endpoint | Anonymous? |
|---|---|---|
| Open issues | `/projects/:id/issues?state=opened&order_by=updated_at` | ✅ |
| One issue | `/projects/:id/issues/:iid` | ✅ |
| Issue notes (comments) | `/projects/:id/issues/:iid/notes` | ❌ 401: needs `read_api` token |
| Project labels list | `/projects/:id/labels` | ❌ 401 (we read labels off issues instead) |
| MRs linked to an issue | `/projects/:id/issues/:iid/related_merge_requests` | ✅ |
| MR search (core) | `/projects/project%2Fdrupal/merge_requests?search=<nid>&in=title` | ✅ |
| MR detail | `/projects/:id/merge_requests/:iid?include_diverged_commits_count=true` | ✅ |
| MR diffs | `/projects/:id/merge_requests/:iid/diffs` | ✅ |

Gotchas:

- Migrated issues keep their drupal.org number as the GitLab `iid`, so
  `ai:3586943` is the same number on both sites.
- Workflow state is held in scoped labels: `state::needsReview`,
  `category::bug`, `priority::minor`. `gitlab.normalize()` maps them to the
  common model (`STATE_LABELS`). Labels like `v1.x` become `version`; all other
  labels become `tags`.
- `has_conflicts` is sometimes stale; the dossier treats
  `detailed_merge_status == "conflict"` as a conflict too.
- Pagination uses the `x-next-page` response header.
- Core issues are still on drupal.org, but core **MRs** are on GitLab. They are
  linked by searching MR titles for the issue number (branches look like
  `<nid>-description`).

## 5. Normalised issue model

Both adapters return the same dict, stored in the `issues` table:

| Field | Notes |
|---|---|
| `key` | `"<project>:<id>"`, e.g. `drupal:3633776`, `ai_agents:3569280` |
| `source` | `drupalorg` \| `gitlab` |
| `grp` | group from `projects.toml` (`core`, `ai`, or `other` for ad-hoc lookups) |
| `project`, `id` | machine name, issue number |
| `status` | `active`, `needs_work`, `needs_review`, `rtbc`, `in_progress`, `postponed`, `fixed`, `closed`, … |
| `category` | `bug`, `task`, `feature`, `support`, `plan`, `meta` |
| `priority` | `critical`, `major`, `normal`, `minor` |
| `component`, `version` | `component` is empty for GitLab issues |
| `tags`, `assignees` | lists (JSON in the DB). drupal.org assignees are `uid:<n>` |
| `comment_count`, `mr_count` | `mr_count` is GitLab only |
| `created`, `changed` | Unix epoch seconds |
| `url`, `body` | body is plain text (drupal.org HTML converted by `html_to_text`) |

## 6. Database (`data/hunter.db`)

SQLite in WAL mode with a 60s busy timeout, so `dh show` can run while
`dh sync` writes.

| Table | Purpose |
|---|---|
| `issues` | the current pools plus anything tracked or fetched on demand |
| `terms` | drupal.org tag ID → name cache (persists across syncs) |
| `sync_state` | `last_run` per project (shown by `dh status`) |
| `tracking` | Claude's assessment (`effort`, `fit`, `decision`, `summary`), the full API `verdict` JSON, and your `state` |

`tracking` is the only table holding information that can't be fetched again.
`pool.refresh()` never deletes an issue that has a tracking row. To reset
everything else, delete `data/hunter.db`, keeping a copy of `tracking` if you
want it.

The schema is created with `CREATE TABLE IF NOT EXISTS`. New columns are
added with a guarded `ALTER TABLE` in `db.connect()`, as `tracking.verdict`
is. Follow that pattern rather than asking users to recreate the DB.

## 7. Scoring (`scoring.py`)

`score(row, profile, mode) → (0..100, [reasons])`. It starts at **25** and adds
or subtracts points:

- **Easy tags** (`EASY_TAGS`): only the best one counts (+15/+20), so Novice
  plus Quick Win doesn't stack.
- **Other tags** (`TAG_POINTS`): needs tests / reroll / summary update (+);
  blocked on managers, management, on hold (−).
- **Sprint labels** (`2026Sprint23`, `AI Initiative Sprint`): −10, since these
  are probably owned by the sprint team.
- **Status**: needs work +15, needs review +10, active +5, RTBC −15,
  in progress −15.
- **Category, priority, meta/plan title, assignees, thread length, recency.**
- **Profile `[match]`**: +10 for the first `strong` keyword and −10 for the
  first `avoid` keyword, matched at word boundaries against component, title
  and tags.
- **Mode**: `review` and `reroll` add +25 to matching issues and −20/−30 to the
  rest.

When you tune it, look at the spread:

```bash
./dh.sh list -n 200 --json | python3 -c "import json,sys,collections; \
  print(sorted(collections.Counter(i['score']//10*10 for i in json.load(sys.stdin)).items()))"
```

Scores bunching at 100 (or 0) mean a rule is too strong.

**Pre-filter vs. score.** `pool.rejection()` is a hard yes or no, driven by
`[filters]` in `projects.toml`. It's for things that are never worth Claude's
attention. Anything that's a matter of degree belongs in `scoring.py`.

## 8. Dossiers (`dossier.py`)

- `parse_ref()` accepts keys, `core:` aliases, bare numbers, drupal.org URLs
  (`/project/x/issues/n`, `/i/n`, `/node/n`) and GitLab
  `/-/issues/n` or `/-/work_items/n` URLs.
- `resolve()` checks the DB first. For a bare number it then asks drupal.org
  which project the node belongs to. Projects not in `projects.toml` are tried
  on GitLab first, then drupal.org.
- `LIMITS["brief"|"full"]` sets the body length, per-comment length, how many
  first and last comments to keep, and how many MR files to list. Brief is the
  default because it's what Claude reads; keep it small.
- In brief mode, GitLab system notes are dropped except `state::` changes.
- **Signals** are cheap warnings: participant count, last commenter,
  claim phrases in the last 8 comments (`CLAIM_RE`), several open MRs,
  assignees.
- MR diff text is only included with `--diff` and is capped at `DIFF_LIMIT`.

## 9. The `/hunt` skill

`.claude/skills/hunt/SKILL.md` is part of the product. It holds:

- the order of steps (status → sync → list JSON → about 5 dossiers → assess →
  report),
- the assessment rubric (what's left, work type, effort scale, fit, credit
  likelihood, red flags),
- the guardrails from drupal.org's AI contribution policy (never post; drafts
  are for the user to own; disclose AI help; no credit-farming).

If you change CLI flags or output, update the skill in the same change.

## 10. Claude API judging (`judge.py`)

- **SDK:** the official `anthropic` package, imported in a `try`.
  `unavailable()` returns the install hint when it's missing. `cli.py` and
  `web.py` import `judge` lazily.
- **Credentials:** the SDK's default lookup (`ANTHROPIC_API_KEY`, or an
  `ant auth login` profile). dh never stores the key.
- **Request:** `client.beta.messages.create` with
  - `model` and `output_config.effort` from `[ai]` in `projects.toml` (default
    `claude-opus-5-5`, `medium`). On Opus 5.5 thinking is always on, so there's
    no `thinking` parameter, and effort is the only depth control.
  - `output_config.format`: a JSON schema generated from the pydantic `Verdict`
    model (`extra="forbid"` gives `additionalProperties: false`). The reply is
    validated with `Verdict.model_validate_json`.
  - `system` = the rubric + `profile.toml`, with `cache_control`, because it's
    identical for every issue in a `dh hunt` run. The dossier goes in the user
    turn.
  - `fallbacks="default"` + beta `server-side-fallback-2026-07-01`: if the
    model declines, the API retries on Anthropic's recommended fallback model.
- **Errors:** SDK exceptions (auth, rate limit, status, connection) and
  `stop_reason` `refusal` / `max_tokens` become `JudgeError` with a
  readable message. The SDK already retries 429/5xx.
- **Cost:** estimated from `usage` and the `PRICES` table (update it when
  prices or models change). The estimate is shown; the real bill is in the
  Anthropic Console.
- **Saved result:** `effort`, `fit`, `decision` and a `summary` (what's left +
  first step) go into the normal `tracking` columns, so `dh list`, `dh board`
  and `/hunt` see API verdicts too. The full verdict is stored as JSON in
  `tracking.verdict`. `dh hunt` and "Judge top N" skip issues that already
  have a decision, so a verdict is never paid for twice unless asked (`dh judge`
  / Re-judge).

**`Verdict` fields**

| Field | Type |
|---|---|
| `whats_left`, `first_step`, `reasoning` | string |
| `work_type` | `review` · `manual_testing` · `rebase` · `fix_pipeline` · `write_tests` · `implement_fix` · `issue_summary` · `documentation` · `other` |
| `effort` | `XS` · `S` · `M` · `L` · `XL` |
| `fit` | int, clamped to 0–100 after validation (JSON schema can't express ranges) |
| `skill_gaps`, `red_flags` | list of strings |
| `credit_likelihood` | `high` · `medium` · `low` |
| `decision` | `pursue` · `maybe` · `skip` |

Adding a field: add it to `Verdict`, mention it in `SYSTEM`, render it in
`cli._print_verdict` and `verdictHtml()` in `index.html`, and document it in
the user guide (§6).
- **Prompt changes:** the rubric in `SYSTEM` and the `/hunt` skill should
  agree. If you change one, check the other.

## 11. Web UI (`web.py`, `web/index.html`)

- `ThreadingHTTPServer` bound to **127.0.0.1** only. Each request opens its
  own SQLite connection.
- JSON API (errors come back as `{"error": "…"}`, mostly with HTTP 200 for
  expected failures such as a missing SDK):

  | Method & path | Body / query | Returns |
  |---|---|---|
  | `GET /` | | `web/index.html` |
  | `GET /api/status` | | groups, pool counts, `last_sync`, `ai_unavailable` (reason or null), `model`, `hunt_size`, `gitlab_token` |
  | `GET /api/list` | `group`, `mode`, `no_filter=1`, `all=1`, `limit` | `{candidates, rejected, total}` (`pool.candidates()`) |
  | `GET /api/issue` | `ref` | `{key, title, url, dossier, tracking}` (`tracking.verdict` parsed) |
  | `POST /api/judge` | `{ref}` | `judge.judge()` result |
  | `POST /api/sync` | `{group}` (null = all) | `{synced: {group: n}}` |
  | `POST /api/track` | `{ref, state?, decision?}` | `{ok, key, …}` |
- **Guards:** every request must have `Host` set to localhost or 127.0.0.1
  (protects against DNS rebinding). POSTs must carry the header `X-DH: 1`. A
  cross-site page can't send that header without a CORS preflight, which the
  server never answers, so other websites can't start syncs or spend API
  credit.
- Only one sync runs at a time (`_sync_lock`).
- If the port is taken, `serve()` exits with a readable message instead of a
  traceback.
- The page is plain HTML/CSS/JS with no external requests. It has its own
  minimal Markdown renderer for dossiers, escapes everything before
  formatting, and follows the system light/dark theme.

## 12. Extending

**Add a project to a group:** edit `projects.toml` only.

**Add a new group** (e.g. `[groups.canvas]`): add it to `projects.toml`. `-g`
takes any group name.

**Move core to GitLab** once drupal.org migrates it: move `drupal` into a
`gitlab = [...]` list. Then core MRs are found through `related_mrs()`, and
`mrs_mentioning()` is no longer used for core.

**Add a source** (e.g. a GitHub-hosted project): write a module with
`latest(...) -> list[dict]` returning the normalised model (§5),
`fetch_issue()`, and comment/MR functions. Then branch on `spec["source"]` in
`pool.refresh()`, `dossier.resolve()`, `dossier._comments()` and
`dossier._merge_requests()`.

**Add a command:** write `cmd_<name>(args)` in `cli.py` and register a
subparser in `main()` with `set_defaults(fn=...)`. Raise `ValueError` for user
errors; `main()` turns it into a clean exit message. Commands that need the
SDK get it through `_judge_module()`, which exits with the install hint when
the SDK is missing.

**Add a UI feature:** add the endpoint to `Handler` (POSTs automatically get
the `X-DH` + Host guards), reuse an existing module function rather than
duplicating logic, and call it from `index.html` through `api()`, which sends
the header for you.

**Keep the docs in step.** User-visible changes go into `docs/USER_GUIDE.md`
(recipes, cheat sheet, troubleshooting) and the README command table; internal
changes go here. CLI flag changes also go into the `/hunt` skill.

## 13. Testing and checks

There's no test suite yet. Before committing:

```bash
python3 -m py_compile dh/*.py
./dh.sh sync --size 20                 # quick live sync
./dh.sh list -n 5 && ./dh.sh list -g ai -m review -n 5 --json | head
./dh.sh show ai:3586943 | head -40     # GitLab path
./dh.sh show core:3633776 | head -40   # drupal.org path + core MR search
./dh.sh judge ai:3586943               # API path (needs .venv + key; costs a few cents)
./dh.sh serve --no-browser --port 8799 &  # then:
curl -s localhost:8799/api/status
curl -s -o /dev/null -w "%{http_code}\n" -X POST localhost:8799/api/judge -d '{}'     # 403: no X-DH
curl -s -o /dev/null -w "%{http_code}\n" -H "Host: evil.test" localhost:8799/api/status  # 403
```

Without the SDK installed, `dh judge` must exit 1 with the install hint, and
`/api/status` must report `ai_unavailable`. Check this path too.

The best first tests to add (stdlib `unittest`, no network) would cover
`gitlab.normalize`, `drupalorg.normalize`, `pool.rejection`,
`pool.is_old_version`, `pool.candidates`, `scoring.score`,
`dossier.parse_ref`, and the web guards, using captured JSON fixtures.
`judge.judge` can be tested by replacing `judge._client` with a stub.

## 14. Known limitations

- drupal.org assignees are stored as `uid:<n>` and aren't resolved to names.
- Claim detection is a phrase regex; it misses claims made in other words
  and in other languages.
- `scan-user` makes about 2 requests per issue at roughly 1 request/second,
  so 100 comments take a couple of minutes.
- The core MR search matches the issue number in MR titles and branch names;
  MRs named differently are missed.
- The pool is "latest updated", so an old but quiet good issue won't appear
  unless you open it directly with `dh show`.
- The cost shown per verdict is an estimate from a hard-coded price table.
- `dh serve` has no login; it relies on binding to 127.0.0.1. Don't change
  the bind address without adding authentication.
