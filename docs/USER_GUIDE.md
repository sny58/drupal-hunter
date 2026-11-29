# drupal-hunter User Guide

**Find Drupal issues you can actually finish, and get credit for them.**

drupal-hunter looks at recent issues in **Drupal core** and the **AI module
ecosystem**, throws away the ones that aren't worth your time, and shows you
the best candidates. Claude can then read each one and tell you:

> ✅ **Pursue** · about 2 hours · good fit for your skills
> **What's left:** the fix is done, but a reviewer asked for a test.
> **First step:** add a kernel test in `ConfigImporterTest` for repeated batch calls.

It never posts anything on drupal.org. It finds and explains; you contribute.

---

## Contents

1. [Pick how you want to use it](#1-pick-how-you-want-to-use-it)
2. [Quick start (5 minutes)](#2-quick-start-5-minutes)
3. [Everyday recipes](#3-everyday-recipes)
4. [The browser app](#4-the-browser-app)
5. [Asking Claude in Claude Code](#5-asking-claude-in-claude-code)
6. [Reading the results](#6-reading-the-results)
7. [Optional extras](#7-optional-extras)
8. [Changing what it looks for](#8-changing-what-it-looks-for)
9. [Contributing the right way](#9-contributing-the-right-way)
10. [Problems and fixes](#10-problems-and-fixes)
11. [Command cheat sheet](#11-command-cheat-sheet)

---

## 1. Pick how you want to use it

There are four ways to use it. You can mix them, because they all share the
same saved data.

| Way | Good for | What you need |
|---|---|---|
| **Terminal, no AI**: `dh list`, `dh show` | A quick look at what's out there | Nothing extra |
| **Browser app**: `dh serve` | Clicking through issues comfortably | Nothing extra; Claude buttons need the [Claude API](#72-claude-api-key) |
| **Terminal + Claude API**: `dh hunt` | A judged shortlist in one command | A [Claude API key](#72-claude-api-key) (pay per use) |
| **Claude Code**: `/hunt` | Talking it through and asking follow-ups | Claude Code (uses your existing plan) |

**Not sure?** Start with the browser app.

---

## 2. Quick start (5 minutes)

**Step 1: Open the project folder**

```bash
cd ~/Personal-Projects-2026/drupal-hunter
```

**Step 2 (optional): Make `dh` work from anywhere**

```bash
ln -s "$PWD/dh.sh" ~/.local/bin/dh
```

If you skip this, type `./dh.sh` instead of `dh` everywhere in this guide.

**Step 3: Download recent issues**

```bash
dh sync
```

This takes about 2–3 minutes and gets the latest 100 open issues for core and
100 for the AI projects.

**Step 4: See the best candidates**

```bash
dh list
```

**Step 5: Look at one closely**

```bash
dh show drupal:3639353
```

That's it. Next, tell it about your skills (§7.1) so the suggestions fit you.

---

## 3. Everyday recipes

### "I have an hour. What can I do?"

```bash
dh sync              # if you haven't today
dh hunt -n 3         # Claude judges the top 3 (needs the API key)
```

No API key? Use `dh list`, then `dh show <key>` on the top two or three.

### "I'd rather review than write code"

Reviewing and manually testing other people's work earns credit too, and
maintainers really appreciate it.

```bash
dh list -m review
```

### "Only AI issues" / "Only core issues"

```bash
dh list -g ai
dh list -g core
```

### "Is this specific issue right for me?"

Paste the link:

```bash
dh show https://www.drupal.org/project/drupal/issues/3633776    # read it yourself
dh judge https://www.drupal.org/project/drupal/issues/3633776   # ask Claude
```

### "I'm starting on an issue"

```bash
dh track drupal:3633776 working
```

Later, move it along with `submitted`, then `credited` (or `dropped`).

### "What am I working on?"

```bash
dh board
```

### "Hide this one, it's not for me"

```bash
dh assess drupal:3633776 --decision skip
```

---

## 4. The browser app

```bash
dh serve
```

Your browser opens at **http://127.0.0.1:8765**.

```
┌──────────────────────────────────────────────────────────────────────┐
│ drupal-hunter  [All groups ▾] [Quick wins ▾]  [Sync] [Judge top 5]   │
├──────────────────────────────┬───────────────────────────────────────┤
│ 79  Typo in admin-toolbar…   │  [Open on drupal.org ↗]               │
│     drupal:3639353 · bug     │  [Judge with Claude] working submitted │
│ 77  Do not install language… │                                       │
│ 72  ConfigImporterBatch…     │  ✅ PURSUE · effort S · fit 80         │
│ …                            │  What's left: …   First step: …       │
│                              │  ── issue report ──                   │
└──────────────────────────────┴───────────────────────────────────────┘
```

- **Left:** the best candidates, highest score first. Use the drop-downs to
  switch between core and AI, or to find review work.
- **Click an issue** to read its report on the right: summary, merge requests
  and recent comments.
- **Judge with Claude** adds Claude's verdict at the top, and shows what it
  cost.
- **Judge top 5** judges the five best issues that haven't been judged yet.
- **working / submitted / credited / dropped / skip** record your progress.
- **Sync** downloads fresh issues (about 2 minutes).

Stop the app with **Ctrl+C** in the terminal.

> The app only runs on your own computer. Nobody else can open it.
> Without the [Claude API](#72-claude-api-key) set up, everything works
> except the Judge buttons, which are greyed out.

---

## 5. Asking Claude in Claude Code

If you use Claude Code, start it **inside the project folder**:

```bash
cd ~/Personal-Projects-2026/drupal-hunter
claude
```

Then just ask:

```
/hunt
/hunt find me 3 core issues I could finish this weekend
/hunt only AI issues that need a review
/hunt is https://www.drupal.org/project/drupal/issues/3633776 doable for me?
```

Claude downloads fresh issues if needed, checks the best few, and gives you a
shortlist with a first step for each. You can keep the conversation going:
"why not the second one?", "help me set this up locally", "explain this MR".

This uses your Claude Code plan, so you don't need an API key.

---

## 6. Reading the results

### The list

```
score  key             status       cat  cmts  age  assessed  title
79     drupal:3639353  needs_work   bug  10    0d   -         Typo in admin-toolbar-control-bar.css …
```

| Column | Meaning |
|---|---|
| **score** | 0–100, a quick estimate of how good a pick this is. Higher is better. |
| **key** | The issue's short name. Use it in other commands. |
| **status** | Where the issue is: `active`, `needs_work` (a reviewer said what to fix), `needs_review` |
| **cmts** | Number of comments. Long threads are usually harder. |
| **age** | Days since anything happened on the issue. |
| **assessed** | Claude's verdict, if there is one, e.g. `S 80 pursue` |

Above the table, a line like *"100 in pool, 72 pass the filter; filtered
out: 18 long thread, 4 assigned…"* tells you what was hidden and why.

### Where the score comes from

These raise the score:

- tags like **Novice** or **Quick Win**;
- a clear next step (*Needs work*, *Needs tests*, *Needs reroll*);
- recent activity and short threads;
- matches with your strengths in `profile.toml`.

These lower it:

- someone is assigned;
- the issue is waiting on core managers;
- very long discussions;
- the issue is a plan or a meta issue.

The score is only a first sort. Claude's verdict is the real judgement.

### Claude's verdict

| Field | Meaning |
|---|---|
| **Decision** | ✅ `pursue` · 🤔 `maybe` · ⛔ `skip` |
| **Effort** | `XS` under 1 hour · `S` 1–3 hours · `M` half a day to a day · `L` several days · `XL` bigger |
| **Fit** | 0–100: how well the work matches your skills |
| **Credit** | How likely the work is to earn credit (`high` / `medium` / `low`) |
| **What's left** | What actually still needs doing |
| **First step** | The one thing to do next |
| **Skill gaps** | Things you might need to learn |
| **Red flags** | Watch out: someone else is on it, there's a design argument, it's blocked… |

### Words you'll see

- **Pool**: the latest 100 open issues per group that `dh sync` keeps.
  Older ones are dropped, so things stay fast and focused.
- **Issue report** (also called a *dossier*): everything about one issue on
  one page: summary, merge requests (MRs), and recent comments.
- **MR**: merge request, the proposed code change. The report shows whether
  it has conflicts, whether its tests pass, and how big it is.
- **Reroll / rebase**: updating an old MR so it applies to the latest code
  again.
- **RTBC**: "reviewed and tested by the community", i.e. nearly done.

---

## 7. Optional extras

### 7.1 Tell it about your skills (recommended)

Open `profile.toml` and adjust the numbers (0 = none, 5 = expert):

```toml
[skills]
php = 4
drupal_backend = 4
javascript = 2
ai_llm_integration = 3

[match]
strong = ["views", "field", "form"]      # areas you like: ranked higher
avoid  = ["olivero", "claro"]             # areas you don't: ranked lower

[time]
max_issue_hours = 6                       # Claude won't suggest bigger issues
```

Not sure what to put? This shows where you've been active on drupal.org
recently:

```bash
dh scan-user your-drupal-username
```

### 7.2 Claude API key

You need this for `dh hunt`, `dh judge` and the Judge buttons in the browser
app. You set it up once.

1. **Install the Anthropic library** into the project:

   ```bash
   sudo apt install python3.12-venv       # once per computer, only if the next line fails
   python3 -m venv .venv && .venv/bin/pip install anthropic
   ```

2. **Get an API key** at <https://console.anthropic.com> → Settings → API
   keys, and add it to your shell (e.g. at the end of `~/.bashrc`):

   ```bash
   export ANTHROPIC_API_KEY=sk-ant-...
   ```

   Open a new terminal afterwards.

3. **Check it:** `dh judge drupal:3639353` should print a verdict.

**What does it cost?** Usually a few US cents per issue. Every verdict shows
its estimated cost, and issues already judged are never paid for again. This
is billed to your Anthropic API account, separately from any Claude.ai or
Claude Code subscription.

**Want it cheaper?** In `projects.toml`, under `[ai]`, set
`model = "claude-sonnet-5-5"` or `"claude-haiku-5-5"`.

### 7.3 GitLab token (for AI issues)

AI-project issues live on **git.drupalcode.org**, which only shows comments
to people who are logged in. Without a token, Claude can't read those
comments, and comments are often where "what's left" is written.

1. Go to <https://git.drupalcode.org> and sign in with your drupal.org
   account.
2. Click your avatar → **Preferences** → **Access tokens** → **Add new
   token**.
3. Name it `drupal-hunter`, choose an expiry date, and tick **only
   `read_api`**.
4. Copy the token and save it:

   ```bash
   dh token glpat-xxxxxxxxxxxxxxxxxxxx
   ```

Core issues don't need this; their comments are public.

---

## 8. Changing what it looks for

All of these are in `projects.toml`.

| I want to… | Change |
|---|---|
| look at more or fewer issues | `[pool] size = 100` (or `dh sync --size 50` once) |
| include Drupal 9 issues | remove `"9."` from `old_versions` |
| include nearly-finished (RTBC) issues | add `"rtbc"` to `statuses` |
| allow longer discussions | raise `[filters] max_comments = 40` |
| see everything, unfiltered | `dh list --no-filter` (one-off) |
| add another AI project | add its machine name to the `[groups.ai]` list |
| make Claude think harder | `[ai] effort = "high"` (slower and costs more) |
| judge more issues per hunt | `[ai] hunt_size = 5` |

Drupal 7, 8 and 9 issues are left out by default because those versions are
no longer supported.

---

## 9. Contributing the right way

Credits are for real help, and drupal.org checks. Its
[AI contribution policy](https://www.drupal.org/docs/develop/issues/issue-procedures-and-etiquette/policy-on-the-use-of-ai-when-contributing-to-drupal)
says:

- ✅ **You** must understand, test, and be able to explain everything you
  submit.
- ✅ **Say so** in your comment when AI helped significantly.
- ⛔ No low-value posts just for credit: tiny style fixes, "+1" comments,
  duplicate MRs.
- ⛔ Don't take over someone else's active work. Offer to help in the thread
  instead.

Breaking these counts as
[credit abuse](https://www.drupal.org/drupalorg/docs/marketplace/abuse-of-the-contribution-credit-system),
which can affect you and your organisation.

**A good routine:**

1. Pick an issue Claude marked **pursue**, and read it yourself on drupal.org.
2. If someone was active recently, comment first and coordinate.
3. `dh track <key> working`
4. Do the work locally and test it properly.
5. Push your change and comment on the issue. Set **"attribute this
   contribution"** to your organisation, so it gets credit too.
6. `dh track <key> submitted`, and later `credited`.

---

## 10. Problems and fixes

| What you see | What to do |
|---|---|
| `Nothing cached yet` | Run `dh sync`. |
| Sync seems slow | That's normal: drupal.org's API is slow and the tool waits politely between requests. It takes about 2–3 minutes. |
| `The Claude API commands need the anthropic SDK` | Do §7.2, step 1. |
| `Anthropic API key missing or invalid` | Do §7.2, step 2, then open a new terminal. |
| The Judge button is greyed out | Hover over it to see why; usually §7.2 isn't done. |
| An AI issue report says *GitLab comments need a token* | Do §7.3. |
| `HTTP 401` from GitLab | Your token expired. Make a new one (§7.3). |
| An issue I expected isn't in the list | Try `dh list --no-filter --all`, or open it directly with `dh show <link>`. |
| `database is locked` | Two `dh` commands ran at once. Just try again. |
| The browser app won't start: *address already in use* | It's already running, or use `dh serve --port 8766`. |

---

## 11. Command cheat sheet

| Command | What it does |
|---|---|
| `dh sync` | Download fresh issues (`-g core` or `-g ai` for one group) |
| `dh list` | Show the best candidates |
| `dh list -g ai -m review -n 10` | 10 AI issues that need a review |
| `dh show <issue>` | Read the issue report (`--full` for every comment, `--diff` for the code change) |
| `dh judge <issue>` | Ask Claude for a verdict *(API key)* |
| `dh hunt` | Claude judges the top 5 and gives a shortlist *(API key)* |
| `dh serve` | Open the browser app |
| `dh track <issue> working` | Record progress: `working`, `submitted`, `credited`, `dropped` |
| `dh assess <issue> --decision skip` | Hide an issue |
| `dh board` | Everything you've judged or are working on |
| `dh scan-user <name>` | Your recent drupal.org activity |
| `dh token <token>` | Save your GitLab token |
| `dh status` | When you last synced, and whether the tokens are set |
| `dh <command> --help` | All the options for a command |

**`dh list` modes (`-m`):** `quickwin` (default, small and clear tasks) ·
`review` (needs a reviewer) · `reroll` (an MR needs updating) · `any`.

**Ways to name an issue:** `drupal:3633776` · `core:3633776` · `ai:3586943`
· just `3633776` · or the full drupal.org / git.drupalcode.org link.
