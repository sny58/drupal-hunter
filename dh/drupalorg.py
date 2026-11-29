"""The legacy drupal.org issue queue, read through the api-d7 REST API."""

from . import db
from .net import Client, HttpError, html_to_text

API = "https://www.drupal.org/api-d7"

OPEN_STATUSES = {1: "active", 8: "needs_review", 13: "needs_work", 14: "rtbc"}
STATUS = {**OPEN_STATUSES, 2: "fixed", 3: "closed", 4: "postponed", 5: "closed", 6: "closed",
          7: "closed", 15: "to_be_ported", 16: "postponed", 17: "closed", 18: "closed"}
CATEGORY = {1: "bug", 2: "task", 3: "feature", 4: "support", 5: "plan"}
PRIORITY = {400: "critical", 300: "major", 200: "normal", 100: "minor"}


def client() -> Client:
    return Client(API, min_interval=0.5)


def _term_names(conn, cl: Client, tids: list[int]) -> list[str]:
    names = []
    for tid in tids:
        row = conn.execute("SELECT name FROM terms WHERE tid = ?", (tid,)).fetchone()
        if row:
            names.append(row[0])
            continue
        try:
            name = cl.json(f"/taxonomy_term/{tid}.json")["name"]
        except HttpError:
            name = f"term:{tid}"
        conn.execute("INSERT OR REPLACE INTO terms VALUES (?, ?)", (tid, name))
        names.append(name)
    return names


def normalize(conn, cl: Client, project: str, group: str, n: dict) -> dict:
    tids = [int(t["id"]) for t in n.get("taxonomy_vocabulary_9") or []]
    body = n.get("body")
    assigned = n.get("field_issue_assigned")
    return {
        "key": f"{project}:{n['nid']}",
        "source": "drupalorg",
        "grp": group,
        "project": project,
        "id": int(n["nid"]),
        "title": n["title"],
        "status": STATUS.get(int(n["field_issue_status"]), "other"),
        "category": CATEGORY.get(int(n.get("field_issue_category") or 0), ""),
        "priority": PRIORITY.get(int(n.get("field_issue_priority") or 0), ""),
        "component": n.get("field_issue_component") or "",
        "version": n.get("field_issue_version") or "",
        "tags": _term_names(conn, cl, tids),
        "assignees": [f"uid:{assigned['id']}"] if isinstance(assigned, dict) else [],
        "comment_count": int(n.get("comment_count") or 0),
        "mr_count": None,
        "created": int(n["created"]),
        "changed": int(n["changed"]),
        "url": n["url"],
        "body": html_to_text(body.get("value", "") if isinstance(body, dict) else ""),
    }


def latest(conn, project: str, nid: int, group: str, size: int, statuses: list[str]) -> list[dict]:
    """The `size` most recently changed issues in the given statuses."""
    cl = client()
    codes = [code for code, name in OPEN_STATUSES.items() if name in statuses]
    nodes: list[dict] = []
    for code in codes:
        url: str | None = "/node.json"
        params = {"type": "project_issue", "field_project": nid, "field_issue_status": code,
                  "sort": "changed", "direction": "DESC", "limit": 50}
        got = 0
        while url and got < size:
            data = cl.json(url, params)
            params = None  # the "next" link already carries them
            nodes += data.get("list", [])
            got += len(data.get("list", []))
            nxt = data.get("next")
            url = nxt.replace("/api-d7/node?", "/api-d7/node.json?") if nxt else None
    nodes.sort(key=lambda n: int(n["changed"]), reverse=True)
    # Normalise only the survivors: each unseen tag costs a request.
    return [normalize(conn, cl, project, group, n) for n in nodes[:size]]


def fetch_issue(conn, project: str, group: str, nid: int) -> dict:
    cl = client()
    issue = normalize(conn, cl, project, group, cl.json(f"/node/{nid}.json"))
    db.upsert_issue(conn, issue)
    conn.commit()
    return issue


def project_of(nid: int) -> str | None:
    """Machine name of the project an issue node belongs to."""
    cl = client()
    node = cl.json(f"/node/{nid}.json")
    pid = (node.get("field_project") or {}).get("id")
    if not pid:
        return None
    return cl.json(f"/node/{pid}.json").get("field_project_machine_name")


def comments(nid: int) -> list[dict]:
    cl = client()
    out = []
    url: str | None = "/comment.json"
    params = {"node": nid, "sort": "created", "direction": "ASC", "limit": 50}
    while url:
        data = cl.json(url, params)
        params = None
        for c in data.get("list", []):
            out.append({
                "author": c.get("name") or "?",
                "created": int(c["created"]),
                "body": html_to_text((c.get("comment_body") or {}).get("value", "")),
                "system": False,
            })
        nxt = data.get("next")
        url = nxt.replace("/api-d7/comment?", "/api-d7/comment.json?") if nxt else None
    return out


def user_activity(username: str, max_comments: int = 100) -> dict:
    """Which projects and components a user has commented on recently."""
    cl = client()
    users = cl.json("/user.json", {"name": username}).get("list", [])
    if not users:
        raise ValueError(f"No drupal.org user named {username!r}")
    uid = users[0]["uid"]
    nids: list[int] = []
    url: str | None = "/comment.json"
    params = {"author": uid, "sort": "created", "direction": "DESC", "limit": 50}
    while url and len(nids) < max_comments:
        data = cl.json(url, params)
        params = None
        nids += [int(c["node"]["id"]) for c in data.get("list", [])]
        nxt = data.get("next")
        url = nxt.replace("/api-d7/comment?", "/api-d7/comment.json?") if nxt else None
    projects: dict[str, int] = {}
    components: dict[str, int] = {}
    issues = []
    names: dict[str, str] = {}
    for nid in dict.fromkeys(nids[:max_comments]):
        try:
            node = cl.json(f"/node/{nid}.json")
        except HttpError:
            continue
        if node.get("type") != "project_issue":
            continue
        pid = node["field_project"]["id"]
        if pid not in names:
            names[pid] = cl.json(f"/node/{pid}.json").get("field_project_machine_name") or pid
        project = names[pid]
        projects[project] = projects.get(project, 0) + 1
        comp = f"{project}/{node.get('field_issue_component') or '-'}"
        components[comp] = components.get(comp, 0) + 1
        issues.append({"nid": nid, "project": project, "title": node["title"],
                       "status": STATUS.get(int(node["field_issue_status"]), "other")})
    return {"uid": uid, "projects": projects, "components": components, "issues": issues}
