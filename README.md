# drupal-hunter

Finds drupal.org **core** and **AI-ecosystem** issues that are worth working on
and fit your skills. It's a terminal tool, standard-library Python only, with
nothing to install.

- `dh` caches issues (SQLite), ranks them with a cheap heuristic, and builds a
  full **dossier** per issue: summary, comments, open MRs with
  conflict/pipeline/diff size, and warning signals such as someone claiming it.
- Claude judges effort and skill fit against `profile.toml` in one of two ways:
  - the `/hunt` skill inside **Claude Code** (no extra setup), or
  - the **Claude API**, via `dh judge`, `dh hunt` and the browser UI
    `dh serve`. This is optional: it needs the `anthropic` SDK in `.venv` and an
    API key.

**Docs:** [User guide](docs/USER_GUIDE.md) · [Developer guide](docs/DEVELOPER.md)

## Setup

```bash
ln -s "$PWD/dh.sh" ~/.local/bin/dh       # optional: run `dh` from anywhere
dh sync                                   # latest 100 open issues per group, ~2 min
dh token <glpat-…>                        # optional, see below
```

**GitLab token.** The AI projects' issues live on git.drupalcode.org, which
only shows comments to logged-in users. Log in with your drupal.org account,
go to *Preferences → Access tokens*, and create a token with only the
`read_api` scope. It is stored at `~/.config/drupal-hunter/gitlab_token`
(mode 600). Core comments come from drupal.org and need no token.

Edit `profile.toml` with your real skills, or run `dh scan-user <your d.o
username>` and let Claude fill it in from your history.

## Commands

| | |
|---|---|
| `dh sync [-g core\|ai] [--size 100]` | refresh each group's pool of latest open issues |
| `dh list [-g ai] [-m quickwin\|review\|reroll\|any] [-n 25] [--json] [--no-filter]` | pre-filtered, ranked pool |
| `dh show <url\|key\|nid> [--full] [--diff]` | dossier, brief by default (saved under `data/dossiers/`) |
| `dh assess <key> --effort S --fit 80 --decision pursue --summary …` | record a verdict |
| `dh track <key> working\|submitted\|credited\|dropped` | your progress |
| `dh board` | everything assessed or in flight |
| `dh scan-user <username>` | where you've been active, to ground your profile |
| `dh status` | sync state and token check |
| `dh judge <issue>` | Claude API verdict for one issue *(optional SDK)* |
| `dh hunt [-g ai] [-n 5]` | judge the top unjudged candidates, print a shortlist *(optional SDK)* |
| `dh serve [--port 8765]` | browser UI at http://127.0.0.1:8765 (browsing works without the SDK) |

Keys look like `drupal:1792310` (`core:` works too) or `ai_agents:3569280`.

## How it narrows things down

1. **Pool** (`[pool]` in `projects.toml`): each sync keeps only the latest 100
   open issues per group (active / needs work / needs review). Issues filed
   against Drupal 7/8/9 never enter the pool. Issues you've assessed are kept.
2. **Pre-filter** (`[filters]`): metadata-only rules drop assigned issues, long
   threads, meta/plan issues and ones blocked on core managers. No comments
   are fetched for this.
3. **Score**: a heuristic ranks the survivors.
4. **Dossier**: only the few top candidates get their comments and MRs read,
   in brief form unless `--full` is asked for.

## Data sources

| Group | Where issues live | API |
|---|---|---|
| core | drupal.org legacy queue | `www.drupal.org/api-d7` (comments are public) |
| ai | GitLab issues on git.drupalcode.org | GitLab v4 (comments need a token) |

Core MRs are found by searching `project/drupal` MR titles for the issue
number. When core moves to GitLab issues, move it to the `gitlab` list in
`projects.toml`.

## Ground rules

The tool reads only; it never posts. Follow drupal.org's
[AI contribution policy](https://www.drupal.org/docs/develop/issues/issue-procedures-and-etiquette/policy-on-the-use-of-ai-when-contributing-to-drupal):
own and test everything you submit, and disclose significant AI help.
