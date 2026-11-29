"""The candidate pool: the latest N open issues per group, plus a metadata-only pre-filter."""

import json
import re
import time
from collections import Counter
from collections.abc import Callable

from . import db, drupalorg, gitlab, scoring
from .config import load_profile, load_projects


def refresh(conn, group: str, specs: dict, pool: dict,
            progress: Callable[[str], None] = lambda msg: None) -> int:
    """Replace the group's pool with its `size` most recently updated issues."""
    size, statuses = pool["size"], pool["statuses"]
    fresh: list[dict] = []
    for name, spec in specs.items():
        progress(name)
        if spec["source"] == "drupalorg":
            fresh += drupalorg.latest(conn, name, spec["nid"], group, size, statuses)
        else:
            fresh += [i for i in gitlab.latest(name, group, size) if i["status"] in statuses]
    fresh = [i for i in fresh if not is_old_version(i, pool.get("old_versions", []))]
    fresh.sort(key=lambda i: i["changed"], reverse=True)
    fresh = fresh[:size]

    for issue in fresh:
        db.upsert_issue(conn, issue)
    # Drop issues that fell out of the pool, unless you've assessed or tracked them.
    keys = [i["key"] for i in fresh]
    conn.execute(
        f"DELETE FROM issues WHERE grp = ? AND key NOT IN ({','.join('?' * len(keys))}) "
        f"AND key NOT IN (SELECT key FROM tracking)", (group, *keys))
    now = int(time.time())
    conn.executemany("INSERT OR REPLACE INTO sync_state VALUES (?, ?, ?)",
                     [(name, now, now) for name in specs])
    conn.commit()
    return len(fresh)


def is_old_version(issue, prefixes: list[str]) -> bool:
    """Filed against an end-of-life Drupal version (core version field or a "Drupal 7" style tag)."""
    if issue["source"] == "drupalorg" and issue["version"].startswith(tuple(prefixes)):
        return True
    majors = {p.rstrip(".") for p in prefixes}
    tags = issue["tags"] if isinstance(issue["tags"], list) else json.loads(issue["tags"] or "[]")
    return any(re.fullmatch(rf"(drupal |d)({'|'.join(majors)})(\.x)?", t.lower()) for t in tags)


def rejection(row, filters: dict) -> str | None:
    """Why an issue isn't worth opening, judged from metadata alone; None if it passes."""
    if filters.get("exclude_assigned", True) and json.loads(row["assignees"] or "[]"):
        return "assigned"
    if (row["comment_count"] or 0) > filters.get("max_comments", 40):
        return "long thread"
    if row["category"] in filters.get("exclude_categories", []):
        return f"category {row['category']}"
    title = row["title"].lower()
    if any(title.startswith(p) for p in filters.get("exclude_title_prefixes", [])):
        return "meta/plan title"
    blocked = {t.lower() for t in filters.get("exclude_tags", [])}
    if hit := next((t for t in json.loads(row["tags"] or "[]") if t.lower() in blocked), None):
        return f"tag '{hit}'"
    return None


def candidates(conn, projects: list[str], mode: str = "quickwin", include_assessed: bool = False,
               no_filter: bool = False) -> tuple[list[dict], Counter, int]:
    """Pre-filtered, scored pool, best first. Returns (candidates, rejection counts, pool size)."""
    if not projects:
        return [], Counter(), 0
    profile = load_profile()
    filters = load_projects()["filters"]
    rows = conn.execute(
        f"SELECT i.*, t.effort, t.fit, t.decision, t.state FROM issues i "
        f"LEFT JOIN tracking t ON t.key = i.key "
        f"WHERE i.project IN ({','.join('?' * len(projects))}) "
        f"AND i.status IN ({','.join('?' * len(scoring.OPEN_STATUSES))})",
        (*projects, *scoring.OPEN_STATUSES)).fetchall()
    ranked, rejected = [], Counter()
    for r in rows:
        if not include_assessed and (r["decision"] == "skip" or r["state"] in ("credited", "dropped")):
            rejected["already assessed"] += 1
            continue
        if not no_filter and (reason := rejection(r, filters)):
            rejected[reason.split(" '")[0]] += 1
            continue
        score, why = scoring.score(r, profile, mode)
        ranked.append({
            "key": r["key"], "score": score, "title": r["title"], "status": r["status"],
            "category": r["category"], "priority": r["priority"], "component": r["component"],
            "tags": json.loads(r["tags"]), "comments": r["comment_count"],
            "last_change_days": int((time.time() - r["changed"]) / 86400), "url": r["url"],
            "reasons": why, "assessment": {"effort": r["effort"], "fit": r["fit"],
                                           "decision": r["decision"], "state": r["state"]},
            "_changed": r["changed"],
        })
    ranked.sort(key=lambda c: (c["score"], c.pop("_changed")), reverse=True)
    return ranked, rejected, len(rows)
