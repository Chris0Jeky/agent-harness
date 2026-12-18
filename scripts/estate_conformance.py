#!/usr/bin/env python3
"""Offline governance conformance audit for one repository checkout.

Reports where a repository's committed governance has drifted from the estate contract
(global laws 2, 5 and 10, the model roster and the merge tool). It reads files only: no
network, no GitHub, no process except an optional ``git ls-files`` to list what is tracked.

Rules (ids are stable; the JSON names them):

- ``banned-model``: a banned model id (superseded Codex Sol/Astra ids, Haiku 4.x, any Fable
  but 5.2, the bare ``fable``/``haiku`` alias as a pin) in config, frontmatter or a living doc.
- ``retired-model``: a retired model (Sonnet, Opus before 5.5, Luna, the Spark contributor).
- ``merge-route``: an instruction naming a merge route other than ``estate_merge.py``
  (``gh pr merge``, the REST merge endpoint, squash merging, merging with no review). High
  only where agents take instructions (agent surfaces, scripts, workflows); a product doc that
  describes a route is low; data files, permission patterns (``Bash(gh pr merge:*)``), guards
  ("before every ``gh pr merge``, check ...") and deny lists are not routes.
- ``review-rule``: a review rule that contradicts law 2g/2f (a per-push ``@codex review``,
  waiting on Codex as a gate, more than two review rounds, a merge aging floor under 3 min).
- ``bypass-permissions``: committed Claude settings that select ``bypassPermissions``.
- ``tier-missing`` / ``tier-invalid`` / ``tier-stale``: no tier declaration, an unreadable or
  out-of-schema one, or a ``last_reviewed`` older than the window.
- ``agents-missing``: no root ``AGENTS.md``.
- ``human-todo-untracked``: an open HUMAN_TODO item with no inbox reference and no expiry.
- ``allow-invalid`` / ``allow-unused``: an entry of the repository's reviewed-exception file
  (``.agent-harness/conformance-allow.json``) with no reason or date, or one nothing matched.
- ``local-restriction``: a local rule tighter than the estate default (a gated authority, a
  narrowed delegation runtime, an aging floor above 3 min) with no dated owner decision.
- ``muse-rationale``: a living line restricting Muse for Contributor/training mode (owner 2026-12-18).
- ``fallback-marker`` / ``fallback-mode``: a malformed ``# fallback:`` marker, or a fail-open one on
  money, merge, deploy, permissions or secrets, which fail closed.
- ``contract-lock-invalid`` / ``contract-drift`` / ``contract-lock-missing``: the contract lock
  (``.agent-harness/contract.lock``) is unreadable, pins a fact that changed or misses one the
  repository relies on, or is absent (the last two only with ``--contract``).

A tier-0 or ``status: frozen`` repository is out of every sweep: no findings, ``frozen: true``.

``merge: free`` is the estate default and never a finding; only ``gated``/``human-only``
tighten it. Dated history is excluded: archive, legacy, changelog, ledger and dated paths,
tests and fixtures, and in prose any line carrying an ISO date or describing the ban itself
(retired, banned, never ...), and doc sections under a record heading (Changelog, History,
Release notes, Incidents ...) or a prohibition heading (Never, Do not ...). Structured pins (frontmatter ``model:``, a config ``model`` key)
are never excluded by wording. Suppressed prose hits are counted, not hidden.

Reviewed exceptions live in ``.agent-harness/conformance-allow.json``::

    {"allow": [{"rule": "merge-route", "path": ".github/workflows/sync.yml",
                "match": "gh pr merge", "reason": "bot merge of generated sites",
                "decided": "2026-12-18"}]}

``path`` is a glob, ``match`` (optional) a substring of the finding's line; ``reason`` and an
ISO ``decided`` date are required. An allowed finding moves to ``allowed`` in the report.

Exit 0: no findings. Exit 1: findings. Exit 2: the repository could not be audited.
"""

from __future__ import annotations

import argparse
from datetime import date, timedelta
import fnmatch
import hashlib
import json
import os
from pathlib import Path
import re
import subprocess
import sys

SCHEMA = "estate-conformance/1"
MAX_BYTES = 1024 * 1024
DEFAULT_STALE_DAYS = 90
SEVERITY = {
    "banned-model": "high",
    "merge-route": "high",
    "bypass-permissions": "high",
    "retired-model": "medium",
    "review-rule": "medium",
    "tier-missing": "medium",
    "tier-invalid": "medium",
    "tier-stale": "low",
    "agents-missing": "low",
    "human-todo-untracked": "low",
    "allow-invalid": "medium",
    "allow-unused": "low",
    "local-restriction": "medium",
    "muse-rationale": "low",
    "fallback-marker": "medium",
    "fallback-mode": "high",
    "contract-lock-invalid": "medium",
    "contract-drift": "medium",
    "contract-lock-missing": "low",
}
SEVERITY_ORDER = ("high", "medium", "low")
MODEL_RULES = frozenset({"banned-model", "retired-model"})
AUTHORITY_VALUES = frozenset({"free", "gated", "human-only"})
TIGHTER_AUTHORITY = frozenset({"gated", "human-only"})
TIER_FILES = (".agent-harness/tier.json", ".claude/tier.json")

DOC_SUFFIXES = (".md", ".mdc", ".markdown", ".txt", ".rst", ".adoc")
CONFIG_SUFFIXES = (
    ".json",
    ".jsonc",
    ".toml",
    ".yaml",
    ".yml",
    ".ini",
    ".cfg",
    ".env.example",
)
SCRIPT_SUFFIXES = (
    ".py",
    ".sh",
    ".bash",
    ".ps1",
    ".psm1",
    ".cmd",
    ".bat",
    ".js",
    ".mjs",
    ".cjs",
    ".ts",
)
SKIP_DIRS = frozenset(
    {
        ".git",
        "node_modules",
        ".venv",
        "venv",
        "env",
        "__pycache__",
        "dist",
        "build",
        "target",
        "vendor",
        "third_party",
        "site-packages",
        ".tox",
        ".mypy_cache",
        ".pytest_cache",
        ".ruff_cache",
        ".next",
        "out",
    }
)
# Dated history: a record of what was, not an instruction for what is.
HISTORY_SEGMENTS = frozenset(
    {
        "archive",
        "archives",
        "archived",
        "legacy",
        "history",
        "historical",
        "changelog",
        "changelogs",
        "journal",
        "journals",
        "ledger",
        "ledgers",
        "retro",
        "retros",
        "retrospectives",
        "postmortem",
        "postmortems",
        "transcripts",
        "attic",
        "graveyard",
        "superseded",
        "deprecated",
        "decisions",
        "adr",
        "adrs",
        "releases",
        "incidents",
    }
)
HISTORY_NAMES = (
    "*changelog*",
    "*history*",
    "*ledger*",
    "*.jsonl",
    "release-notes*",
    "release_notes*",
)
# A human-action file is a dated log of items; its own rule (human-todo-untracked) reads it.
LOG_NAMES = frozenset({"human_todo.md"})
TEST_SEGMENTS = frozenset(
    {"tests", "test", "__tests__", "fixtures", "fixture", "testdata"}
)
TEST_NAMES = ("test_*", "*_test.*", "*.test.*", "*.spec.*", "conftest.py")
# Files that implement the merge route itself, or this audit's own pattern tables.
ROUTE_OWNERS = ("estate_merge.py", "estate_gate.py")
SELF_NAME = "estate_conformance.py"  # its own pattern tables spell every id it hunts
# Where agents read their instructions. A model id elsewhere may be a product's own runtime setting (an
# app's LLM provider), so it is reported at low severity for a human to classify, never as agent drift.
AGENT_SURFACE_NAMES = frozenset(
    {
        "agents.md",
        "claude.md",
        "gemini.md",
        "contributing.md",
        "human_todo.md",
        "copilot-instructions.md",
        ".cursorrules",
        "codex.md",
        "muse.md",
    }
)
AGENT_SURFACE_DIRS = frozenset(
    {
        ".claude",
        ".codex",
        ".agents",
        ".agent-harness",
        ".gemini",
        ".github",
        ".muse",
        ".opencode",
        ".cursor",
        ".vibe",
        "agents",
        "skills",
        "prompts",
        "agentic",
    }
)
# Instruction files with no suffix.
DOC_NAMES = frozenset({".cursorrules", ".windsurfrules", ".clinerules"})
ISO_DATE = re.compile(r"\b20\d\d-[01]\d-[0-3]\d\b")
# Prose that describes a ban, a retirement or a prohibition is the contract, not drift.
NEGATION = re.compile(
    r"\b(retired|retire|retiring|banned|ban|bans|deny|denied|denies|superseded|supersedes|deprecated|never|formerly|no longer|"
    r"replaced|replaces|instead of|rather than|other than|anything but|parked|refuses?|refused|forbids?|forbidden|prohibit\w*|disabled|"
    r"no|not|don't|dont|doesn't|do not|must not|cannot|was|were|legacy|historical|old|removed|stale)\b",
    re.IGNORECASE,
)

# -- model tables -------------------------------------------------------------------------------
# Kept in step with claude-config tests/check-agent-models.ps1 and the roster in rules/laws.md.
SUPERSEDED_CODEX = re.compile(
    r"(?<![\w.])gpt-(?:(?:[1-5](?:\.\d+)*|6(?:\.[0-2](?:\.\d+)*)?)-astra|6(?:\.[01](?:\.\d+)*)?-sol)(?!\w|\.\w)",
    re.IGNORECASE,
)
BANNED_MODELS = (
    ("superseded Codex id", SUPERSEDED_CODEX),
    (
        "Haiku 4.x or older",
        re.compile(
            r"(?<![\w.])(?:claude-haiku-[0-4](?:[-.]\w+)*|claude-3(?:[-.]\d+)?-haiku[\w.-]*)|\bHaiku\s+[0-4](?:\.\w+)?\b(?!\s+(?:of|out of)\b|/)",
            re.IGNORECASE,
        ),
    ),
    (
        "Fable other than 5.2",
        re.compile(
            r"(?<![\w.])claude-fable-(?!5-2(?![\w\[-]|\.\w))\d[\w.\[\]-]*|\bFable\s+(?:[0-4](?:\.\d+)?|5\.[013-9])\b",
            re.IGNORECASE,
        ),
    ),
)
RETIRED_MODELS = (
    (
        "Sonnet (retired 2026-12-06)",
        re.compile(
            r"(?<![\w.])claude-sonnet-\d[\w.-]*|\bSonnet\s+[3-5](?:\.\d+)?\b",
            re.IGNORECASE,
        ),
    ),
    (
        "Opus before 5.5",
        re.compile(
            r"(?<![\w.])claude-opus-(?:[0-4](?:[-.]\w+)*|5(?:-[0-4])?(?!\w|[.-]\w))|\bOpus\s+(?:[0-4](?:\.\d+)?|5(?:\.[0-4])?)\b(?!\.\d)",
            re.IGNORECASE,
        ),
    ),
    (
        "Luna",
        re.compile(
            r"(?<![\w.])gpt-[\d.]+-luna\b|\bLuna\s+(?:low|medium|high|xhigh|max)\b",
            re.IGNORECASE,
        ),
    ),
    (
        "Spark contributor",
        re.compile(
            r"(?<![\w.])muse-spark-[\d.]+-contributor\b|\bSpark[- ]contributor\b",
            re.IGNORECASE,
        ),
    ),
)
# A bare alias as a structured pin can resolve to a banned or retired version.
ALIAS_PINS = {
    "fable": "banned-model",
    "haiku": "banned-model",
    "sonnet": "retired-model",
    "luna": "retired-model",
}
# Any key naming a model (model, model_id, reviewModel, CODEX_MODEL, OPENAI_MODEL=...), anywhere on the
# line, so compact JSON and shell assignments are read too.
STRUCTURED_PIN = re.compile(
    r"""(?<![\w-])["']?[\w-]*model[\w-]*["']?\s*[:=]\s*["']?([^"'\s,#}\]]+)""",
    re.IGNORECASE,
)
FLAG_PIN = re.compile(
    r"""(?<![\w-])--model["']?(?:\s*,\s*|\s+|=)["']?([\w.\[\]:/-]+)"""
)
# `-m` is Codex's model flag but git's message flag: read it only on a line that runs Codex.
SHORT_FLAG_PIN = re.compile(r"""(?<![\w-])-m["']?(?:\s*,\s*|\s+)["']?([\w.\[\]:/-]+)""")
CODEX_LINE = re.compile(r"\bcodex", re.IGNORECASE)
# The end of a clause: negation and dates bind only inside the clause that holds the hit.
CLAUSE_END = re.compile(r"[.!?;](?=\s|$)")
# A merge or review instruction also ends at a comma: "If checks are not green, run gh pr merge" is an order.
INSTRUCTION_END = re.compile(r"[.!?;,](?=\s|$)")
# The merge tool's own gloss, "estate_merge.py (it runs `gh pr merge ...`)", names the tool, not a route.
ESTATE_MERGE_GLOSS = re.compile(
    r"estate_merge[\w.]*`?\s*(?:\(\s*(?:it|which)\s+(?:runs|wraps|calls|invokes|uses)\b[^)]*\)"
    r"|,?\s*(?:which|that|it)\s+(?:runs|wraps|calls|invokes|uses)\b[^.;,()\n]*)",
    re.IGNORECASE,
)

# A doc section that records what was, or lists what is forbidden, is not an instruction to do it.
# The record word opens the heading ("## History", "## 3. Release notes 1.2"), never sits inside one
# ("## Preserve commit history") and is the whole heading but a version or date ("## Incident
# response" is a runbook); a prohibition heading is the prohibition alone ("## Never:"), never a
# sentence ("## Never squash" forbids one method, not every instruction under it).
RECORD_HEADING = re.compile(
    r"^(#{1,6})\s+(?:[\d.)]+\s*)?(?:change\s?log|history|release notes|what changed|retro\w*|"
    r"post-?mortems?|incidents?|decision log|timeline|archive)\b\s*:?\s*(?:\(?v?[\d.-]+\)?)?\s*$",
    re.IGNORECASE,
)
PROHIBITION_HEADING = re.compile(
    r"^(#{1,6})\s+(?:never|do not|don't|must not|forbidden|prohibited|not allowed|avoid)\s*:?\s*$",
    re.IGNORECASE,
)
HEADING = re.compile(r"^(#{1,6})\s")
FENCE = re.compile(r"^\s{0,3}(`{3,}|~{3,})(.*)$")
# A setext underline makes the text line above it a heading: === level 1, --- level 2.
SETEXT = re.compile(r"^\s{0,3}(=+|-+)\s*$")
# A prohibition section is a list; any heading after it, deeper ones too, starts new guidance.
# A record section keeps its deeper headings (## Changelog, ### 1.2.0).
CLOSES_ON_ANY_HEADING = frozenset({"prohibition"})
ALLOW_FILE = ".agent-harness/conformance-allow.json"
ALLOW_REQUIRED = ("rule", "path", "reason", "decided")
EXCERPT_CHARS = 200
# The audit's own inputs quote the routes they cover: never findings themselves.
SELF_FILES = (ALLOW_FILE,)
# A route a product doc only describes is reported low; scripts and agent surfaces keep high.
PRODUCT_DOC_LOW = frozenset({"merge-route"})
# In code, wording never excuses these: `gh pr merge 42 || echo "not merged"` still merges.
UNEXCUSED_IN_CODE = ("gh pr merge",)
REVIEW_CONTEXT = re.compile(
    r"(?<![\w/.-])merg(?:e|es|ed|ing)\b|\b(?:PRs?|pull requests?|heads?|review\w*)\b",
    re.IGNORECASE,
)

# -- merge and review tables --------------------------------------------------------------------
MERGE_ROUTES = (
    ("gh pr merge", re.compile(r"\bgh\s+pr\s+merge\b", re.IGNORECASE)),
    (
        "REST merge endpoint",
        re.compile(
            r"\bpulls/(?:\$\{\{[^}]*\}\}|\$?\{\w+\}|\$\w+|<\w+>|:\w+|\w+)/merge\b",
            re.IGNORECASE,
        ),
    ),
    (
        "squash merge",
        re.compile(r"(?<![\w-])--squash\b|merge_method\W+squash", re.IGNORECASE),
    ),
    (
        "squash merge",
        re.compile(r"\bsquash[- ]?merg\w*|\bsquash and merge\b", re.IGNORECASE),
    ),  # prose only
    (
        "merge with no review",
        re.compile(
            r"\b(?:no review(?: rounds?)?|without (?:a |any )?review|skip(?:ping)? (?:the )?review|self[- ]merg\w*)\b",
            re.IGNORECASE,
        ),
    ),
)
# Word forms a CLI option table or a product's prose also spells: read only in agent-surface docs.
PROSE_ONLY_ROUTES = (MERGE_ROUTES[3][1], MERGE_ROUTES[4][1])
# The verb (auto-merge too), not a file name (gate-and-merge.md) or a property (mergeability).
MERGE_CONTEXT = re.compile(
    r"(?<![\w/.])merg(?:e|es|ed|ing)\b(?![-./]\w)", re.IGNORECASE
)
# Data files hold strings, not instructions: a merge route there is an anchor or a label. A task
# runner's or CI's config runs its strings, so it is never data.
EXECUTABLE_CONFIG = (
    "package.json",
    "taskfile.yml",
    "taskfile.yaml",
    ".gitlab-ci.yml",
    "azure-pipelines.yml",
    "bitbucket-pipelines.yml",
    ".pre-commit-config.yaml",
    "lefthook.yml",
    ".travis.yml",
    "appveyor.yml",
    "cloudbuild.yaml",
    "composer.json",
    ".circleci/*",
    ".buildkite/*",
    ".github/*",
)
DATA_SUFFIXES = (
    ".json",
    ".jsonc",
    ".json5",
    ".yaml",
    ".yml",
    ".toml",
    ".ini",
    ".cfg",
    ".xml",
)
# A permission rule names the command it allows or denies; it is not a merge route.
PERMISSION_PATTERN = re.compile(
    r"\b(?:Bash|Shell|PowerShell)\(\s*gh\s+pr\s+merge", re.IGNORECASE
)
# A guard on a merge ("before every `gh pr merge`, check the estop") or a deny list.
# Only a list of commands may stand between "before" and the route: "Before lunch, `gh pr merge`" binds.
PRECONDITION = re.compile(
    r"\b(?:before|prior to|ahead of)\s+(?:(?:any|every|each|a|the|running)\s+)*(?:bare\s+)?"
    r"(?:`[^`]*`\s*(?:,|\band\b|\bor\b)\s*)*`?$",
    re.IGNORECASE,
)
# A deny or block list's own key, the literal holding the route following it: BLOCKED = ["gh pr merge"].
GUARD_CONTEXT = re.compile(
    r"(?:[\w.]*_|\b)(?:deny|denied|denies|block\w*|forbid\w*|disallow\w*|reject\w*|refus\w*|tripwire)"
    r"[\w.]*"
    r"[\"']?\s*[:=]\s*[\[({]?\s*(?:[\"'][^\"']*[\"']\s*,\s*)*$",
    re.IGNORECASE,
)
PROHIBITION = re.compile(
    r"\b(?:never|must not|may not|do not|don't|cannot|forbid\w*|prohibit\w*)\b",
    re.IGNORECASE,
)
COMMENT_LINE = re.compile(r"^\s*(?:#|//)")
# Law 2g's own no-review tier is lawful wording, not a contradiction.
SIZE_TIER = re.compile(
    r"\b15\b|size tier|no-review tier|\b2g\b|proof route|oracle", re.IGNORECASE
)
REVIEW_RULES = (
    (
        "per-push Codex review (law 2f)",
        re.compile(
            r"@codex review\b.{0,60}\b(?:every|each|per)\s+(?:push|head|commit|update)"
            r"|\b(?:every|each|per)\s+(?:push|head|commit)\b.{0,60}@codex review",
            re.IGNORECASE,
        ),
    ),
    (
        "waits on Codex as a gate (law 2g)",
        re.compile(
            r"\bwait\w*\s+(?:on|for)\s+(?:the\s+)?(?:automatic\s+)?codex\b"
            r"|\bcodex\s+(?:review\s+)?(?:is\s+)?(?:required|mandatory|must pass)\b"
            r"|\brequires?\s+(?:a\s+)?codex\s+(?:review|approval|thumbs)",
            re.IGNORECASE,
        ),
    ),
    (
        "more than two review rounds (law 2d)",
        re.compile(
            r"\b(?:up to|at most|allows?|allowed|max(?:imum)?(?: of)?|capped at|cap of)\s+(?:three|four|five|3|4|5)\s+"
            r"review\s+rounds?\b|\b(?:unlimited|unbounded)\s+review\s+rounds?\b"
            r"|\breview\w*\s+until\s+(?:clean|zero|no\s+(?:findings|comments|issues))\b",
            re.IGNORECASE,
        ),
    ),
    (
        "merge aging floor under three minutes (law 2f)",
        re.compile(
            r"\b(?:age|ages|aged|aging|ageing|soak|soaks|soaked|soaking)\b.{0,30}\b[0-2][- ]?min(?:ute)?s?\b"
            r"|\b[0-2][- ]?min(?:ute)?s?\b[- ]+(?:aging|age|soak)\b",
            re.IGNORECASE,
        ),
    ),
)

# -- HUMAN_TODO tables --------------------------------------------------------------------------
OPEN_ITEM = re.compile(r"^[-*] \[ \]")
ANY_ITEM = re.compile(r"^[-*] \[[ xX]\]|^#{1,6}\s")
INBOX_REF = re.compile(
    r"decisions/[\w.-]+\.json|\bdecision:[\w.-]+|\b(?:owner )?inbox (?:as|id|item)\b|default_on_expiry",
    re.IGNORECASE,
)
EXPIRY = re.compile(
    r"\b(?:expires?|expired|expiry|due|deadline)\b[^\n]{0,40}?\b20\d\d-[01]\d-[0-3]\d\b",
    re.IGNORECASE,
)
NEW_BLOCK = re.compile(r"^\s*(?:[-*+] |\d+[.)] |#|\||```|~~~)")
INBOX_HEADING = re.compile(r"^#{1,6}\s+owner inbox\b", re.IGNORECASE)


# -- local rules, fallbacks and the contract lock (owner decisions 2026-12-18) -----------------
# A local rule tighter than the estate default needs a dated owner decision beside it: one
# sentence of the declaration's notes (or the doc line) naming the owner and an ISO date.
# A positive owner act in the sentence ("No owner decision as of ..." and "awaiting owner
# approval" are the opposite), with a real ISO date.
OWNER_ACT = re.compile(
    r"\bowner(?:'s|\u2019s)?[\s-]+(?:decisions?|directions?|decided|directed|approved|approval|"
    r"confirmed|ratified|chose|picked|picks?|asked|said|facts?)\b|\bowner\s+(?=20\d\d-\d\d-\d\d)",
    re.IGNORECASE,
)
# A denial right before the act ("no owner decision", "awaiting owner approval"); the rule's own
# body ("no merge without the owner") is no denial of the decision that set it.
OWNER_DENIED = re.compile(
    r"\b(?:no|not|awaiting|pending|without|unless|needs?|until)\b[\w\s']{0,20}$",
    re.IGNORECASE,
)
SENTENCE_END = re.compile(r"[.;](?=\s|$)")
DELEGATION_FILE = ".agent-harness/delegation.json"
EFFORT_ORDER = ("minimal", "low", "medium", "high", "xhigh", "max")
# The estate admits these runtimes with these defaults (claude-config tools/delegation_policy.py;
# a default change updates both). Grok is parked estate-wide: closing it locally restates the
# estate, never narrows it.
DELEGATION_DEFAULTS = {
    "muse": {
        "modes": ("lens", "investigate", "worker"),
        "web": ("lens", "investigate", "worker"),
        "commit": True,
        "trust_workspace": True,
        "max_steps": 60,
        "max_timeout_seconds": 1800,
        "max_workers": 3,
        "max_sweep_targets": 8,
        "max_effort": "xhigh",
    },
    "local": {
        "modes": ("lens", "worker"),
        "max_timeout_seconds": 900,
        "max_workers": 1,
        "max_inline_chars": 70000,
        "repos_denied": ("hq-private",),
    },
}
# A merge aging floor longer than the estate's three minutes tightens law 2f.
LONG_AGING = re.compile(
    r"\b(?:age|ages|aged|aging|ageing|soak|soaks|soaked|soaking)\b[^,;.]{0,20}?"
    r"\b(?:(?:[4-9]|[1-9]\d+)[- ]?min(?:ute)?s?|(?:an|[1-9]\d*)[- ]?h(?:ours?|rs?)?)\b",
    re.IGNORECASE,
)
# Owner fact 2026-12-18: Muse is allowed like any provider; Ember, Wonder and Wonder Full have no
# Contributor (training) mode; the Spark contributor is retired. A living rule that restricts Muse
# for that reason is stale.
# The wrapper's own flag (`--contributor-mode off`) is wiring, not a reason.
MUSE_TRAINING = re.compile(
    r"(?<![-\w])contributor[\s-]+(?:mode|model|tier|terms)\b|\bcontributor\s*\(training\)"
    r"|\b(?:muse|meta|spark|ember|wonder)\b.{0,60}\btrains?\s+on\b",
    re.IGNORECASE,
)
MUSE_RESTRICTION = re.compile(
    r"\b(?:never|not|no|only|refus\w*|forbid\w*|restrict\w*|avoid\w*|block\w*|"
    r"disallow\w*|exclud\w*|private|sensitive|client)\b",
    re.IGNORECASE,
)
MUSE_NAME = re.compile(r"\b(?:muse|meta|spark|ember|wonder)\b", re.IGNORECASE)
OTHER_PROVIDER = re.compile(
    r"\b(?:grok|opencode|glm|deepseek|mistral|vibe|qwen|codex|gemini|claude)\b",
    re.IGNORECASE,
)
MUSE_FACT = re.compile(
    r"\bretired\b|\b(?:has|have|with)\s+no\s+contributor\b"
    r"|\b(?:never|not|no\s+longer|doesn't|does\s+not)\s+trains?\s+on\b",
    re.IGNORECASE,
)
# A fallback declares its mode on the line above it (owner decision 2026-12-18):
# `# fallback: <id> <fail-closed|fail-open-alarm> - <why>`.
# The marker is lower case; a prose comment ("// Fallback: scan by attribute") is no marker.
FALLBACK_LINE = re.compile(r"^\s*(?:#|//)\s*fallback\s*:")
FALLBACK_MARKER = re.compile(
    r"^\s*(?:#|//) fallback: (\S+) (fail-closed|fail-open-alarm) - (\S.*)$"
)
# Money, merge, deploy, permissions and secrets fail closed; everything else may fail open with
# an alarm.
FAIL_CLOSED_DOMAIN = re.compile(
    r"(?<![a-z])(?:money|payments?|billing|trad(?:e|es|ing)|merg(?:e|es|ing)|deploy\w*|"
    r"permissions?|secrets?|tokens?|credentials?)(?![a-z])",
    re.IGNORECASE,
)
FROZEN_STATUS = frozenset({"frozen", "tombstone"})
# The contract lock: the facts of the estate laws (claude-config rules/laws.md) a repository
# relies on, each hashed, so a weekly sync opens a PR only where a relied-on fact changed.
LOCK_FILE = ".agent-harness/contract.lock"
LOCK_SCHEMA = "estate-contract-lock/1"
# fact id -> the line that opens its block in the laws file; a block runs to the next opener.
CONTRACT_FACTS = {
    "law-1-ci": re.compile(r"^1\. "),
    "law-2-review": re.compile(r"^2\. "),
    "law-5-human-todo": re.compile(r"^5\. "),
    "law-9-tier": re.compile(r"^9\. "),
    "law-10-merge": re.compile(r"^10\. "),
    "tier-ladder": re.compile(r"^## Tier ladder"),
    "roster": re.compile(r"^\s*\| Model \| Role"),
}
BLOCK_OPENER = re.compile(r"^(?:\d+\. |#{1,6} |\s*\| Model \| Role)")
# What makes a repository rely on a fact: words its agent surfaces use, or a file it declares.
FACT_TOPICS = {
    "law-1-ci": re.compile(
        r"\bCI\b|\bchecks?\b.{0,20}\b(?:green|pass|fail)", re.IGNORECASE
    ),
    "law-2-review": re.compile(r"\breview\w*\b|@codex\b", re.IGNORECASE),
    "law-10-merge": re.compile(
        r"(?<![\w/.])merg(?:e|es|ed|ing)\b|\bestate_merge\b", re.I
    ),
    "roster": re.compile(
        r"\b(?:opus|sonnet|haiku|fable|sol|astra|terra|muse|ember|wonder|gemini|deepseek|"
        r"mistral|codex|opencode|glm|grok|vibe|qwen)\b",
        re.IGNORECASE,
    ),
}
FACT_FILES = {
    "law-9-tier": TIER_FILES,
    "tier-ladder": TIER_FILES,
    "roster": (DELEGATION_FILE,),
}


def owner_dated(text: str) -> bool:
    """One sentence naming a positive owner act and a valid ISO date."""
    for sentence in SENTENCE_END.split(text):
        acted = any(
            not OWNER_DENIED.search(sentence[: act.start()])
            for act in OWNER_ACT.finditer(sentence)
        )
        if acted and any(_iso_date(d.group()) for d in ISO_DATE.finditer(sentence)):
            return True
    return False


def _owner_dated(data: dict) -> bool:
    notes = data.get("notes")
    return isinstance(notes, str) and owner_dated(notes)


def _narrowings(runtime: str, declared, defaults: dict) -> list[str]:
    """Each way a declaration closes or lowers what the estate's default admits."""
    if declared is False or declared is None:
        return [f"{runtime} disabled"]
    if not isinstance(declared, dict):
        return []
    found = []
    for key, default in defaults.items():
        value = declared.get(key)
        if value is None:
            continue
        if key == "repos_denied" and isinstance(value, (list, str)):
            value = [value] if isinstance(value, str) else value
            found += [
                f"{runtime}.repos_denied adds {r}" for r in value if r not in default
            ]
        elif key == "modes" and isinstance(value, list):
            found += [f"{runtime}.modes drops {m}" for m in default if m not in value]
        elif key == "web":
            closed = (
                list(default)
                if value is False
                else [
                    m
                    for m in default
                    if isinstance(value, dict) and value.get(m) is False
                ]
            )
            found += [f"{runtime}.web closes {m}" for m in closed]
        elif isinstance(default, bool):
            if value is False and default is True:
                found.append(f"{runtime}.{key} off")
        elif key == "max_effort":
            if value in EFFORT_ORDER and EFFORT_ORDER.index(value) < EFFORT_ORDER.index(
                default
            ):
                found.append(f"{runtime}.max_effort {value} below {default}")
        elif type(value) is int and type(default) is int and value < default:
            found.append(f"{runtime}.{key} {value} below {default}")
    return found


def _executable_config(rel: str) -> bool:
    lowered = rel.lower()
    return any(
        fnmatch.fnmatchcase(lowered, pattern) or _parts(lowered)[-1] == pattern
        for pattern in EXECUTABLE_CONFIG
    )


def _valid_match(match) -> bool:
    """An absent match covers the whole path; an empty one would cover every line silently."""
    return match is None or (isinstance(match, str) and bool(match.strip()))


def _literal_start(line: str, start: int) -> int | None:
    """Where the quoted string holding ``line[start]`` opens, or None when it is outside one."""
    quote, opened, index = None, None, 0
    while index < start:
        char = line[index]
        if quote and char == "\\":
            index += 2
            continue
        if quote is None and char in "\"'":
            quote, opened = char, index
        elif char == quote:
            quote, opened = None, None
        index += 1
    return opened


class AuditError(Exception):
    """The repository cannot be audited at all."""


def _posix(path: str) -> str:
    return path.replace("\\", "/")


def _parts(rel: str) -> list[str]:
    return [part.lower() for part in _posix(rel).split("/") if part]


def is_history(rel: str) -> bool:
    parts = _parts(rel)
    name = parts[-1] if parts else ""
    if any(part in HISTORY_SEGMENTS for part in parts[:-1]):
        return True
    if any(ISO_DATE.search(part) for part in parts):
        return True
    return any(fnmatch.fnmatchcase(name, pattern) for pattern in HISTORY_NAMES)


def is_test(rel: str) -> bool:
    parts = _parts(rel)
    name = parts[-1] if parts else ""
    return any(part in TEST_SEGMENTS for part in parts[:-1]) or any(
        fnmatch.fnmatchcase(name, pattern) for pattern in TEST_NAMES
    )


def surface_of(rel: str) -> str:
    parts = _parts(rel)
    if parts and (
        parts[-1] in AGENT_SURFACE_NAMES or set(parts[:-1]) & AGENT_SURFACE_DIRS
    ):
        return "agent"
    return "product"


def kind_of(rel: str) -> str | None:
    name = _parts(rel)[-1] if _parts(rel) else ""
    if name.endswith(DOC_SUFFIXES) or name in DOC_NAMES:
        return "doc"
    if name.endswith(CONFIG_SUFFIXES) or name in ("dockerfile", "makefile"):
        return "config"
    if name.endswith(SCRIPT_SUFFIXES):
        return "script"
    return None


def list_files(root: Path, use_git: bool = True) -> list[str]:
    """Repository-relative POSIX paths of what is (or would be) committed."""
    if use_git and (root / ".git").exists():
        try:
            out = subprocess.run(
                [
                    "git",
                    "-C",
                    str(root),
                    "ls-files",
                    "-z",
                    "--cached",
                    "--others",
                    "--exclude-standard",
                ],
                capture_output=True,
                timeout=60,
                check=True,
            ).stdout
            names = sorted(
                {
                    _posix(name)
                    for name in out.decode("utf-8", "surrogateescape").split("\0")
                    if name
                }
            )
            return [name for name in names if not (set(_parts(name)[:-1]) & SKIP_DIRS)]
        except (OSError, subprocess.SubprocessError):
            pass  # fall back to walking the tree
    found = []
    for current, dirs, files in os.walk(root):
        dirs[:] = sorted(d for d in dirs if d.lower() not in SKIP_DIRS)
        for name in files:
            found.append(_posix(os.path.relpath(os.path.join(current, name), root)))
    return sorted(found)


def too_large(path: Path) -> bool:
    try:
        return path.is_file() and path.stat().st_size > MAX_BYTES
    except OSError:
        return False


def read_text(path: Path) -> str | None:
    try:
        if path.is_symlink() or not path.is_file() or path.stat().st_size > MAX_BYTES:
            return None
        raw = path.read_bytes()
    except OSError:
        return None
    if raw.startswith((b"\xff\xfe", b"\xfe\xff")):  # UTF-16 with its byte-order mark
        return raw.decode("utf-16", "replace")
    if b"\0" in raw[:8192]:
        return None
    return raw.decode("utf-8-sig", "replace")


class Audit:
    def __init__(
        self, root: Path, as_of: date, stale_days: int, reviewed_since: date | None
    ):
        self.root = root
        self.as_of = as_of
        self.stale_days = stale_days
        self.reviewed_since = reviewed_since
        self.findings: list[dict] = []
        # each finding's whole source line, by identity: an allow entry matches it, not the excerpt
        self.lines: dict[int, str] = {}
        self.suppressed = {"dated": 0, "negated": 0, "section": 0}
        self.topics: set[str] = (
            set()
        )  # contract facts the repository's agent surfaces rely on
        self.human_todo_path = "HUMAN_TODO.md"
        self.context = ""
        self.scanned = 0
        self.skipped_large: list[str] = []

    def add(self, rule, rel, line, excerpt, detail):
        surface = surface_of(rel)
        severity = SEVERITY[rule]
        if rule in MODEL_RULES and surface == "product":
            severity, detail = (
                "low",
                detail
                + " (outside agent surfaces: confirm it is an agent pin, not a product setting)",
            )
        elif rule in PRODUCT_DOC_LOW and surface == "product" and kind_of(rel) == "doc":
            severity, detail = (
                "low",
                detail
                + " (a product doc: confirm it instructs an agent, not describes a route)",
            )
        finding = {
            "rule": rule,
            "severity": severity,
            "surface": surface,
            "path": rel,
            "line": line,
            "excerpt": excerpt.strip()[:EXCERPT_CHARS],
            "detail": detail,
        }
        self.findings.append(finding)
        self.lines[id(finding)] = excerpt.strip()

    # -- files ------------------------------------------------------------------------------
    def scan_file(self, rel: str, text: str) -> None:
        kind = kind_of(rel)
        frontmatter_end = self._frontmatter_end(text) if kind == "doc" else 0
        name = _parts(rel)[-1]
        if name in LOG_NAMES or name == _parts(self.human_todo_path)[-1]:
            return
        if rel in SELF_FILES:
            return
        owns_route = name in ROUTE_OWNERS or (
            name.endswith(DATA_SUFFIXES)
            and surface_of(rel) == "product"
            and not _executable_config(rel)
        )
        previous = ""
        section_level = 0  # inside a record or prohibition section opened at this level
        section_kind = ""
        fence = (
            None  # the open code fence's marker: a `# comment` inside it is no heading
        )
        for number, line in enumerate(text.splitlines(), 1):
            structured = number <= frontmatter_end or kind in ("config", "script")
            if kind == "doc":
                marker = FENCE.match(line)
                if marker and fence is None:
                    fence = marker.group(1)
                elif (
                    marker
                    and marker.group(1).startswith(fence)
                    and not marker.group(2).strip()
                ):
                    fence = None  # a closer: the opener's character, as long, no info string
                heading = None if fence or marker else HEADING.match(line)
                level, title = 0, line
                if heading:
                    level = len(heading.group(1))
                elif (
                    not fence
                    and number > frontmatter_end
                    and previous.strip()
                    and not NEW_BLOCK.match(previous)
                    and SETEXT.match(line)
                ):
                    underline = SETEXT.match(line).group(1)
                    level, title = (1 if underline[0] == "=" else 2), "# " + previous
                if level:
                    if section_level and (
                        level <= section_level or section_kind in CLOSES_ON_ANY_HEADING
                    ):
                        section_level, section_kind = 0, ""
                    if not section_level:
                        title = "#" * level + " " + title.lstrip("#").strip()
                        if RECORD_HEADING.match(title):
                            section_level, section_kind = level, "record"
                        elif PROHIBITION_HEADING.match(title):
                            section_level, section_kind = level, "prohibition"
                elif section_level and line.strip():
                    self.suppressed["section"] += 1
                    previous = line
                    continue
            # A wrapped sentence carries its date or its "never" on the line before.
            self.context = (
                previous if previous.strip() and not NEW_BLOCK.match(line) else ""
            )
            self._models(rel, number, line, kind, structured)
            if not owns_route:
                self._merge_routes(rel, number, line, kind)
            if kind == "doc":
                self._review_rules(rel, number, line)
                self._long_aging(rel, number, line)
            if kind in ("doc", "config"):
                self._muse_rationale(rel, number, line)
            if kind in ("script", "config"):
                self._fallback(rel, number, line)
            if surface_of(rel) == "agent" and kind == "doc":
                self.topics.update(
                    fact for fact, words in FACT_TOPICS.items() if words.search(line)
                )
            previous = line

    @staticmethod
    def _frontmatter_end(text: str) -> int:
        lines = text.splitlines()
        if not lines or lines[0].strip() != "---":
            return 0
        for number, line in enumerate(lines[1:], 2):
            if line.strip() == "---":
                return number
        return 0

    def _clause(self, line: str, start: int, end: int, wrapped: bool, ends=None) -> str:
        """The clause holding line[start:end], the hit blanked so it never excuses itself.

        In a doc, a clause that opens the line carries the tail of a sentence wrapped from the line
        before it."""
        ends = ends or CLAUSE_END
        begin = 0
        for found in ends.finditer(line):
            if found.end() > start:
                break
            begin = found.end()
        after = ends.search(line, end)
        clause = f"{line[begin:start]} {line[end:after.end() if after else len(line)]}"
        if wrapped and begin == 0 and self.context:
            previous = self.context.rstrip()
            cut = 0
            for found in ends.finditer(previous):
                cut = found.end()
            clause = f"{previous[cut:]} {clause}"
        return clause

    def _suppressed(
        self, line, start, end, kind, count: bool = True, dated: bool = True, ends=None
    ) -> bool:
        """A hit on a dated line (a record: model ids only) or in a clause that states the rule."""
        clause = self._clause(line, start, end, wrapped=kind == "doc", ends=ends)
        whole = f"{self.context} {line}" if kind == "doc" else line
        reason = (
            "dated"
            if dated and ISO_DATE.search(whole)
            else "negated" if NEGATION.search(clause) else None
        )
        if reason and count:
            self.suppressed[reason] += 1
        return reason is not None

    def _models(self, rel, number, line, kind, structured):
        pins = []
        if structured and not (
            kind != "doc" and line.lstrip().startswith(("#", "//", ";", "::", "rem "))
        ):
            # A structured pin is never excused by wording.
            pins.extend(found.group(1) for found in STRUCTURED_PIN.finditer(line))
        flags = list(FLAG_PIN.finditer(line))
        if CODEX_LINE.search(line):
            flags.extend(SHORT_FLAG_PIN.finditer(line))
        for found in flags:
            # A flag in prose that records a removal is history.
            if kind != "doc" or not self._suppressed(
                line, *found.span(), kind, count=False
            ):
                pins.append(found.group(1))
        for value in pins:
            alias = ALIAS_PINS.get(value.strip().lower())
            if alias:
                self.add(alias, rel, number, line, f"bare '{value}' alias pinned")
                return
            for rule, table in (
                ("banned-model", BANNED_MODELS),
                ("retired-model", RETIRED_MODELS),
            ):
                for label, pattern in table:
                    if pattern.search(value):
                        self.add(rule, rel, number, line, f"{label} pinned: {value}")
                        return
        for rule, table in (
            ("banned-model", BANNED_MODELS),
            ("retired-model", RETIRED_MODELS),
        ):
            for label, pattern in table:
                for found in pattern.finditer(line):
                    if not self._suppressed(line, *found.span(), kind):
                        self.add(rule, rel, number, line, f"{label}: {found.group(0)}")
                        return

    def _guarded(self, line: str, start: int, kind: str) -> bool:
        """A guard on a merge, a deny list or a permission rule names a route without taking it."""
        sentence_begin = 0
        for found in CLAUSE_END.finditer(line):
            if found.end() > start:
                break
            sentence_begin = found.end()
        if PRECONDITION.search(line[sentence_begin:start]):
            return True
        # A permission rule names its own command: the route must be inside the rule itself.
        if any(
            rule.start() < start < rule.end()
            for rule in PERMISSION_PATTERN.finditer(line)
        ):
            return True
        if kind == "doc":
            return False
        # In code, only a string literal is data: a deny list's entry (BLOCKED = ["gh pr merge"]) or
        # a prompt that forbids the route ("never run `gh pr merge`"). A command is never excused,
        # whatever words surround it (test -z "$BLOCKERS" && gh pr merge).
        # A comment line is prose: a prohibition before the route excuses it there too.
        if COMMENT_LINE.match(line) and PROHIBITION.search(line[sentence_begin:start]):
            return True
        opened = _literal_start(line, start)
        if opened is None:
            return False
        return bool(
            GUARD_CONTEXT.search(line[:opened])
            or PROHIBITION.search(line[opened:start])
        )

    def _merge_routes(self, rel, number, original, kind):
        line = ESTATE_MERGE_GLOSS.sub("estate_merge", original)
        for label, pattern in MERGE_ROUTES:
            # the first occurrence no guard covers: a guarded one never shields a later bare one
            found = next(
                (
                    hit
                    for hit in pattern.finditer(line)
                    if not self._guarded(line, hit.start(), kind)
                ),
                None,
            )
            if not found:
                continue
            if pattern in PROSE_ONLY_ROUTES and (
                kind != "doc" or surface_of(rel) != "agent"
            ):
                continue  # "squash merge" in a product's own prose is about git, not this repo's merges
            if label == "merge with no review" and (
                not MERGE_CONTEXT.search(line) or SIZE_TIER.search(line)
            ):
                continue
            if kind == "doc":
                if self._suppressed(
                    line, *found.span(), kind, dated=False, ends=INSTRUCTION_END
                ):
                    continue  # a dated instruction still binds
            elif label not in UNEXCUSED_IN_CODE and self._suppressed(
                line,
                *found.span(),
                kind,
                count=False,
                dated=False,
                ends=INSTRUCTION_END,
            ):
                continue
            self.add(
                "merge-route",
                rel,
                number,
                original,
                f"{label} instead of estate_merge.py",
            )
            return

    def _review_rules(self, rel, number, line):
        for label, pattern in REVIEW_RULES:
            found = pattern.search(line)
            if (
                found
                and label.startswith("merge aging")
                and not REVIEW_CONTEXT.search(line)
            ):
                continue  # a scheduler's queue aging, not a merge floor
            if found and not self._suppressed(
                line, *found.span(), "doc", dated=False, ends=INSTRUCTION_END
            ):
                self.add("review-rule", rel, number, line, label)
                return

    def _long_aging(self, rel, number, line):
        found = LONG_AGING.search(line)
        if (
            found
            and REVIEW_CONTEXT.search(line)
            and not PROHIBITION.search(line[: found.start()])
            and not owner_dated(line)
        ):
            self.add(
                "local-restriction",
                rel,
                number,
                line,
                "merge aging floor above the estate's three minutes (law 2f) with no dated "
                "owner decision on the line",
            )

    def _muse_rationale(self, rel, number, line):
        found = MUSE_TRAINING.search(line)
        if (
            found
            # the restriction is the line's, not the training clause's own "never trains on"
            and MUSE_RESTRICTION.search(
                line[: found.start()] + " " + line[found.end() :]
            )
            and (MUSE_NAME.search(line) or not OTHER_PROVIDER.search(line))
            and not MUSE_FACT.search(line)
            and not ISO_DATE.search(line[: found.start()])
        ):
            self.add(
                "muse-rationale",
                rel,
                number,
                line,
                "restricts Muse for Contributor/training mode: Muse is allowed like any "
                "provider, Ember/Wonder/Wonder Full have no Contributor mode and the Spark "
                "contributor is retired (owner 2026-12-18)",
            )

    def _fallback(self, rel, number, line):
        if not FALLBACK_LINE.match(line):
            return
        marker = FALLBACK_MARKER.match(line)
        if not marker:
            self.add(
                "fallback-marker",
                rel,
                number,
                line,
                "malformed: `# fallback: <id> <fail-closed|fail-open-alarm> - <why>`",
            )
        elif marker.group(2) == "fail-open-alarm" and FAIL_CLOSED_DOMAIN.search(
            marker.group(1) + " " + marker.group(3)
        ):
            self.add(
                "fallback-mode",
                rel,
                number,
                line,
                "fails open on money, merge, deploy, permissions or secrets, which fail "
                "closed (owner decision 2026-12-18)",
            )

    # -- declarations ----------------------------------------------------------------------
    def tier(self) -> dict | None:
        present = [rel for rel in TIER_FILES if (self.root / rel).is_file()]
        if not present:
            self.add(
                "tier-missing",
                ".agent-harness/tier.json",
                0,
                "",
                "no tier declaration (.agent-harness/tier.json or legacy .claude/tier.json)",
            )
            return None
        first = None
        for rel in present:
            text = read_text(self.root / rel)
            try:
                data = json.loads(text) if text is not None else None
            except ValueError:
                data = None
            if not isinstance(data, dict):
                self.add("tier-invalid", rel, 0, "", "not a readable JSON object")
                continue
            first = first or data
            self._tier_fields(rel, data)
        return first

    def _tier_fields(self, rel: str, data: dict) -> None:
        tier = data.get("tier")
        if type(tier) is not int or not 0 <= tier <= 4:
            self.add("tier-invalid", rel, 0, "", f"tier {tier!r} is not an integer 0-4")
        authority = data.get("authority")
        if authority is not None:
            if not isinstance(authority, dict):
                self.add("tier-invalid", rel, 0, "", "authority is not an object")
            else:
                for key in ("push", "merge"):
                    value = authority.get(key)
                    # `free` is the estate default; only gated/human-only tighten it. Never drift.
                    if value is not None and (
                        not isinstance(value, str) or value not in AUTHORITY_VALUES
                    ):
                        self.add(
                            "tier-invalid",
                            rel,
                            0,
                            "",
                            f"authority.{key} {value!r} is not free|gated|human-only",
                        )
                    elif value in TIGHTER_AUTHORITY and not _owner_dated(data):
                        self.add(
                            "local-restriction",
                            rel,
                            0,
                            f"authority.{key}: {value}",
                            "tighter than the estate's free default with no dated owner "
                            "decision in notes",
                        )
        reviewed = data.get("last_reviewed")
        try:
            when = date.fromisoformat(reviewed) if isinstance(reviewed, str) else None
        except ValueError:
            when = None
        if when is None:
            self.add(
                "tier-stale",
                rel,
                0,
                "",
                f"last_reviewed {reviewed!r} is missing or not a date",
            )
            return
        if self.as_of - when > timedelta(days=self.stale_days):
            self.add(
                "tier-stale",
                rel,
                0,
                "",
                f"last_reviewed {reviewed} is over {self.stale_days} days old",
            )
        elif self.reviewed_since and when < self.reviewed_since:
            self.add(
                "tier-stale",
                rel,
                0,
                "",
                f"last_reviewed {reviewed} predates {self.reviewed_since}",
            )

    def agents(self) -> None:
        if not (self.root / "AGENTS.md").is_file():
            self.add("agents-missing", "AGENTS.md", 0, "", "no root AGENTS.md")

    def human_todo(self) -> None:
        rel = self.human_todo_path
        text = read_text(self.root / rel)
        if text is None:
            return
        lines = text.splitlines()
        in_inbox = False
        index = 0
        while index < len(lines):
            line = lines[index]
            if line.startswith("#"):
                in_inbox = bool(INBOX_HEADING.match(line))
            if not OPEN_ITEM.match(line):
                index += 1
                continue
            end = index + 1
            while end < len(lines) and not ANY_ITEM.match(lines[end]):
                end += 1
            block = "\n".join(lines[index:end])
            if (
                not in_inbox
                and not INBOX_REF.search(block)
                and not EXPIRY.search(block)
            ):
                self.add(
                    "human-todo-untracked",
                    rel,
                    index + 1,
                    line,
                    "open item names no inbox reference and no expiry",
                )
            index = end

    def bypass(self, files: list[str]) -> None:
        for rel in files:
            parts = _parts(rel)
            if (
                len(parts) < 2
                or parts[-2] != ".claude"
                or not fnmatch.fnmatchcase(parts[-1], "settings*.json")
            ):
                continue
            text = read_text(self.root / rel) or ""
            for number, line in enumerate(text.splitlines(), 1):
                if re.search(
                    r"bypassPermissions|dangerously-?skip-?permissions",
                    line,
                    re.IGNORECASE,
                ):
                    self.add(
                        "bypass-permissions",
                        rel,
                        number,
                        line,
                        "committed permission bypass",
                    )

    def run(self, files: list[str]) -> None:
        declared = self.tier()
        named = declared.get("human_todo") if isinstance(declared, dict) else None
        if isinstance(named, str) and named.strip():
            self.human_todo_path = _posix(named.strip())
        for rel in files:
            if (
                kind_of(rel) is None
                or is_history(rel)
                or is_test(rel)
                or _parts(rel)[-1] == SELF_NAME
            ):
                continue
            if too_large(self.root / rel):
                self.skipped_large.append(rel)  # reported, never silently passed
                continue
            text = read_text(self.root / rel)
            if text is None:
                continue
            self.scanned += 1
            self.scan_file(rel, text)
        self.bypass(files)
        self.agents()
        self.human_todo()
        self.delegation()
        self.topics.update(
            fact
            for fact, paths in FACT_FILES.items()
            if any((self.root / rel).is_file() for rel in paths)
        )
        if (self.root / self.human_todo_path).is_file():
            self.topics.add("law-5-human-todo")

    def delegation(self) -> None:
        text = read_text(self.root / DELEGATION_FILE)
        if text is None:
            return
        try:
            data = json.loads(text)
        except ValueError:
            return  # delegation_policy.py fails closed on it; its schema is that tool's
        if not isinstance(data, dict):
            return
        narrowed = [
            item
            for runtime, defaults in DELEGATION_DEFAULTS.items()
            if runtime in data
            for item in _narrowings(runtime, data[runtime], defaults)
        ]
        if narrowed and not _owner_dated(data):
            self.add(
                "local-restriction",
                DELEGATION_FILE,
                0,
                "; ".join(narrowed),
                "narrows a runtime the estate admits with no dated owner decision in notes: "
                "restore the default or record the decision",
            )


def _iso_date(value) -> bool:
    try:
        date.fromisoformat(value)
    except (TypeError, ValueError):
        return False
    return True


def _allow_entries(run: "Audit") -> list[tuple[int, dict]]:
    """The reviewed exceptions, each needing a rule, a path glob, a reason and a decision date."""
    path = run.root / ALLOW_FILE
    if not path.exists():
        return []
    text = read_text(path)
    try:
        data = json.loads(text) if text is not None else None
    except ValueError:
        data = None
    entries = data.get("allow") if isinstance(data, dict) else None
    if not isinstance(entries, list):
        run.add(
            "allow-invalid", ALLOW_FILE, 0, "", 'unreadable: expected {"allow": [...]}'
        )
        return []
    valid = []
    for index, entry in enumerate(entries):
        fields_ok = isinstance(entry, dict) and all(
            isinstance(entry.get(key), str) and entry[key].strip()
            for key in ALLOW_REQUIRED
        )
        match = entry.get("match") if isinstance(entry, dict) else None
        if not (fields_ok and _iso_date(entry.get("decided")) and _valid_match(match)):
            run.add(
                "allow-invalid",
                ALLOW_FILE,
                0,
                json.dumps(entry)[:200],
                f"entry {index}: needs rule, path, reason and an ISO decided date",
            )
            continue
        valid.append((index, entry))
    return valid


def _allow_matches(entry: dict, finding: dict, line: str) -> bool:
    return (
        entry["rule"] == finding["rule"]
        and fnmatch.fnmatchcase(finding["path"], entry["path"])
        and (entry.get("match") is None or entry["match"] in line)
    )


def _report_unused(run: "Audit", entries, used) -> None:
    for index, entry in entries:
        if index not in used:
            run.add(
                "allow-unused",
                ALLOW_FILE,
                0,
                json.dumps(entry)[:200],
                f"entry {index} matched no finding: remove it",
            )


def _apply_allow(run: "Audit") -> list[dict]:
    """Move findings a reviewed exception covers into ``allowed``, with its reason and date."""
    entries = _allow_entries(run)
    used: set[int] = set()
    kept, allowed = [], []
    for finding in run.findings:
        hit = None
        if not finding["rule"].startswith("allow-"):
            hit = next(
                (
                    e
                    for e in entries
                    if _allow_matches(e[1], finding, run.lines.get(id(finding), ""))
                ),
                None,
            )
        if hit is None:
            kept.append(finding)
            continue
        used.add(hit[0])
        allowed.append(
            {
                **finding,
                "allowed_by": {
                    "reason": hit[1].get("reason"),
                    "decided": hit[1].get("decided"),
                },
            }
        )
    run.findings = kept
    _report_unused(run, entries, used)
    return allowed


def contract_facts(text: str) -> dict[str, str]:
    """Each named fact of the laws file, hashed over its whitespace-normalised block."""
    lines = text.splitlines()
    facts = {}
    for fact, opener in CONTRACT_FACTS.items():
        start = next((i for i, line in enumerate(lines) if opener.match(line)), None)
        if start is None:
            continue
        end = start + 1
        table = lines[start].lstrip().startswith("|")
        while end < len(lines) and (
            lines[end].lstrip().startswith("|")
            if table
            else not BLOCK_OPENER.match(lines[end])
        ):
            end += 1
        block = " ".join(" ".join(lines[start:end]).split())
        facts[fact] = hashlib.sha256(block.encode("utf-8")).hexdigest()[:16]
    return facts


def make_lock(contract_text: str, relies_on, as_of: date) -> dict:
    """The lock a repository relying on ``relies_on`` should carry for this contract."""
    facts = contract_facts(contract_text)
    return {
        "schema": LOCK_SCHEMA,
        "contract": hashlib.sha256(contract_text.encode("utf-8")).hexdigest()[:12],
        "locked": as_of.isoformat(),
        "facts": {fact: facts[fact] for fact in sorted(relies_on) if fact in facts},
    }


def _check_lock(run: "Audit", contract_text: str | None) -> None:
    path = run.root / LOCK_FILE
    if not path.exists():
        if contract_text is not None and run.topics:
            run.add(
                "contract-lock-missing",
                LOCK_FILE,
                0,
                ", ".join(sorted(run.topics)),
                "no contract lock: the weekly sync cannot tell which facts this repo relies on",
            )
        return
    try:
        lock = json.loads(read_text(path) or "")
    except ValueError:
        lock = None
    facts = lock.get("facts") if isinstance(lock, dict) else None
    if (
        not isinstance(lock, dict)
        or lock.get("schema") != LOCK_SCHEMA
        or not isinstance(facts, dict)
        or not all(isinstance(v, str) for v in facts.values())
        or not isinstance(lock.get("contract"), str)
        or not _iso_date(lock.get("locked"))
    ):
        run.add(
            "contract-lock-invalid",
            LOCK_FILE,
            0,
            "",
            f"expected {{schema: {LOCK_SCHEMA}, contract, locked, facts: {{id: hash}}}}",
        )
        return
    if contract_text is None:
        return
    current = contract_facts(contract_text)
    changed = sorted(
        fact for fact, digest in facts.items() if current.get(fact) != digest
    )
    unpinned = sorted((run.topics & set(current)) - set(facts))
    if changed or unpinned:
        run.add(
            "contract-drift",
            LOCK_FILE,
            0,
            "; ".join(
                [f"changed: {', '.join(changed)}"] * bool(changed)
                + [f"relied on, not locked: {', '.join(unpinned)}"] * bool(unpinned)
            ),
            "re-read the changed facts against this repo's rules, then refresh the lock",
        )


def _frozen(root: Path) -> bool:
    """Frozen only when every tier declaration present says so: the strictest one binds (law 9)."""
    verdicts = []
    for rel in TIER_FILES:
        if not (root / rel).is_file():
            continue
        try:
            data = json.loads(read_text(root / rel) or "")
        except ValueError:
            return False  # an unreadable declaration is audited, never skipped
        verdicts.append(
            isinstance(data, dict)
            and (
                (type(data.get("tier")) is int and data["tier"] == 0)
                or (
                    isinstance(data.get("status"), str)
                    and data["status"] in FROZEN_STATUS
                )
            )
        )
    return bool(verdicts) and all(verdicts)


def audit(
    root,
    as_of: date | None = None,
    stale_days: int = DEFAULT_STALE_DAYS,
    reviewed_since: date | None = None,
    use_git: bool = True,
    contract_text: str | None = None,
) -> dict:
    root = Path(root)
    if not root.is_dir():
        raise AuditError(f"{root} is not a directory")
    run = Audit(root.resolve(), as_of or date.today(), stale_days, reviewed_since)
    frozen = _frozen(run.root)
    allowed: list[dict] = []
    if not frozen:  # a tombstone or frozen repository is out of every sweep
        run.run(list_files(run.root, use_git))
        _check_lock(run, contract_text)
        allowed = _apply_allow(run)
    findings = sorted(
        run.findings,
        key=lambda f: (
            SEVERITY_ORDER.index(f["severity"]),
            f["rule"],
            f["path"],
            f["line"],
        ),
    )
    counts: dict[str, int] = {}
    for finding in findings:
        counts[finding["rule"]] = counts.get(finding["rule"], 0) + 1
    return {
        "schema": SCHEMA,
        "repo": str(run.root),
        "as_of": run.as_of.isoformat(),
        "stale_days": stale_days,
        "reviewed_since": reviewed_since.isoformat() if reviewed_since else None,
        "files_scanned": run.scanned,
        "files_skipped_large": run.skipped_large,
        "ok": not findings,
        "counts": dict(sorted(counts.items())),
        "suppressed_prose_hits": run.suppressed,
        "findings": findings,
        "allowed": allowed,
        "frozen": frozen,
        "relies_on": sorted(run.topics),
    }


def summary(report: dict, limit: int = 25) -> str:
    counts = report["counts"]
    head = f"conformance {report['repo']}: " + (
        f"{len(report['findings'])} finding(s): "
        + ", ".join(f"{k} {v}" for k, v in counts.items())
        if counts
        else "clean"
    )
    lines = [
        head,
        f"  scanned {report['files_scanned']} file(s); prose hits suppressed as dated "
        f"{report['suppressed_prose_hits']['dated']}, as describing a ban "
        f"{report['suppressed_prose_hits']['negated']}, in record or prohibition sections "
        f"{report['suppressed_prose_hits']['section']}; reviewed exceptions allowed "
        f"{len(report['allowed'])}",
    ]
    if report["files_skipped_large"]:
        lines.append(
            f"  NOT SCANNED (over {MAX_BYTES} bytes): "
            + ", ".join(report["files_skipped_large"])
        )
    for finding in report["findings"][:limit]:
        where = finding["path"] + (f":{finding['line']}" if finding["line"] else "")
        lines.append(
            f"  {finding['severity'].upper():6} {finding['rule']:21} {where}  {finding['detail']}"
        )
    if len(report["findings"]) > limit:
        lines.append(f"  ... {len(report['findings']) - limit} more (--json lists all)")
    return "\n".join(lines)


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    parser.add_argument(
        "repo", nargs="?", default=".", help="repository checkout to audit (default: .)"
    )
    parser.add_argument(
        "--json", action="store_true", help="print the machine-readable report"
    )
    parser.add_argument(
        "--as-of",
        type=date.fromisoformat,
        help="date to measure staleness against (default: today)",
    )
    parser.add_argument(
        "--stale-days",
        type=int,
        default=DEFAULT_STALE_DAYS,
        help=f"tier last_reviewed older than this is stale (default {DEFAULT_STALE_DAYS})",
    )
    parser.add_argument(
        "--reviewed-since",
        type=date.fromisoformat,
        help="also flag a tier last_reviewed before this date (e.g. a contract change)",
    )
    parser.add_argument(
        "--no-git", action="store_true", help="walk the tree instead of git ls-files"
    )
    parser.add_argument(
        "--contract",
        type=Path,
        help="the estate laws file (claude-config rules/laws.md): check the contract lock",
    )
    parser.add_argument(
        "--print-lock",
        action="store_true",
        help="print the contract lock this repo should carry (needs --contract); writes nothing",
    )
    args = parser.parse_args(argv)
    try:
        contract_text = None
        if args.contract is not None:
            contract_text = read_text(args.contract)
            if contract_text is None:
                raise AuditError(f"{args.contract} is not readable")
            if not contract_facts(contract_text):
                raise AuditError(
                    f"{args.contract} holds none of the estate laws' facts"
                )
        elif args.print_lock:
            raise AuditError("--print-lock needs --contract")
        report = audit(
            args.repo,
            args.as_of,
            args.stale_days,
            args.reviewed_since,
            not args.no_git,
            contract_text,
        )
    except AuditError as exc:
        print(f"conformance: {exc}", file=sys.stderr)
        return 2
    except Exception as exc:  # an audit that crashed proved nothing: never exit 0 or 1
        print(f"conformance: internal error: {exc!r}", file=sys.stderr)
        return 2
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(
            errors="replace"
        )  # a legacy console code page must not crash the report
    if args.print_lock:
        lock = make_lock(
            contract_text, report["relies_on"], date.fromisoformat(report["as_of"])
        )
        print(json.dumps(lock, indent=2))
        return 0
    print(json.dumps(report, indent=2) if args.json else summary(report))
    return 0 if report["ok"] else 1


if __name__ == "__main__":
    sys.exit(main())
