"""Cheap heuristic pre-filter. It ranks candidates; Claude makes the real call from the dossier."""

import json
import re
import time

OPEN_STATUSES = ("active", "needs_work", "needs_review", "rtbc", "in_progress")

# Lower-cased tag/label -> (points, why). Matched against drupal.org tags and GitLab labels.
# Tags that all say "this is easy": only the best one counts.
EASY_TAGS = {"novice": 20, "quick win": 20, "quickfix": 20, "good first issue": 15}

TAG_POINTS = {
    "needs reroll": (15, "needs a reroll"),
    "needs rebase": (15, "needs a rebase"),
    "needs tests": (8, "needs tests"),
    "needs issue summary update": (8, "needs summary update"),
    "needs steps to reproduce": (6, "needs steps to reproduce"),
    "needs manual testing": (8, "needs manual testing"),
    "needs documentation": (6, "needs docs"),
    "what::documentation": (6, "documentation work"),
    "what::testing": (6, "testing work"),
    "owner wanted": (5, "owner wanted"),
    "help wanted": (5, "help wanted"),
    "needs framework manager review": (-20, "blocked on framework manager"),
    "needs release manager review": (-20, "blocked on release manager"),
    "needs product manager review": (-15, "blocked on product manager"),
    "needs security review": (-15, "needs security review"),
    "needs architectural review": (-15, "needs architectural review"),
    "needs subsystem maintainer review": (-8, "needs subsystem maintainer"),
    "needs usability review": (-5, "needs usability review"),
    "needs ux review": (-5, "needs UX review"),
    "major version only": (-10, "major version only"),
    "management": (-30, "management item"),
    "meetings": (-30, "meeting item"),
    "what::planning": (-25, "planning item"),
    "what::management": (-25, "management item"),
    "on hold": (-30, "on hold"),
    "discussion": (-10, "discussion"),
    "what::discussion": (-10, "discussion"),
    "why::needsinfo": (-10, "needs info from reporter"),
}

STATUS_POINTS = {
    "needs_work": (15, "needs work: a reviewer said what to fix"),
    "needs_review": (10, "needs review"),
    "active": (5, "active"),
    "rtbc": (-15, "already RTBC: little left to do"),
    "in_progress": (-15, "someone is in progress"),
}

CATEGORY_POINTS = {
    "bug": (5, "bug"), "task": (3, "task"), "feature": (-5, "feature"),
    "support": (-15, "support request"), "plan": (-30, "plan"), "meta": (-30, "meta"),
}

SPRINT_RE = re.compile(r"^(\d{4}sprint\d+|ai initiative sprint)$")


def score(row, profile: dict, mode: str = "quickwin") -> tuple[int, list[str]]:
    points = 25
    why: list[str] = []

    def add(n: int, reason: str) -> None:
        nonlocal points
        points += n
        why.append(f"{n:+d} {reason}")

    tags = [t.lower() for t in json.loads(row["tags"] or "[]")]
    if easy := max((t for t in tags if t in EASY_TAGS), key=EASY_TAGS.get, default=None):
        add(EASY_TAGS[easy], f"tagged {easy}")
    for tag in tags:
        if tag in TAG_POINTS:
            add(*TAG_POINTS[tag])
    if any(SPRINT_RE.match(t) for t in tags):
        add(-10, "in an AI Initiative sprint (likely owned)")

    if row["status"] in STATUS_POINTS:
        add(*STATUS_POINTS[row["status"]])
    if row["category"] in CATEGORY_POINTS:
        add(*CATEGORY_POINTS[row["category"]])
    if re.match(r"\s*\[(meta|plan|policy)", row["title"], re.I):
        add(-30, "meta/plan issue")
    if row["priority"] == "critical":
        add(-5, "critical: high attention, high stakes")
    elif row["priority"] == "minor":
        add(3, "minor priority")

    assignees = json.loads(row["assignees"] or "[]")
    if assignees:
        add(-35, f"assigned to {', '.join(assignees)}")

    comments = row["comment_count"] or 0
    if comments <= 5:
        add(8, f"short thread ({comments} comments)")
    elif comments <= 20:
        add(4, f"{comments} comments")
    elif comments > 120:
        add(-30, f"very long thread ({comments} comments)")
    elif comments > 60:
        add(-15, f"long thread ({comments} comments)")

    age = (time.time() - (row["changed"] or 0)) / 86400
    if age <= 30:
        add(10, "active in the last 30 days")
    elif age <= 90:
        add(5, "active in the last 90 days")
    elif age > 730:
        add(-20, "untouched for 2+ years")
    elif age > 365:
        add(-10, "untouched for 1+ year")

    haystack = " ".join([row["component"] or "", row["title"], *tags]).lower()
    match = profile.get("match", {})
    if hit := next((k for k in match.get("strong", []) if re.search(rf"\b{re.escape(k)}", haystack)), None):
        add(10, f"matches your strength '{hit}'")
    if hit := next((k for k in match.get("avoid", []) if re.search(rf"\b{re.escape(k)}", haystack)), None):
        add(-10, f"in an area you avoid '{hit}'")

    if mode == "review":
        if row["status"] == "needs_review":
            add(25, "review mode: wants a review")
        else:
            add(-30, "review mode: not awaiting review")
    elif mode == "reroll":
        if {"needs reroll", "needs rebase"} & set(tags):
            add(25, "reroll mode: tagged for reroll")
        else:
            add(-20, "reroll mode: not tagged for reroll")

    return max(0, min(100, points)), why
