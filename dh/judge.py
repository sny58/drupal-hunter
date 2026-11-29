"""Judge an issue with the Claude API: what's left, effort, skill fit, and a decision.

Optional: needs the `anthropic` package (in .venv) and credentials
(ANTHROPIC_API_KEY or an `ant auth login` profile). Nothing else in dh imports this
module, so the rest of the tool keeps working without it.
"""

import json
from typing import Literal

from . import db, dossier
from .config import ROOT, load_projects

try:
    import anthropic
    from pydantic import BaseModel, ConfigDict
except ImportError:  # the SDK is optional
    anthropic = None
    BaseModel, ConfigDict = object, dict

INSTALL_HINT = ("The Claude API commands need the anthropic SDK:\n"
                "  sudo apt install python3.12-venv   # once, if `python3 -m venv` fails\n"
                f"  python3 -m venv {ROOT}/.venv && {ROOT}/.venv/bin/pip install anthropic\n"
                "and an API key: export ANTHROPIC_API_KEY=sk-ant-…")

# USD per million tokens (input, output), for the cost estimate only.
PRICES = {
    "claude-opus-5-5": (4.00, 20.00),
    "claude-sonnet-5-5": (2.00, 10.00),
    "claude-haiku-5-5": (0.10, 0.50),
    "claude-fable-5-1": (10.00, 50.00),
}

SYSTEM = """You assess drupal.org issues for one contributor, deciding whether they \
should work on an issue and what exactly they would do. You are given the contributor's \
profile and an issue dossier: metadata, summary, merge requests (state, conflicts, \
pipeline, changed files) and recent comments.

Judge:
- whats_left: concretely what remains, citing the thread or MR. "Rebase MR !2103 \
(72 commits behind) and add the unit test asked for in the last review", not "fix the issue".
- work_type: the main kind of work left.
- effort, counting environment setup, reading code and reviewer back-and-forth: \
XS <1h, S 1-3h, M 3-8h, L multi-day, XL bigger. Anything above the profile's \
max_issue_hours should be "skip" unless it is exceptional.
- fit (0-100): the skills the work needs against the profile's skill levels; list real gaps.
- credit_likelihood: is a maintainer active, is the ask clear, would this contribution \
be meaningful? Issues already RTBC or nearly done rarely need another contributor.
- red_flags: recent claims ("working on this"), an assignee, someone else's MR under \
active development (coordinate, don't take over), design disputes, blockers on core \
managers, meta/plan scope, comments missing from the dossier.
- decision: pursue / maybe / skip.
- first_step: the single next action, specific enough to start now.

Rules from drupal.org's AI contribution policy: the contributor must understand, test \
and own anything they submit, and disclose significant AI help. Never recommend \
low-value work done only for credit (trivial coding-standard churn, "+1" comments, \
duplicate MRs). Prefer work that helps maintainers: reviews with real manual testing, \
missing tests, clear steps to reproduce, rebasing stalled MRs that reviewers already agreed on.

Be concise. Base every claim on the dossier; say when something is unknown."""


class JudgeError(Exception):
    pass


if anthropic is not None:
    class Verdict(BaseModel):
        model_config = ConfigDict(extra="forbid")

        whats_left: str
        work_type: Literal["review", "manual_testing", "rebase", "fix_pipeline", "write_tests",
                           "implement_fix", "issue_summary", "documentation", "other"]
        effort: Literal["XS", "S", "M", "L", "XL"]
        fit: int
        skill_gaps: list[str]
        credit_likelihood: Literal["high", "medium", "low"]
        red_flags: list[str]
        decision: Literal["pursue", "maybe", "skip"]
        first_step: str
        reasoning: str


def unavailable() -> str | None:
    """Why the Claude API can't be used right now, or None."""
    if anthropic is None:
        return INSTALL_HINT
    return None


def _client():
    return anthropic.Anthropic()


def judge(conn, row, full: bool = False) -> dict:
    """Judge one issue, save the verdict to tracking, return verdict + usage."""
    if reason := unavailable():
        raise JudgeError(reason)
    cfg = load_projects()["ai"]
    profile_text = (ROOT / "profile.toml").read_text()
    text = dossier.build(conn, row, full=full)
    try:
        response = _client().beta.messages.create(
            model=cfg["model"],
            max_tokens=16000,
            # Stable across a hunt run, so it's cached between issues.
            system=[{"type": "text", "cache_control": {"type": "ephemeral"},
                     "text": f"{SYSTEM}\n\n<profile>\n{profile_text}\n</profile>"}],
            messages=[{"role": "user", "content": f"<dossier>\n{text}\n</dossier>"}],
            output_config={"effort": cfg["effort"],
                           "format": {"type": "json_schema", "schema": Verdict.model_json_schema()}},
            betas=["server-side-fallback-2026-07-01"],
            fallbacks="default",  # a declined request is retried on Anthropic's recommended model
        )
    except anthropic.AuthenticationError:
        raise JudgeError("Anthropic API key missing or invalid: export ANTHROPIC_API_KEY=sk-ant-…") from None
    except anthropic.RateLimitError:
        raise JudgeError("Rate limited by the Anthropic API; wait a minute and retry.") from None
    except anthropic.APIStatusError as e:
        raise JudgeError(f"Anthropic API error {e.status_code}: {e.message}") from None
    except anthropic.APIConnectionError:
        raise JudgeError("Couldn't reach the Anthropic API (network).") from None

    if response.stop_reason == "refusal":
        raise JudgeError("The model declined to assess this issue.")
    if response.stop_reason == "max_tokens":
        raise JudgeError("The verdict was cut off (max_tokens).")
    body = next(b.text for b in response.content if b.type == "text")
    verdict = Verdict.model_validate_json(body).model_dump()
    verdict["fit"] = max(0, min(100, verdict["fit"]))

    db.update_tracking(conn, row["key"], effort=verdict["effort"], fit=verdict["fit"],
                       decision=verdict["decision"],
                       summary=f"{verdict['whats_left']} First step: {verdict['first_step']}",
                       verdict=json.dumps(verdict))
    usage = response.usage
    price_in, price_out = PRICES.get(cfg["model"], (0, 0))
    # Cache writes cost ~1.25x input, cache reads ~0.1x.
    cost = (usage.input_tokens * price_in
            + (usage.cache_creation_input_tokens or 0) * price_in * 1.25
            + (usage.cache_read_input_tokens or 0) * price_in * 0.1
            + usage.output_tokens * price_out) / 1_000_000
    return {"key": row["key"], "title": row["title"], "url": row["url"], "verdict": verdict,
            "model": response.model, "cost_usd": round(cost, 4),
            "tokens": {"input": usage.input_tokens, "output": usage.output_tokens,
                       "cache_read": usage.cache_read_input_tokens or 0}}
