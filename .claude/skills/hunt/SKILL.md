---
name: hunt
description: Find and assess drupal.org core and AI-ecosystem issues that fit the user's skills, using the `dh` CLI in this repo. Use when the user asks for issues to work on, wants an issue assessed ("is this doable for me?"), or asks about their contribution pipeline.
---

# Hunting Drupal issues

The `dh` CLI (`./dh.sh` in the repo root) caches issues and builds per-issue
dossiers. It only ranks candidates; **you** make the judgement by reading
dossiers against the user's profile.

## Inputs

- `profile.toml`: skill levels (0–5), strong/avoid areas, time budget
  (`max_issue_hours`), free-text notes. Read it first, every time.
- `./dh.sh status`: when each pool was last refreshed. If more than ~12h ago,
  run `./dh.sh sync`. That refreshes each group's pool with its latest 100 open
  issues (~2 min); it never crawls the whole queue. Old Drupal versions (7, 8, 9)
  are dropped at this stage.

## Finding candidates

```
./dh.sh list --json -n 30 [-g core|ai] [-m quickwin|review|reroll|any]
```

The list has already been cut down by the metadata pre-filter in
`projects.toml` (assigned, long threads, blocker tags, meta/plan). Decide as
much as you can from the list JSON alone (title, status, tags, comment
count, age). **Open dossiers only for the ~5 most promising**, since each one
costs real reading. Prefer variety: some code fixes, some reviews. Skip any
the user already assessed unless they ask.

## Assessing one issue

```
./dh.sh show <key|url|nid>          # brief: summary, MRs, last 8 comments
./dh.sh show <key> --full           # only if the brief one leaves the state unclear
./dh.sh show <key> --diff           # only when judging the code change itself
```

Read the whole dossier, then decide:

1. **What's actually left?** Read the last few comments and the open MR. Be
   concrete: "rebase MR !2103 (72 commits behind) and add the unit test the
   reviewer asked for in #5", not "fix the issue".
2. **Work type:** review/manual test · rebase/reroll · fix failing pipeline ·
   write tests · implement fix · issue summary/steps to reproduce · docs.
3. **Effort:** XS (<1h) · S (1–3h) · M (3–8h) · L (multi-day) · XL. Count
   environment setup, reading the code, and back-and-forth with reviewers.
   Above `max_issue_hours` means skip, unless the user asks for bigger work.
4. **Skill fit (0–100):** compare the skills the work needs (PHP, kernel or
   functional tests, JS, Twig, Symfony, LLM/provider APIs…) with
   `profile.toml`. Explain any gap briefly.
5. **Credit likelihood:** is a maintainer active in the thread? Is the ask
   clear? Will this contribution be meaningful? Issues already RTBC or close to
   commit rarely need another contributor.
6. **Red flags:** someone claimed it recently or is assigned; another person's
   MR is actively being worked on (coordinate, don't hijack); contentious
   design debate; blocked on framework or release managers; meta or plan
   issues.

Record it so the next session builds on it:

```
./dh.sh assess <key> --effort S --fit 80 --decision pursue \
  --summary "Rebase !2103, add unit test for OperationType ids"
```

## Reporting to the user

Give a short ranked shortlist: link, effort, fit, the concrete first step, and
one line of why. Mention anything you skipped for a red flag.

## Rules (drupal.org AI contribution policy)

- Never post, comment, or push to drupal.org or GitLab yourself.
- If asked to draft a comment, MR description or patch, write it for the user
  to review, test locally, and own. Remind them that the policy requires
  disclosing significant AI assistance in the comment.
- Don't recommend low-value contributions meant only for credit (trivial
  coding-standard churn, "+1", duplicate MRs on an issue someone else is
  actively working). They break the policy and hurt the user's and their
  organisation's reputation.
- Prefer contributions that help maintainers: reviews with real manual testing,
  missing tests, clear steps to reproduce, rebases of stalled-but-agreed MRs.

## Progress

`./dh.sh track <key> working|submitted|credited|dropped` and `./dh.sh board`.
