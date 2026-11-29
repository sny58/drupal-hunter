"""Everything about one issue in a single Markdown document, for a human or Claude to judge."""

import json
import re
import sqlite3
import time
from datetime import datetime

from . import drupalorg, gitlab, scoring
from .config import DOSSIERS, load_profile, load_projects
from .net import HttpError

CLAIM_RE = re.compile(
    r"(working on (this|it)\b|i'?ll (work on|take|pick up|look into|fix)|taking (this|it)\b"
    r"|assign(ing|ed)? (this |it )?to (me|myself)|picking (this|it) up)", re.I)

# How much of an issue a dossier carries. Brief is the default, to keep Claude's reading cheap.
LIMITS = {
    "brief": {"body": 3000, "comment": 1200, "first": 1, "last": 8, "files": 15},
    "full": {"body": 8000, "comment": 2500, "first": 3, "last": 30, "files": 40},
}
DIFF_LIMIT = 25000


def _day(ts: int) -> str:
    return datetime.fromtimestamp(ts).strftime("%Y-%m-%d")


def _ago(ts: int) -> str:
    days = int((time.time() - ts) / 86400)
    return "today" if days == 0 else f"{days}d ago"


def _clip(text: str, limit: int) -> str:
    return text if len(text) <= limit else text[:limit] + f"\n…[truncated, {len(text) - limit} more chars]"


def parse_ref(ref: str) -> tuple[str | None, int]:
    """Accept a URL, "project:id", "core:id" or a bare issue number."""
    if m := re.search(r"drupal\.org/project/(\w+)/issues/(\d+)", ref):
        return m[1], int(m[2])
    if m := re.search(r"git\.drupalcode\.org/project/(\w+)/-/(?:issues|work_items)/(\d+)", ref):
        return m[1], int(m[2])
    if m := re.search(r"drupal\.org/(?:i|node)/(\d+)", ref):
        return None, int(m[1])
    if m := re.fullmatch(r"(\w+):(\d+)", ref.strip()):
        return ("drupal" if m[1] == "core" else m[1]), int(m[2])
    if ref.strip().isdigit():
        return None, int(ref)
    raise ValueError(f"Can't understand issue reference {ref!r}")


def resolve(conn: sqlite3.Connection, ref: str, refresh: bool = False) -> sqlite3.Row:
    project, issue_id = parse_ref(ref)
    if project is None:
        row = conn.execute("SELECT project FROM issues WHERE id = ?", (issue_id,)).fetchone()
        project = row[0] if row else drupalorg.project_of(issue_id)
        if project is None:
            raise ValueError(f"Couldn't find a project for issue {issue_id}")
    key = f"{project}:{issue_id}"
    row = conn.execute("SELECT * FROM issues WHERE key = ?", (key,)).fetchone()
    if row is None or refresh:
        spec = load_projects()["projects"].get(project)
        if spec and spec["source"] == "drupalorg":
            drupalorg.fetch_issue(conn, project, spec["group"], issue_id)
        elif spec:
            gitlab.fetch_issue(conn, project, spec["group"], issue_id)
        else:
            # Not a project we hunt in; try GitLab first, then the legacy queue.
            try:
                gitlab.fetch_issue(conn, project, "other", issue_id)
            except HttpError:
                drupalorg.fetch_issue(conn, project, "other", issue_id)
        row = conn.execute("SELECT * FROM issues WHERE key = ?", (key,)).fetchone()
    return row


def _comments(row) -> tuple[list[dict], str | None]:
    if row["source"] == "drupalorg":
        return drupalorg.comments(row["id"]), None
    if not gitlab.has_token():
        return [], ("GitLab comments need a token: create a read_api personal access token on "
                    "git.drupalcode.org and run `dh token`.")
    try:
        return gitlab.notes(row["project"], row["id"]), None
    except HttpError as e:
        return [], f"Couldn't read comments: {e}"


def _merge_requests(row) -> list[dict]:
    if row["source"] == "drupalorg":
        return gitlab.mrs_mentioning(row["project"], row["id"])
    return gitlab.related_mrs(row["project"], row["id"])


def _render_mrs(mrs: list[dict], with_diff: bool, max_files: int) -> list[str]:
    if not mrs:
        return ["No merge requests yet."]
    out: list[str] = []
    order = {"opened": 0, "merged": 1, "closed": 2}
    diff_budget = DIFF_LIMIT
    for mr in sorted(mrs, key=lambda m: (order.get(m["state"], 3), -m["iid"])):
        head = f"### !{mr['iid']} {mr['title']} ({mr['state']}{', draft' if mr.get('draft') else ''})"
        if mr["state"] != "opened":
            out += [head, f"- {mr['web_url']} · by @{mr['author']['username']} · updated {_day(_ts(mr['updated_at']))}", ""]
            continue
        d = gitlab.mr_detail(mr["project_id"], mr["iid"])
        pipeline = (d.get("head_pipeline") or {}).get("status", "none")
        out += [
            head,
            f"- {d['web_url']}",
            f"- by @{d['author']['username']} · branch `{d['source_branch']}` · updated {_ago(_ts(d['updated_at']))}",
            f"- merge status: {d.get('detailed_merge_status')} · conflicts: "
            f"{'yes' if d.get('has_conflicts') or d.get('detailed_merge_status') == 'conflict' else 'no'}"
            f" · behind target: {d.get('diverged_commits_count', '?')} commits · pipeline: {pipeline}",
        ]
        diffs = gitlab.mr_diffs(mr["project_id"], mr["iid"])
        added = sum(f["added"] for f in diffs)
        removed = sum(f["removed"] for f in diffs)
        out.append(f"- diff: {len(diffs)} files, +{added} / -{removed}")
        for f in diffs[:max_files]:
            flag = " (new)" if f["new"] else " (deleted)" if f["deleted"] else ""
            out.append(f"  - `{f['path']}` +{f['added']} -{f['removed']}{flag}")
        if len(diffs) > max_files:
            out.append(f"  - …and {len(diffs) - max_files} more files")
        if with_diff and diff_budget > 0:
            text = "\n".join(f"--- {f['path']}\n{f['diff']}" for f in diffs)
            out += ["", "```diff", _clip(text, diff_budget), "```"]
            diff_budget -= len(text)
        out.append("")
    return out


def _ts(iso: str) -> int:
    return int(datetime.fromisoformat(iso.replace("Z", "+00:00")).timestamp())


def _render_comments(comments: list[dict], lim: dict, full: bool) -> list[str]:
    human = [c for c in comments if not c["system"]]
    out: list[str] = []
    skipped = 0
    if len(human) > lim["first"] + lim["last"]:
        keep = {id(c) for c in human[:lim["first"]] + human[-lim["last"]:]}
    else:
        keep = {id(c) for c in human}
    for c in comments:
        if c["system"]:
            if not full and "state::" not in c["body"]:
                continue
            out.append(f"· {_day(c['created'])} @{c['author']}: {c['body'][:200]}")
            continue
        if id(c) not in keep:
            skipped += 1
            continue
        if skipped:
            out += [f"\n…[{skipped} comments omitted]…\n"]
            skipped = 0
        out += [f"#### @{c['author']} · {_day(c['created'])}", _clip(c["body"], lim["comment"]), ""]
    return out


def _signals(row, comments: list[dict], mrs: list[dict]) -> list[str]:
    human = [c for c in comments if not c["system"]]
    out = [f"- participants: {len({c['author'] for c in human})}"] if comments else []
    if human:
        out.append(f"- last comment: @{human[-1]['author']} {_ago(human[-1]['created'])}")
    for c in human[-8:]:
        if m := CLAIM_RE.search(c["body"]):
            out.append(f"- ⚠ possible claim by @{c['author']} {_ago(c['created'])}: “…{m[0]}…”")
    open_mrs = [m for m in mrs if m["state"] == "opened"]
    if len(open_mrs) > 1:
        out.append(f"- {len(open_mrs)} open MRs: check which one the thread agreed on")
    assignees = json.loads(row["assignees"] or "[]")
    if assignees:
        out.append(f"- ⚠ assigned to {', '.join(assignees)}")
    return out


def build(conn: sqlite3.Connection, row: sqlite3.Row, with_diff: bool = False, full: bool = False) -> str:
    lim = LIMITS["full" if full else "brief"]
    score, why = scoring.score(row, load_profile())
    tags = json.loads(row["tags"] or "[]")
    comments, comment_note = _comments(row)
    mrs = _merge_requests(row)
    tracked = conn.execute("SELECT * FROM tracking WHERE key = ?", (row["key"],)).fetchone()

    lines = [
        f"# {row['title']}",
        f"{row['url']} · key `{row['key']}`",
        "",
        f"- project: {row['project']} · status: **{row['status']}** · category: {row['category'] or '-'}"
        f" · priority: {row['priority'] or '-'}",
        f"- component: {row['component'] or '-'} · version: {row['version'] or '-'}",
        f"- tags: {', '.join(tags) or '-'}",
        f"- created {_day(row['created'])} · last change {_ago(row['changed'])} · {row['comment_count']} comments",
        f"- heuristic score: {score} ({'; '.join(why)})",
    ]
    if tracked:
        lines.append(f"- previous assessment: effort {tracked['effort']}, fit {tracked['fit']}, "
                     f"{tracked['decision']}, state {tracked['state']}: {tracked['summary']}")
    signals = ["- comments not loaded, so claims and activity are unknown"] if comment_note else []
    lines += ["", "## Signals", *signals, *_signals(row, comments, mrs),
              "", "## Issue summary", _clip(row["body"] or "(empty)", lim["body"]),
              "", "## Merge requests", *_render_mrs(mrs, with_diff, lim["files"]),
              "", f"## Comments ({len([c for c in comments if not c['system']])})"]
    lines += [comment_note] if comment_note else _render_comments(comments, lim, full)

    text = "\n".join(lines) + "\n"
    DOSSIERS.mkdir(parents=True, exist_ok=True)
    (DOSSIERS / f"{row['key'].replace(':', '-')}.md").write_text(text)
    return text
