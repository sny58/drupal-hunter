import argparse
import json
import shutil
import sys
import textwrap
import time

from . import db, dossier, drupalorg, gitlab, pool, scoring
from .config import DB_PATH, DOSSIERS, TOKEN_FILE, load_profile, load_projects

DECISIONS = ("pursue", "maybe", "skip")
STATES = ("working", "submitted", "credited", "dropped")


def _selected(group: str | None, project: str | None) -> dict:
    projects = load_projects()["projects"]
    return {name: spec for name, spec in projects.items()
            if (group is None or spec["group"] == group) and (project is None or name == project)}


def _ago(ts: int) -> str:
    return f"{int((time.time() - ts) / 86400)}d"


def _table(headers: list[str], rows: list[list[str]], wrap_col: int | None = None) -> None:
    """Print a plain aligned table; the wrap_col column takes the leftover width."""
    rows = [[str(c) for c in r] for r in rows]
    widths = [max([len(h)] + [len(r[i]) for r in rows]) for i, h in enumerate(headers)]
    if wrap_col is not None:
        fixed = sum(w + 2 for i, w in enumerate(widths) if i != wrap_col)
        widths[wrap_col] = max(30, shutil.get_terminal_size((140, 20)).columns - fixed)
    print("  ".join(h.ljust(w) for h, w in zip(headers, widths)).rstrip())
    print("  ".join("-" * w for w in widths))
    for r in rows:
        cells = [textwrap.wrap(c, widths[i]) or [""] if i == wrap_col else [c] for i, c in enumerate(r)]
        for line in range(max(len(c) for c in cells)):
            print("  ".join((c[line] if line < len(c) else "").ljust(widths[i])
                            for i, c in enumerate(cells)).rstrip())


def cmd_sync(args):
    cfg = load_projects()
    conn = db.connect()
    groups: dict[str, dict] = {}
    for name, spec in _selected(args.group, None).items():
        groups.setdefault(spec["group"], {})[name] = spec
    pool_cfg = {**cfg["pool"], **({"size": args.size} if args.size else {})}
    for group, specs in groups.items():
        def progress(name, group=group):
            print(f"\r\033[K  {group}: fetching {name}…", end="", file=sys.stderr, flush=True)
        try:
            n = pool.refresh(conn, group, specs, pool_cfg, progress)
        except Exception as e:  # keep going with the other groups
            print(f"\r\033[K{group}: failed: {e}", file=sys.stderr)
            continue
        print(f"\r\033[K{group}: pool of {n} latest {'/'.join(pool_cfg['statuses'])} issues", file=sys.stderr)


def cmd_list(args):
    conn = db.connect()
    projects = list(_selected(args.group, args.project))
    ranked, rejected, total = pool.candidates(conn, projects, args.mode, args.all, args.no_filter)
    if rejected:
        print(f"{total} in pool, {len(ranked)} pass the filter; filtered out: "
              + ", ".join(f"{n} {why}" for why, n in rejected.most_common()), file=sys.stderr)
    ranked = ranked[:args.limit]

    if args.json:
        print(json.dumps(ranked, indent=2))
        return
    if not total:
        print("Nothing cached yet. Run `dh sync` first.")
        return
    _table(["score", "key", "status", "cat", "cmts", "age", "assessed", "title"],
           [[c["score"], c["key"], c["status"], c["category"] or "", c["comments"], f"{c['last_change_days']}d",
             " ".join(str(v) for v in (c["assessment"]["effort"], c["assessment"]["fit"],
                                       c["assessment"]["decision"]) if v) or "-", c["title"]]
            for c in ranked], wrap_col=7)


def cmd_show(args):
    conn = db.connect()
    row = dossier.resolve(conn, args.ref, args.refresh)
    print(dossier.build(conn, row, with_diff=args.diff, full=args.full))
    print(f"(saved to {DOSSIERS / (row['key'].replace(':', '-') + '.md')})", file=sys.stderr)


def cmd_assess(args):
    conn = db.connect()
    row = dossier.resolve(conn, args.ref)
    db.update_tracking(conn, row["key"], effort=args.effort, fit=args.fit,
                       decision=args.decision, summary=args.summary)
    print(f"Recorded assessment for {row['key']}")


def cmd_track(args):
    conn = db.connect()
    row = dossier.resolve(conn, args.ref)
    db.update_tracking(conn, row["key"], state=args.state)
    print(f"{row['key']} → {args.state}")


def cmd_board(args):
    conn = db.connect()
    rows = conn.execute(
        "SELECT t.*, i.title, i.status, i.url FROM tracking t LEFT JOIN issues i ON i.key = t.key "
        "ORDER BY CASE t.state WHEN 'working' THEN 0 WHEN 'submitted' THEN 1 ELSE 2 END, "
        "CASE t.decision WHEN 'pursue' THEN 0 WHEN 'maybe' THEN 1 ELSE 2 END, t.fit DESC").fetchall()
    if not rows:
        print("Nothing tracked yet.")
        return
    _table(["key", "state", "decision", "effort", "fit", "status", "title / summary"],
           [[r["key"], r["state"] or "-", r["decision"] or "-", r["effort"] or "-", r["fit"] or "-",
             r["status"] or "?", f"{r['title']} :: {r['summary'] or ''}"] for r in rows], wrap_col=6)


def cmd_scan_user(args):
    print(f"Reading {args.username}'s recent drupal.org activity (slow, ~1 request/s)…", file=sys.stderr)
    data = drupalorg.user_activity(args.username, args.comments)
    if args.json:
        print(json.dumps(data, indent=2))
        return
    print(f"{args.username} (uid {data['uid']}), last {args.comments} comments\n")
    for title, counts in (("Projects", data["projects"]), ("Components", data["components"])):
        print(title)
        _table(["name", "issues"], sorted(([k, v] for k, v in counts.items()), key=lambda kv: -kv[1])[:20])
        print()


def _print_verdict(result: dict) -> None:
    v = result["verdict"]
    print(f"\n{result['key']}  {result['title']}\n{result['url']}")
    print(f"  {v['decision'].upper()} · effort {v['effort']} · fit {v['fit']} · "
          f"credit {v['credit_likelihood']} · {v['work_type']}")
    for label, text in (("left", v["whats_left"]), ("first step", v["first_step"]), ("why", v["reasoning"])):
        print(textwrap.fill(text, 100, initial_indent=f"  {label}: ", subsequent_indent="    "))
    for label, items in (("gaps", v["skill_gaps"]), ("red flags", v["red_flags"])):
        if items:
            print(textwrap.fill("; ".join(items), 100, initial_indent=f"  {label}: ", subsequent_indent="    "))
    print(f"  [{result['model']} · ${result['cost_usd']:.4f}]")


def _judge_module():
    from . import judge  # imported lazily: the SDK is optional
    if reason := judge.unavailable():
        sys.exit(reason)
    return judge


def cmd_judge(args):
    judge = _judge_module()
    conn = db.connect()
    row = dossier.resolve(conn, args.ref)
    print(f"Judging {row['key']} with the Claude API…", file=sys.stderr)
    try:
        result = judge.judge(conn, row, full=args.full)
    except judge.JudgeError as e:
        sys.exit(str(e))
    print(json.dumps(result, indent=2) if args.json else "", end="")
    if not args.json:
        _print_verdict(result)


def cmd_hunt(args):
    judge = _judge_module()
    conn = db.connect()
    n = args.n or load_projects()["ai"]["hunt_size"]
    ranked, _, total = pool.candidates(conn, list(_selected(args.group, None)), args.mode)
    if not total:
        sys.exit("Nothing cached yet. Run `dh sync` first.")
    # Already-judged issues keep their verdict; spend tokens only on new ones.
    todo = [c for c in ranked if not c["assessment"]["decision"]][:n]
    print(f"Judging {len(todo)} of {len(ranked)} candidates with the Claude API…", file=sys.stderr)
    results, cost = [], 0.0
    for c in todo:
        print(f"  {c['key']}…", file=sys.stderr)
        try:
            results.append(judge.judge(conn, dossier.resolve(conn, c["key"])))
            cost += results[-1]["cost_usd"]
        except judge.JudgeError as e:
            print(f"  {c['key']}: {e}", file=sys.stderr)
    order = {"pursue": 0, "maybe": 1, "skip": 2}
    results.sort(key=lambda r: (order[r["verdict"]["decision"]], -r["verdict"]["fit"]))
    if args.json:
        print(json.dumps(results, indent=2))
    else:
        for r in results:
            _print_verdict(r)
        print(f"\nTotal ≈ ${cost:.3f}. See everything with `dh board`.")


def cmd_serve(args):
    from . import web
    web.serve(args.port, open_browser=not args.no_browser)


def cmd_token(args):
    TOKEN_FILE.parent.mkdir(parents=True, exist_ok=True)
    TOKEN_FILE.write_text(args.value.strip() + "\n")
    TOKEN_FILE.chmod(0o600)
    print(f"Saved to {TOKEN_FILE}")


def cmd_status(args):
    conn = db.connect()
    rows = []
    for name, spec in load_projects()["projects"].items():
        n = conn.execute(f"SELECT COUNT(*) FROM issues WHERE project = ? AND status IN "
                         f"({','.join('?' * len(scoring.OPEN_STATUSES))})",
                         (name, *scoring.OPEN_STATUSES)).fetchone()[0]
        st = conn.execute("SELECT last_run FROM sync_state WHERE project = ?", (name,)).fetchone()
        rows.append([name, spec["group"], spec["source"], n, f"{_ago(st[0])} ago" if st else "never"])
    _table(["project", "group", "source", "in pool", "last sync"], rows)
    print(f"\nDB: {DB_PATH}")
    print("GitLab token: " + ("set" if gitlab.has_token()
                              else "not set (GitLab comments unavailable; run `dh token <value>`)"))


def main(argv: list[str] | None = None) -> None:
    p = argparse.ArgumentParser(prog="dh", description="Hunt drupal.org core and AI-ecosystem issues worth working on.")
    sub = p.add_subparsers(dest="cmd", required=True)

    def scope(sp):
        sp.add_argument("-g", "--group", help="core or ai")
        sp.add_argument("-p", "--project", help="project machine name, e.g. ai_agents")

    sp = sub.add_parser("sync", help="refresh each group's pool of latest open issues")
    sp.add_argument("-g", "--group", help="core or ai")
    sp.add_argument("--size", type=int, help="pool size per group (default from projects.toml)")
    sp.set_defaults(fn=cmd_sync)

    sp = sub.add_parser("list", help="rank open issues by heuristic score")
    scope(sp)
    sp.add_argument("-m", "--mode", default="quickwin", choices=("quickwin", "review", "reroll", "any"))
    sp.add_argument("-n", "--limit", type=int, default=25)
    sp.add_argument("--all", action="store_true", help="include skipped and finished issues")
    sp.add_argument("--no-filter", action="store_true", help="skip the metadata pre-filter")
    sp.add_argument("--json", action="store_true")
    sp.set_defaults(fn=cmd_list)

    sp = sub.add_parser("show", help="full dossier for one issue: summary, MRs, comments, signals")
    sp.add_argument("ref", help="issue URL, key (ai:3586943, core:1792310) or number")
    sp.add_argument("--full", action="store_true", help="all comments and files (default: brief)")
    sp.add_argument("--diff", action="store_true", help="include MR diffs")
    sp.add_argument("--refresh", action="store_true", help="re-fetch the issue itself")
    sp.set_defaults(fn=cmd_show)

    sp = sub.add_parser("assess", help="record an assessment of an issue")
    sp.add_argument("ref")
    sp.add_argument("--effort", choices=("XS", "S", "M", "L", "XL"))
    sp.add_argument("--fit", type=int, help="skill fit 0-100")
    sp.add_argument("--decision", choices=DECISIONS)
    sp.add_argument("--summary", help="one or two lines: what to do and why")
    sp.set_defaults(fn=cmd_assess)

    sp = sub.add_parser("track", help="record your progress on an issue")
    sp.add_argument("ref")
    sp.add_argument("state", choices=STATES)
    sp.set_defaults(fn=cmd_track)

    sub.add_parser("board", help="everything assessed or in progress").set_defaults(fn=cmd_board)

    sp = sub.add_parser("scan-user", help="where a drupal.org user has been active (grounds the skills profile)")
    sp.add_argument("username")
    sp.add_argument("--comments", type=int, default=100)
    sp.add_argument("--json", action="store_true")
    sp.set_defaults(fn=cmd_scan_user)

    sp = sub.add_parser("judge", help="assess one issue with the Claude API (optional SDK)")
    sp.add_argument("ref")
    sp.add_argument("--full", action="store_true", help="send the full dossier instead of the brief one")
    sp.add_argument("--json", action="store_true")
    sp.set_defaults(fn=cmd_judge)

    sp = sub.add_parser("hunt", help="judge the top unjudged candidates with the Claude API and print a shortlist")
    sp.add_argument("-g", "--group", help="core or ai")
    sp.add_argument("-m", "--mode", default="quickwin", choices=("quickwin", "review", "reroll", "any"))
    sp.add_argument("-n", type=int, help="how many to judge (default [ai] hunt_size)")
    sp.add_argument("--json", action="store_true")
    sp.set_defaults(fn=cmd_hunt)

    sp = sub.add_parser("serve", help="browser UI on http://127.0.0.1:8765")
    sp.add_argument("--port", type=int, default=8765)
    sp.add_argument("--no-browser", action="store_true", help="don't open a browser tab")
    sp.set_defaults(fn=cmd_serve)

    sp = sub.add_parser("token", help="store a git.drupalcode.org read_api token")
    sp.add_argument("value")
    sp.set_defaults(fn=cmd_token)

    sub.add_parser("status", help="cache and configuration overview").set_defaults(fn=cmd_status)

    args = p.parse_args(argv)
    try:
        args.fn(args)
    except (ValueError, KeyboardInterrupt) as e:
        sys.exit(str(e) or "interrupted")
