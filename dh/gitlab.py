"""Issues and merge requests on git.drupalcode.org (GitLab)."""

import re
from collections.abc import Iterator
from urllib.parse import quote

from . import db
from .config import gitlab_token
from .net import Client, iso_to_epoch

API = "https://git.drupalcode.org/api/v4"

STATE_LABELS = {
    "needsReview": "needs_review", "needsWork": "needs_work", "rtbc": "rtbc",
    "accepted": "active", "readyForWork": "active", "toBeTriaged": "active",
    "inProgress": "in_progress", "postponed": "postponed", "blocked": "postponed",
    "fixed": "fixed",
}


def client() -> Client:
    token = gitlab_token()
    return Client(API, min_interval=0.2, headers={"PRIVATE-TOKEN": token} if token else None)


def has_token() -> bool:
    return gitlab_token() is not None


def _pid(project: str) -> str:
    return quote(f"project/{project}", safe="")


def _pages(cl: Client, path: str, params: dict | None = None) -> Iterator[dict]:
    params = {**(params or {}), "per_page": 100, "page": 1}
    while True:
        r = cl.get(path, params)
        yield from r.json()
        nxt = r.headers.get("x-next-page")
        if not nxt:
            return
        params["page"] = int(nxt)


def normalize(project: str, group: str, i: dict) -> dict:
    status, category, priority, version, tags = "active", "", "", "", []
    for label in i["labels"]:
        prefix, _, value = label.partition("::")
        if value and prefix == "state":
            status = STATE_LABELS.get(value, value)
        elif value and prefix == "category":
            category = value
        elif value and prefix == "priority":
            priority = value
        elif re.fullmatch(r"v\d[\w.\-]*", label):
            version = label
        else:
            tags.append(label)
    if i["state"] == "closed":
        status = "closed"
    return {
        "key": f"{project}:{i['iid']}",
        "source": "gitlab",
        "grp": group,
        "project": project,
        "id": i["iid"],
        "title": i["title"],
        "status": status,
        "category": category,
        "priority": priority,
        "component": "",
        "version": version,
        "tags": tags,
        "assignees": [a["username"] for a in i.get("assignees") or []],
        "comment_count": i.get("user_notes_count") or 0,
        "mr_count": i.get("merge_requests_count"),
        "created": iso_to_epoch(i["created_at"]),
        "changed": iso_to_epoch(i["updated_at"]),
        "url": i["web_url"],
        "body": i.get("description") or "",
    }


def latest(project: str, group: str, size: int) -> list[dict]:
    """The `size` most recently updated open issues (one request when size <= 100)."""
    params = {"state": "opened", "order_by": "updated_at", "sort": "desc",
              "per_page": min(size, 100), "page": 1}
    out: list[dict] = []
    cl = client()
    while len(out) < size:
        r = cl.get(f"/projects/{_pid(project)}/issues", params)
        out += [normalize(project, group, i) for i in r.json()]
        if not r.headers.get("x-next-page"):
            break
        params["page"] += 1
    return out[:size]


def fetch_issue(conn, project: str, group: str, iid: int) -> dict:
    issue = normalize(project, group, client().json(f"/projects/{_pid(project)}/issues/{iid}"))
    db.upsert_issue(conn, issue)
    conn.commit()
    return issue


def notes(project: str, iid: int) -> list[dict]:
    """Issue comments. Requires a token: anonymous reads return 401."""
    path = f"/projects/{_pid(project)}/issues/{iid}/notes"
    return [{
        "author": n["author"]["username"],
        "created": iso_to_epoch(n["created_at"]),
        "body": n["body"],
        "system": n["system"],
    } for n in _pages(client(), path, {"sort": "asc", "order_by": "created_at"})]


def related_mrs(project: str, iid: int) -> list[dict]:
    return list(_pages(client(), f"/projects/{_pid(project)}/issues/{iid}/related_merge_requests"))


def mrs_mentioning(project: str, issue_id: int) -> list[dict]:
    """MRs whose title or branch names the issue: how core links MRs to drupal.org issues."""
    needle = str(issue_id)
    found = _pages(client(), f"/projects/{_pid(project)}/merge_requests",
                   {"search": needle, "in": "title", "state": "all"})
    return [m for m in found if needle in m["title"] or m["source_branch"].startswith(needle)]


def mr_detail(project_id: int, mr_iid: int) -> dict:
    return client().json(f"/projects/{project_id}/merge_requests/{mr_iid}",
                         {"include_diverged_commits_count": "true"})


def mr_diffs(project_id: int, mr_iid: int) -> list[dict]:
    out = []
    for d in _pages(client(), f"/projects/{project_id}/merge_requests/{mr_iid}/diffs"):
        lines = d["diff"].splitlines()
        out.append({
            "path": d["new_path"],
            "added": sum(1 for l in lines if l.startswith("+") and not l.startswith("+++")),
            "removed": sum(1 for l in lines if l.startswith("-") and not l.startswith("---")),
            "new": d["new_file"],
            "deleted": d["deleted_file"],
            "diff": d["diff"],
        })
    return out
