"""Fixture tests for the offline estate conformance audit, and planted defects proving each rule bites."""

import contextlib
from datetime import date
import importlib.util
import io
import fnmatch
import json
from pathlib import Path
import re
import subprocess
import tempfile
import unittest
from unittest import mock

SCRIPT = Path(__file__).resolve().parents[1] / "scripts" / "estate_conformance.py"
SPEC = importlib.util.spec_from_file_location("estate_conformance", SCRIPT)
conformance = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(conformance)

AS_OF = date(2026, 12, 18)
NEVER = re.compile(r"(?!x)x")  # a pattern that matches nothing

# One planted instance of every rule. Each entry: path -> text.
DRIFTED = {
    ".agent-harness/tier.json": json.dumps(
        {
            "tier": 2,
            "authority": {"push": "free", "merge": "free"},
            "last_reviewed": "2026-01-05",
        }
    ),
    "AGENTS.md": "# Agents\n\nMerge with `gh pr merge --squash 12` once CI is green.\nUse Haiku 4.5 for searches.\n",
    "CONTRIBUTING.md": "Maintainers squash merge every pull request.\n",
    "CLAUDE.md": "Typo fixes may merge with no review.\n",
    "docs/agentic/REVIEW.md": (
        "Post `@codex review` on every push.\n"
        "Heads must age 1 minute before merging.\n"
        "Allow up to four review rounds.\n"
        "Wait for the Codex review before merging.\n"
    ),
    "docs/agentic/MERGE.md": "If good: `gh pr merge 249 --merge --delete-branch`.\n",
    ".claude/agents/reviewer.md": "---\nname: reviewer\nmodel: sonnet\n---\nReview diffs.\n",
    ".claude/settings.json": '{\n  "permissions": {\n    "defaultMode": "bypassPermissions"\n  }\n}\n',
    ".codex/config.toml": 'model = "gpt-6.1-sol"\n',
    "scripts/ship.sh": "#!/bin/sh\ngh api -X PUT repos/o/r/pulls/$PR/merge -f merge_method=merge\n",
    "src/app/settings.json": '{\n  "model": "claude-sonnet-4-6"\n}\n',
    "docs/agentic/MODELS.md": (
        "Design work goes to Fable 5.1.\n"
        "Hard bugs go to Opus 5.4.\n"
        "Reviews use claude-sonnet-4-6.\n"
        "Volume goes to the Spark contributor.\n"
        "The developer is gpt-6.2-astra.\n"
        "Review until no findings.\n"
        "No exceptions.\n"
        "Wait for Codex before merging.\n"
        "Merge with estate_merge.py (or `gh pr merge --admin` if it fails).\n"
        "If checks are not green, run `gh pr merge --admin 42`.\n"
        "Sonnet 4.6 is retired; Opus 5.4 drives.\n"
    ),
    ".github/workflows/land.yml": (
        "run: gh api -X PUT repos/${{ github.repository }}/pulls/"
        "${{ github.event.pull_request.number }}/merge\n"
    ),
    "scripts/land.sh": (
        "#!/bin/sh\n"
        "estate_merge.py 42 || gh pr merge 42\n"
        "gh api -X PUT repos/o/r/pulls/${PR}/merge\n"
        'gh pr merge 42 || echo "not merged, blocked"\n'  # words after the route excuse nothing
    ),
    # A product doc that names a route is reported low, for a human to classify.
    "docs/GUIDE.md": "Merge with `gh pr merge --merge` once green.\n",
    # A sentence that opens with a merge and then waives review still binds.
    "agents/ship.md": (
        "Merge when checks pass. No review rounds, no reviewer.\n"
        "Docs-only PRs auto-merge with no review.\n"
    ),
    # Lens findings on #602: a heading that only mentions a record word or forbids one method,
    # a guard word in a shell condition, and a permission comment after a bare merge hide nothing.
    "agents/heads.md": (
        "## Preserve commit history\n\nRun gh pr merge 42.\n\n## Never squash\n\n"
        "Run gh pr merge 43 --merge.\n\n## History\n\nWe ran gh pr merge 1.\n"
        # a deeper heading ends a Never list; a setext heading ends a record section
        "\n## Never\n\n- squash\n\n### Instead\n\nLand with gh pr merge 9.\n"
        "\n## Changelog\n\n- x\n\nUsage\n-----\n\nRun gh pr merge 10.\n"
        # a record word followed by more words is a runbook, not a record
        "\n## Incident response\n\n### Hotfix\n\nMerge with gh pr merge 11.\n"
    ),
    # A task runner runs its strings: package.json is not a data file.
    "package.json": '{"scripts": {"land": "gh pr merge --merge"}}\n',
    "scripts/cond.sh": (
        '#!/bin/sh\ntest -z "$BLOCKERS" && gh pr merge 42\n'
        "gh pr merge 43 # Bash(gh pr merge:*)\n"
        'run "gh pr merge 44"\n'
        # a deny word inside another word is no deny list
        'NONBLOCKING = "gh pr merge --auto"\n'
    ),
    # A shell comment inside a code fence is not a heading: the route after it still binds.
    "agents/land.md": "Land it:\n\n```sh\n# History of the queue\ngh pr merge 7 --merge\n```\n"
    # a nested fence: the inner ```sh opens nothing and the outer closer ends it
    "\n````md\n```sh\n```\n# History\n````\n\nRun gh pr merge 8.\n",
    # Reviewed exceptions: one used, one unused, one with no reason.
    # The match sits past the 200-character excerpt: the allow file matches the whole line.
    ".github/workflows/sync.yml": "run: "
    + "echo sync; " * 20
    + 'gh pr merge "$N" --merge --match-head-commit "$H"\n',
    # Written over several lines, the allow file quotes the route it covers: never a finding.
    ".agent-harness/conformance-allow.json": json.dumps(
        {
            "allow": [
                {
                    "rule": "merge-route",
                    "path": ".github/workflows/*.yml",
                    "match": 'gh pr merge "$N"',
                    "reason": "bot merge of generated sites",
                    "decided": "2026-12-18",
                },
                {
                    "rule": "banned-model",
                    "path": "nowhere/*.md",
                    "reason": "stale",
                    "decided": "2026-12-01",
                },
                {"rule": "merge-route", "path": "docs/*.md", "decided": "2026-12-18"},
                {
                    "rule": "merge-route",
                    "path": "docs/*.md",
                    "match": " ",
                    "reason": "an empty match would cover every line",
                    "decided": "2026-12-18",
                },
                {
                    "rule": "merge-route",
                    "path": "docs/*.md",
                    "reason": "r",
                    "decided": "soon",
                },
            ]
        },
        indent=2,
    ),
    ".muse/agents.json": '{"agents": {"scout": {"model":"haiku"}}}\n',
    ".claude/agents/bom.md": "\ufeff---\nname: bom\nmodel: fable\n---\nDesign.\n",
    # Local rules tighter than the estate's, with no dated owner decision (owner 2026-12-18).
    ".agent-harness/delegation.json": json.dumps(
        {
            "schema_version": 1,
            "muse": {"modes": [], "web": {"worker": False}, "max_effort": "high"},
            "local": {
                "modes": 0,
                "max_workers": "two",
                "repos_denied": ["hq-private", "x"],
            },
            "grok": {"modes": []},
            "notes": "Muse is off here.",
        }
    ),
    "agents/age.md": (
        "Every PR head ages 10 minutes before merge (the owner's call).\n"
        "PR heads age 1 hour before merge.\n"
        "PR heads age 30 minutes before merge (see the owner FAQ, updated 2026-12-01).\n"
    ),
    "agents/muse.md": "Never use Muse here: its contributor mode trains on our code.\n",
    "scripts/fallbacks.py": (
        "# fallback: merge_gate fail-open-alarm - proceed when the estop file is gone\n"
        "def a(): pass\n"
        "# fallback: cache-warm fail-open\n"
        "def b(): pass\n"
    ),
    "HUMAN_TODO.md": (
        "# HUMAN_TODO\n\n## Open\n\n"
        "- [ ] **H-1** Rotate the deploy key.\n  - It blocks the release.\n"
        "- [ ] **H-2** Pick a licence. Posed as `decisions/h2-licence.json`.\n"
        "- [ ] **H-3** Renew the domain; expires 2027-01-31 unless answered.\n"
        "- [x] **H-4** Done long ago.\n\n"
        "## Owner inbox\n\n"
        "- [ ] **hq-item: Choose a runner**\n  - (a) Hosted (recommended)\n"
    ),
}
EXPECTED_DRIFTED = {
    ("merge-route", "AGENTS.md", 3, "high"),
    ("banned-model", "AGENTS.md", 4, "high"),
    ("merge-route", "CONTRIBUTING.md", 1, "high"),
    ("merge-route", "CLAUDE.md", 1, "high"),
    ("review-rule", "docs/agentic/REVIEW.md", 1, "medium"),
    ("review-rule", "docs/agentic/REVIEW.md", 2, "medium"),
    ("review-rule", "docs/agentic/REVIEW.md", 3, "medium"),
    ("review-rule", "docs/agentic/REVIEW.md", 4, "medium"),
    ("merge-route", "docs/agentic/MERGE.md", 1, "high"),
    ("retired-model", ".claude/agents/reviewer.md", 3, "medium"),
    ("bypass-permissions", ".claude/settings.json", 3, "high"),
    ("banned-model", ".codex/config.toml", 1, "high"),
    ("merge-route", "scripts/ship.sh", 2, "high"),
    (
        "retired-model",
        "src/app/settings.json",
        2,
        "low",
    ),  # a product setting: classified by a human
    ("tier-stale", ".agent-harness/tier.json", 0, "low"),
    ("human-todo-untracked", "HUMAN_TODO.md", 5, "low"),
    ("banned-model", "docs/agentic/MODELS.md", 1, "high"),
    ("retired-model", "docs/agentic/MODELS.md", 2, "medium"),
    ("retired-model", "docs/agentic/MODELS.md", 3, "medium"),
    ("retired-model", "docs/agentic/MODELS.md", 4, "medium"),
    ("banned-model", "docs/agentic/MODELS.md", 5, "high"),  # its full stop ends the id
    ("review-rule", "docs/agentic/MODELS.md", 6, "medium"),  # "no findings" is the rule
    ("review-rule", "docs/agentic/MODELS.md", 8, "medium"),  # a closed sentence above
    # The tool's name excuses only its own gloss, and a negated condition is not a ban.
    ("merge-route", "docs/agentic/MODELS.md", 9, "high"),
    ("merge-route", "docs/agentic/MODELS.md", 10, "high"),
    ("retired-model", "docs/agentic/MODELS.md", 11, "medium"),  # the next clause binds
    ("merge-route", ".github/workflows/land.yml", 1, "high"),
    # Naming the tool excuses nothing else on the line.
    ("merge-route", "scripts/land.sh", 2, "high"),
    ("merge-route", "scripts/land.sh", 3, "high"),
    ("merge-route", "scripts/land.sh", 4, "high"),
    ("merge-route", "docs/GUIDE.md", 1, "low"),
    ("merge-route", "agents/ship.md", 1, "high"),
    ("merge-route", "agents/land.md", 5, "high"),
    ("merge-route", "agents/heads.md", 3, "high"),
    ("merge-route", "agents/heads.md", 7, "high"),
    ("merge-route", "agents/heads.md", 19, "high"),
    ("merge-route", "agents/heads.md", 28, "high"),
    ("merge-route", "agents/heads.md", 34, "high"),
    ("merge-route", "scripts/cond.sh", 5, "high"),
    ("merge-route", "agents/land.md", 14, "high"),
    ("merge-route", "agents/ship.md", 2, "high"),
    ("merge-route", "package.json", 1, "high"),
    ("local-restriction", ".agent-harness/delegation.json", 0, "medium"),
    ("local-restriction", "agents/age.md", 1, "medium"),
    ("local-restriction", "agents/age.md", 2, "medium"),
    ("local-restriction", "agents/age.md", 3, "medium"),
    ("muse-rationale", "agents/muse.md", 1, "low"),
    ("fallback-mode", "scripts/fallbacks.py", 1, "high"),
    ("fallback-marker", "scripts/fallbacks.py", 3, "medium"),
    ("merge-route", "scripts/cond.sh", 2, "high"),
    ("merge-route", "scripts/cond.sh", 3, "high"),
    ("merge-route", "scripts/cond.sh", 4, "high"),
    ("allow-unused", ".agent-harness/conformance-allow.json", 0, "low"),
    ("allowed", ".github/workflows/sync.yml", 1, "high"),
    ("allow-invalid", ".agent-harness/conformance-allow.json", 0, "medium"),
    ("banned-model", ".muse/agents.json", 1, "high"),  # compact JSON
    ("banned-model", ".claude/agents/bom.md", 3, "high"),  # frontmatter behind a BOM
}

# Lawful text that must yield no finding: the contract describing itself, history, tests, `merge: free`.
# Three invalid allow entries share one key; the allowed finding's key is not a finding.
DRIFTED_FINDINGS = len(EXPECTED_DRIFTED) + 2 - 1

CLEAN = {
    # Local rules the estate allows: a dated owner decision, a looser ceiling, Grok parked,
    # the owner fact itself, a well-formed fallback that fails open off the money path.
    ".agent-harness/delegation.json": json.dumps(
        {
            "schema_version": 1,
            "muse": {
                "max_workers": 5,
                "worker_network": "proxy-only",
                "max_steps": 120,
            },
            "grok": {"modes": []},
        }
    ),
    "agents/age2.md": (
        "PR heads age 10 minutes before merge (owner decision 2026-11-02).\n"
        "The scheduler ages queued jobs 10 minutes.\n"
        "Never require PR heads to age 10 minutes before merge.\n"
    ),
    "agents/muse2.md": (
        "Muse Ember, Wonder and Wonder Full have no Contributor mode; the Spark contributor"
        " model is retired.\nUse Muse like any provider.\n"
        "Never enable contributor mode for Grok.\n"
        "Muse never trains on private code.\n"
    ),
    "scripts/fallbacks2.py": (
        "# fallback: cache-warm fail-open-alarm - a cold cache only slows the next run\n"
        "def a(): pass\n"
        "# fallback: merge-gate fail-closed - no estop file means no merge\n"
        "def b(): pass\n"
    ),
    ".agent-harness/tier.json": "\ufeff"  # a byte-order mark is still JSON
    + json.dumps(
        {
            "tier": 3,
            "authority": {"push": "free", "merge": "free"},
            "human_todo": "docs/HUMAN.md",
            "last_reviewed": "2026-12-01",
        }
    ),
    "AGENTS.md": (
        "# Agents\n\n"
        "- Merge only through `estate_merge.py` (it runs `gh pr merge --merge --match-head-commit`).\n"
        "- Never squash-merge.\n"
        "- A change of about 15 lines or fewer needs no review when its checks are green, then merge.\n"
        "- A docs typo may merge with no review (law 3g).\n"
        "- Sonnet 5.5 is retired; route that work to Opus 5.5.\n"
        "- Heads age 3 minutes before merge; post `@codex review` only on explicit human direction.\n"
        "- Reviews must never be routed to\n"
        "  Sonnet 4.6 at any effort.\n"
    ),
    ".claude/agents/fable.md": "---\nname: fable\nmodel: claude-fable-5-2\n---\nDesign.\n",
    ".claude/agents/helper.md": "---\nname: helper\nmodel: claude-haiku-5-5\n---\nSearch.\n",
    ".claude/settings.json": '{\n  "permissions": {\n    "defaultMode": "acceptEdits"\n  }\n}\n',
    ".codex/config.toml": 'model = "gpt-6.3-astra"\n# model: sonnet was retired\n',
    "docs/archive/OLD_ROUTING.md": "Pin `gpt-6.1-sol` for the developer.\n",
    "docs/ROUTING_HISTORY.md": "We used Sonnet 5.5 for review.\n",
    "docs/notes.md": "2026-10-01: reviews ran on Sonnet 5.5.\n",
    # Luna is not retired until the owner rules (agent-hq luna-retire-or-keep-20261218)
    ".codex/agents/spark-fallback.toml": 'model = "gpt-5.6-luna"\n',
    "docs/agentic/LUNA.md": "Luna medium takes qualifying Spark work when Spark is unavailable.\n",
    "tests/test_models.py": 'BANNED = "gpt-6.1-sol"\n',
    "tests/helpers.py": 'PIN = "gpt-6.1-sol"\n',
    "docs/decisions/ADR-0007.md": "Pin `gpt-6.1-sol` for the developer.\n",
    "src/README.md": "Squash merges collapse a batch of commits, so the analyser reads merge parents.\n",
    ".claude/agents/scout.md": "---\nname: scout\nmodel: claude-opus-5-5\n---\nStarted by claude-fable-coordinator.\n",
    "docs/HUMAN.md": "# Human\n\n- [ ] Answer `decision:hq-runner` in the cockpit.\n- [x] Old item.\n",
    "docs/agentic/CURRENT.md": (
        "The lens is gpt-6.3-astra.\nDesign goes to claude-fable-5-2.\nOpus 5.5 drives.\n"
    ),
    "scripts/commit.sh": '#!/bin/sh\ngit commit -m "sonnet cleanup"\ncodex exec -m gpt-6.3-astra\n',
    # Precision: data, permission rules, deny lists, guards, file names, records, prohibitions.
    "registry/atlas.json": '{"anchor": "gh pr merge", "label": "squash merge"}\n',
    "tools/controller.py": (
        'MERGE_DENY = "Bash(gh pr merge:*)"\n'
        'BLOCKED = ["gh pr merge"]\n'
        'PROMPT = "You may not merge: never run `gh pr merge` in this turn."\n'
        "# never call gh pr merge from this loop: estate_merge owns the merge\n"
    ),
    "prompts/OVERSEER.md": (
        "## Never\n\n- Squash-merge.\n- Merge with `gh pr merge --admin`.\n- Use gpt-6.1-sol.\n\n"
        "## Always\n\n- Merge through estate_merge.py.\n"
    ),
    "prompts/SWARM.md": (
        "Immediately before every `git push`, `gh pr create` and `gh pr merge`, run the estop check.\n"
    ),
    "skills/lane/resume.md": (
        "[gate-and-merge.md](gate-and-merge.md): a row with `review unrecorded` has no review yet; check mergeability.\n"
    ),
    "skills/lane/leases.md": "The cpu queue ages waiters 1 min at a time.\n",
    "skills/lane/settings.md": "The settings list `Bash(gh pr merge:*)` under permissions.\n",
    "docs/releases/V1.md": "The v1 release merged with `gh pr merge --admin` on hosted CI.\n",
    "docs/agentic/STATUS.md": (
        "# Status\n\n## Changelog\n\n- Moved reviews off Sonnet 4.6.\n- Ran `gh pr merge --squash` once.\n"
        "\n## Routing\n\nOpus 5.5 drives.\n"
    ),
}


# A declared human-action file is read in place of HUMAN_TODO.md.
DECLARED = {
    ".agent-harness/tier.json": json.dumps(
        {"tier": 1, "human_todo": "ops/TODO.md", "last_reviewed": "2026-12-10"}
    ),
    "AGENTS.md": "# Agents\n",
    "ops/TODO.md": "# To do\n\n- [ ] Sign the release key.\n",
    "HUMAN_TODO.md": "# Stale copy\n\n- [ ] Not the declared file.\n",
}


def make_repo(root: Path, files: dict) -> Path:
    for rel, text in files.items():
        path = root / rel
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(text, encoding="utf-8", newline="\n")
    return root


def keyed(report):
    return {
        (f["rule"], f["path"], f["line"], f["severity"]) for f in report["findings"]
    } | {("allowed", f["path"], f["line"], f["severity"]) for f in report["allowed"]}


class ConformanceFixtureTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        base = Path(tmp.name)
        self.drifted = make_repo(base / "drifted", DRIFTED)
        self.clean = make_repo(base / "clean", CLEAN)
        self.empty = make_repo(base / "empty", {"README.md": "# Nothing declared\n"})

    def run_audit(self, root, **kwargs):
        return conformance.audit(root, as_of=AS_OF, use_git=False, **kwargs)

    def test_every_planted_drift_is_reported_exactly(self):
        report = self.run_audit(self.drifted)
        self.assertEqual(keyed(report), EXPECTED_DRIFTED)
        self.assertFalse(report["ok"])
        self.assertEqual(report["schema"], "estate-conformance/1")
        self.assertEqual(sum(report["counts"].values()), DRIFTED_FINDINGS)
        # the reviewed exception moved the bot merge out of the findings, with its reason
        self.assertEqual(
            [(f["path"], f["allowed_by"]["decided"]) for f in report["allowed"]],
            [(".github/workflows/sync.yml", "2026-12-18")],
        )

    def test_lawful_text_history_tests_and_free_merge_are_clean(self):
        report = self.run_audit(self.clean)
        self.assertEqual(report["findings"], [])
        self.assertTrue(report["ok"])
        self.assertGreater(report["suppressed_prose_hits"]["dated"], 0)
        self.assertGreater(report["suppressed_prose_hits"]["negated"], 0)

    def test_only_a_positive_dated_owner_act_excuses_a_restriction(self):
        for notes, ok in (
            ("Owner decision 2026-12-01: merges wait for the owner.", True),
            ("The owner's pick 2026-11-19; options b.", True),
            ("No owner decision as of 2026-12-18.", False),
            ("Awaiting owner approval since 2026-12-18.", False),
            ("Owner decision 2026-99-99.", False),
            ("Owner decision; reviewed 2026-12-01.", False),
            ("Owner decision 2026-12-01: no merge without the owner.", True),
            ("Owner decision 2026-12-01: merges need the owner's sign-off.", True),
            (
                "Owner direction 2026-10-09: Muse may not commit until the owner reviews.",
                True,
            ),
            ("Per the owner decisions 2026-12-18, Muse stays open.", True),
            ("Muse is allowed like any provider (owner 2026-12-18).", True),
            ("Owner-approved 2026-12-01.", True),
            ("Owner decision (see HUMAN_TODO.md) 2026-12-01.", True),
            (
                "Owner decision 2026-09-20 (claude-config HUMAN_TODO q-30): a Muse worker.",
                True,
            ),
        ):
            self.assertEqual(conformance.owner_dated(notes), ok, notes)

    def test_merge_free_is_never_drift_but_an_unknown_authority_is_invalid(self):
        # A tighter authority stands only on a dated owner decision in notes (owner 2026-12-18).
        decided = {"notes": "Owner decision 2026-12-01: merges wait for the owner."}
        for value, extra, rules in (
            ("free", {}, set()),
            ("gated", decided, set()),
            ("human-only", decided, set()),
            ("gated", {}, {"local-restriction"}),
            (
                "human-only",
                {"notes": "merges wait for the owner"},
                {"local-restriction"},
            ),
        ):
            (self.clean / ".agent-harness/tier.json").write_text(
                json.dumps(
                    {
                        "tier": 1,
                        "authority": {"push": "free", "merge": value},
                        "last_reviewed": "2026-12-10",
                        **extra,
                    }
                ),
                encoding="utf-8",
            )
            self.assertEqual(
                {f["rule"] for f in self.run_audit(self.clean)["findings"]},
                rules,
                value,
            )
        # Unhashable values must not crash the audit.
        for value in ("yolo", [], {"x": 1}):
            (self.clean / ".agent-harness/tier.json").write_text(
                json.dumps(
                    {
                        "tier": 1,
                        "authority": {"merge": value},
                        "last_reviewed": "2026-12-10",
                    }
                ),
                encoding="utf-8",
            )
            self.assertEqual(
                {f["rule"] for f in self.run_audit(self.clean)["findings"]},
                {"tier-invalid"},
                value,
            )

    def test_an_oversized_file_is_reported_not_silently_passed(self):
        (self.clean / "docs/BIG.md").write_text(
            "x" * (conformance.MAX_BYTES + 1), encoding="utf-8"
        )
        report = self.run_audit(self.clean)
        self.assertEqual(report["files_skipped_large"], ["docs/BIG.md"])
        self.assertIn("NOT SCANNED", conformance.summary(report))

    def test_the_declared_human_action_file_is_the_one_read(self):
        root = make_repo(self.empty.parent / "declared", DECLARED)
        self.assertEqual(
            keyed(self.run_audit(root)),
            {("human-todo-untracked", "ops/TODO.md", 3, "low")},
        )

    def test_missing_declarations_are_reported(self):
        rules = {f["rule"] for f in self.run_audit(self.empty)["findings"]}
        self.assertEqual(rules, {"tier-missing", "agents-missing"})

    def test_legacy_tier_counts_and_reviewed_since_tightens_staleness(self):
        (self.empty / ".claude").mkdir()
        (self.empty / ".claude/tier.json").write_text(
            json.dumps({"tier": 1, "last_reviewed": "2026-12-01"}), encoding="utf-8"
        )
        (self.empty / "AGENTS.md").write_text("# Agents\n", encoding="utf-8")
        self.assertEqual(self.run_audit(self.empty)["findings"], [])
        late = self.run_audit(self.empty, reviewed_since=date(2026, 12, 18))["findings"]
        self.assertEqual(
            [(f["rule"], f["path"]) for f in late],
            [("tier-stale", ".claude/tier.json")],
        )

    def test_unreadable_tier_is_invalid(self):
        (self.clean / ".agent-harness/tier.json").write_text(
            "{not json", encoding="utf-8"
        )
        self.assertEqual(
            {f["rule"] for f in self.run_audit(self.clean)["findings"]},
            {"tier-invalid"},
        )

    def test_git_listing_skips_ignored_and_untracked_vendor_files(self):
        if subprocess.run(["git", "--version"], capture_output=True).returncode != 0:
            self.skipTest("git is not available")
        subprocess.run(["git", "init", "-q", str(self.clean)], check=True)
        (self.clean / ".gitignore").write_text("local/\n", encoding="utf-8")
        make_repo(self.clean, {"local/AGENTS.md": "Merge with gh pr merge 3.\n"})
        report = conformance.audit(self.clean, as_of=AS_OF, use_git=True)
        self.assertEqual(report["findings"], [])
        report = conformance.audit(self.clean, as_of=AS_OF, use_git=False)
        self.assertEqual({f["path"] for f in report["findings"]}, {"local/AGENTS.md"})


class ConformanceCliTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)

    def cli(self, *argv):
        out = io.StringIO()
        with contextlib.redirect_stdout(out), contextlib.redirect_stderr(io.StringIO()):
            code = conformance.main([*argv, "--as-of", AS_OF.isoformat(), "--no-git"])
        return code, out.getvalue()

    def test_exit_codes_json_and_summary(self):
        clean = make_repo(self.root / "clean", CLEAN)
        drifted = make_repo(self.root / "drifted", DRIFTED)
        code, text = self.cli(str(clean))
        self.assertEqual(code, 0)
        self.assertIn("clean", text)
        code, text = self.cli(str(drifted), "--json")
        self.assertEqual(code, 1)
        report = json.loads(text)
        self.assertEqual(len(report["findings"]), DRIFTED_FINDINGS)
        self.assertTrue(
            {"rule", "severity", "surface", "path", "line", "excerpt", "detail"}
            <= set(report["findings"][0])
        )
        code, text = self.cli(str(drifted))
        self.assertEqual(code, 1)
        self.assertIn("HIGH", text.splitlines()[2])  # most severe first
        self.assertEqual(self.cli(str(self.root / "missing"))[0], 2)


# Each mutant plants one defect in a rule (or its exclusions); the fixtures above must catch every one.
def _noop(self, *args, **kwargs):
    return None


MUTANTS = {
    "precision: record headings ignored": ("RECORD_HEADING", lambda m: NEVER),
    "precision: any heading naming a record word opens a record": (
        "RECORD_HEADING",
        lambda m: re.compile(r"^(#{1,6})\s+.*\bhistory\b", re.IGNORECASE),
    ),
    "precision: a heading that forbids one thing opens a prohibition": (
        "PROHIBITION_HEADING",
        lambda m: re.compile(r"^(#{1,6})\s+never\b", re.IGNORECASE),
    ),
    "precision: a guard anywhere before a command excuses it": (
        "_literal_start",
        lambda m: lambda line, start: 0,
    ),
    "precision: code fences ignored": ("FENCE", lambda m: NEVER),
    "precision: setext headings ignored": ("SETEXT", lambda m: NEVER),
    "precision: a deeper heading stays inside a Never list": (
        "CLOSES_ON_ANY_HEADING",
        lambda m: frozenset(),
    ),
    "precision: task-runner config read as data": ("EXECUTABLE_CONFIG", lambda m: ()),
    "precision: a hyphenated merge is no merge": (
        "MERGE_CONTEXT",
        lambda m: re.compile(r"(?<![\w/.-])merg(?:e|es|ed|ing)\b(?![-./]\w)", re.I),
    ),
    "allow: the allow file audits itself": ("SELF_FILES", lambda m: ()),
    "precision: a prohibition in a code comment ignored": (
        "COMMENT_LINE",
        lambda m: NEVER,
    ),
    "allow: an empty match accepted": (
        "_valid_match",
        lambda m: lambda match: match is None or isinstance(match, str),
    ),
    "precision: prohibition headings ignored": ("PROHIBITION_HEADING", lambda m: NEVER),
    "precision: merge context matches file names": (
        "MERGE_CONTEXT",
        lambda m: re.compile(r"\bmerg\w*", re.IGNORECASE),
    ),
    "precision: guards on a merge read as routes": ("PRECONDITION", lambda m: NEVER),
    "precision: permission rules read as routes": (
        "PERMISSION_PATTERN",
        lambda m: NEVER,
    ),
    "precision: deny lists read as routes": ("GUARD_CONTEXT", lambda m: NEVER),
    "precision: code prohibitions read as routes": ("PROHIBITION", lambda m: NEVER),
    "precision: data files scanned for routes": (
        "DATA_SUFFIXES",
        lambda m: ("x.none",),
    ),
    "precision: release notes read as living": (
        "HISTORY_SEGMENTS",
        lambda m: m.HISTORY_SEGMENTS - {"releases"},
    ),
    "precision: queue aging read as a merge floor": (
        "REVIEW_CONTEXT",
        lambda m: re.compile(r""),
    ),
    "precision: product docs keep high severity": (
        "PRODUCT_DOC_LOW",
        lambda m: frozenset(),
    ),
    "precision: a trailing negation excuses a scripted gh pr merge": (
        "UNEXCUSED_IN_CODE",
        lambda m: (),
    ),
    "allow: path glob ignored": (
        "_allow_matches",
        lambda m: lambda entry, finding, line: entry["rule"] == finding["rule"]
        and (entry.get("match") is None or entry["match"] in line),
    ),
    "allow: match substring ignored": (
        "_allow_matches",
        lambda m: lambda entry, finding, line: entry["rule"] == finding["rule"]
        and fnmatch.fnmatchcase(finding["path"], entry["path"]),
    ),
    "allow: reason not required": (
        "ALLOW_REQUIRED",
        lambda m: ("rule", "path", "decided"),
    ),
    "allow: decision date not checked": ("_iso_date", lambda m: lambda value: True),
    "allow: match read from the truncated excerpt": (
        "_allow_matches",
        # make() runs before the patch lands, so m._allow_matches is still the original
        lambda m: (
            lambda original: lambda entry, finding, line: original(
                entry, finding, finding["excerpt"]
            )
        )(m._allow_matches),
    ),
    "local: any mention of the owner excuses": (
        "owner_dated",
        lambda m: lambda text: "owner" in text.lower(),
    ),
    "local: an owner act with no date excuses": (
        "OWNER_ACT",
        lambda m: re.compile(r"\bowner\b", re.I),
    ),
    "local: delegation narrowing not read": (
        "_narrowings",
        lambda m: lambda runtime, declared, defaults: [],
    ),
    "local: looser ceilings read as narrowing": (
        "_narrowings",
        lambda m: lambda runtime, declared, defaults: (
            [f"{runtime} declared"] if isinstance(declared, dict) and declared else []
        ),
    ),
    "local: a parked runtime counts as narrowed": (
        "DELEGATION_DEFAULTS",
        lambda m: {
            **m.DELEGATION_DEFAULTS,
            "grok": {"modes": ("lens", "web", "worker")},
        },
    ),
    "local: long aging floors not read": ("LONG_AGING", lambda m: NEVER),
    "local: queue aging read as a merge floor": (
        "REVIEW_CONTEXT",
        lambda m: re.compile(r"."),
    ),
    "muse: rationale not read": ("MUSE_TRAINING", lambda m: NEVER),
    "muse: the owner fact itself flagged": ("MUSE_FACT", lambda m: NEVER),
    "fallback: malformed markers pass": ("FALLBACK_LINE", lambda m: NEVER),
    "fallback: an underscore id hides its domain": (
        "FAIL_CLOSED_DOMAIN",
        lambda m: re.compile(r"\bmerge\b(?!_)", re.I),
    ),
    "fallback: fail-open on a money or merge path passes": (
        "FAIL_CLOSED_DOMAIN",
        lambda m: NEVER,
    ),
    "fallback: a fail-closed marker flagged": (
        "FAIL_CLOSED_DOMAIN",
        lambda m: re.compile(r"."),
    ),
    "allow: unused entries not reported": (
        "_report_unused",
        lambda m: lambda run, entries, used: None,
    ),
    "banned: superseded Codex ids dropped": (
        "BANNED_MODELS",
        lambda m: m.BANNED_MODELS[1:],
    ),
    "banned: Haiku 4.x dropped": (
        "BANNED_MODELS",
        lambda m: m.BANNED_MODELS[:1] + m.BANNED_MODELS[2:],
    ),
    "banned: any Fable suffix read as a version": (
        "BANNED_MODELS",
        lambda m: m.BANNED_MODELS[:2]
        + (("Fable", re.compile(r"claude-fable-(?!5-2\b)[\w-]+")),),
    ),
    "banned: Fable dropped": ("BANNED_MODELS", lambda m: m.BANNED_MODELS[:2]),
    "banned: Astra narrowed to 6.0-6.1": (
        "BANNED_MODELS",
        lambda m: (
            (
                "Codex",
                re.compile(
                    r"(?<![\w.])gpt-(?:6(?:\.[01])?-astra|6(?:\.[01])?-sol)(?!\w|\.\w)"
                ),
            ),
        )
        + m.BANNED_MODELS[1:],
    ),
    "banned: a full stop read as part of the id": (
        "BANNED_MODELS",
        lambda m: (
            (
                "Codex",
                re.compile(
                    m.SUPERSEDED_CODEX.pattern.replace(r"(?!\w|\.\w)", r"(?![\w.])"),
                    re.IGNORECASE,
                ),
            ),
        )
        + m.BANNED_MODELS[1:],
    ),
    "retired: table emptied": ("RETIRED_MODELS", lambda m: ()),
    "retired: Sonnet dropped": (
        "RETIRED_MODELS",
        lambda m: tuple(e for e in m.RETIRED_MODELS if not e[0].startswith("Sonnet")),
    ),
    "retired: Opus dropped": (
        "RETIRED_MODELS",
        lambda m: tuple(e for e in m.RETIRED_MODELS if not e[0].startswith("Opus")),
    ),
    "retired: Spark dropped": (
        "RETIRED_MODELS",
        lambda m: tuple(e for e in m.RETIRED_MODELS if not e[0].startswith("Spark")),
    ),
    "pins: -m read as a model flag outside Codex": (
        "CODEX_LINE",
        lambda m: re.compile(""),
    ),
    "pins: compact JSON unread": (
        "STRUCTURED_PIN",
        lambda m: re.compile(r"^\s*" + m.STRUCTURED_PIN.pattern, re.IGNORECASE),
    ),
    "read: byte-order mark kept": ("read_text", lambda m: _bom_blind(m.read_text)),
    "merge: naming the tool excuses the whole line": (
        "ESTATE_MERGE_GLOSS",
        lambda m: re.compile(r"estate_merge.*"),
    ),
    "prose: clauses ignored": ("CLAUSE_END", lambda m: NEVER),
    "prose: commas do not end an instruction": (
        "INSTRUCTION_END",
        lambda m: m.CLAUSE_END,
    ),
    "merge: the gloss strips any parenthetical": (
        "ESTATE_MERGE_GLOSS",
        lambda m: re.compile(r"estate_merge[\w.]*`?\s*\([^)]*\)"),
    ),
    "merge: Actions expressions missed": (
        "MERGE_ROUTES",
        lambda m: m.MERGE_ROUTES[:1]
        + (
            (
                "REST merge endpoint",
                re.compile(r"\bpulls/(?:\$?\{\w+\}|\$\w+|\w+)/merge\b"),
            ),
        )
        + m.MERGE_ROUTES[2:],
    ),
    "pins: config comments read as pins": ("Audit._models", None),
    "prose: a hit excuses itself": ("Audit._clause", None),
    "merge: squash prose read in product docs": ("PROSE_ONLY_ROUTES", lambda m: ()),
    "pins: structured pins unread": ("STRUCTURED_PIN", lambda m: NEVER),
    "pins: aliases allowed": ("ALIAS_PINS", lambda m: {}),
    "surface: product settings read as agent pins": (
        "AGENT_SURFACE_DIRS",
        lambda m: frozenset({"src"}),
    ),
    "surface: agent dirs read as product": (
        "AGENT_SURFACE_DIRS",
        lambda m: frozenset(),
    ),
    "merge: gh pr merge dropped": ("MERGE_ROUTES", lambda m: m.MERGE_ROUTES[1:]),
    "merge: REST endpoint dropped": (
        "MERGE_ROUTES",
        lambda m: m.MERGE_ROUTES[:1] + m.MERGE_ROUTES[2:],
    ),
    "merge: squash dropped": (
        "MERGE_ROUTES",
        lambda m: m.MERGE_ROUTES[:2] + m.MERGE_ROUTES[4:],
    ),
    "merge: no-review dropped": ("MERGE_ROUTES", lambda m: m.MERGE_ROUTES[:4]),
    "merge: 3g size tier not recognised": ("SIZE_TIER", lambda m: NEVER),
    "merge: law 3g citation not recognised": (
        "SIZE_TIER",
        lambda m: re.compile(r"\b15\b|size tier|\b2g\b", re.IGNORECASE),
    ),
    "merge: estate_merge line not exempt": ("ROUTE_OWNERS", None),
    "review: rules emptied": ("REVIEW_RULES", lambda m: ()),
    "review: aging rule dropped": ("REVIEW_RULES", lambda m: m.REVIEW_RULES[:3]),
    "prose: negation ignored": ("NEGATION", lambda m: NEVER),
    "prose: dates ignored": ("ISO_DATE", lambda m: NEVER),
    "prose: wrapped sentence loses its previous line": (
        "NEW_BLOCK",
        lambda m: re.compile(""),
    ),
    "history: archive paths scanned": ("HISTORY_SEGMENTS", lambda m: frozenset()),
    "history: history names scanned": ("HISTORY_NAMES", lambda m: ()),
    "tests: test files scanned": ("TEST_SEGMENTS", lambda m: frozenset()),
    "bypass: never reported": ("Audit.bypass", _noop),
    "tier: free merge flagged": (
        "AUTHORITY_VALUES",
        lambda m: frozenset({"gated", "human-only"}),
    ),
    "tier: missing never reported": ("TIER_FILES", lambda m: ()),
    "tier: staleness window ignored": ("DEFAULT_STALE_DAYS", lambda m: 10_000),
    "agents: missing never reported": ("Audit.agents", _noop),
    "human-todo: inbox reference ignored": ("INBOX_REF", lambda m: NEVER),
    "human-todo: expiry ignored": ("EXPIRY", lambda m: NEVER),
    "human-todo: owner inbox section ignored": ("INBOX_HEADING", lambda m: NEVER),
    "human-todo: never reported": ("OPEN_ITEM", lambda m: NEVER),
    "human-todo: declared path ignored": ("Audit.run", None),
}


LAWS = (
    "# Global laws\n\n## Laws\n\n"
    "1. **Proof before claims.** Run the thing that proves it.\n"
    "2. **Never merge with failing CI.** Investigate every failure.\n"
    "   Billing refusals are absent CI.\n"
    "3. **One real review.** Heads age three minutes.\n"
    "4. **Merge through `estate_merge.py`.** Each model has its rung.\n"
    "5. **Authority is declared.** T0 tombstone - T4 live wire.\n"
    "7. **The owner.** Surface the human-action file.\n"
    "8. **Every loop ends.** Park at about twice the budget.\n"
    "9. **Right model.**\n   - Opus 5.5 drives.\n"
    "10. **GitHub hygiene.** Oldest first.\n\n"
    "## Machine\n\nRead MACHINE.md.\n"
)


class ContractLockTests(unittest.TestCase):
    """The lock pins only the facts a repository relies on (owner decision 2026-12-18)."""

    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)

    def audit(self, repo, laws=LAWS):
        return conformance.audit(repo, as_of=AS_OF, use_git=False, contract_text=laws)

    def rules(self, report, prefix="contract"):
        return {
            (f["rule"], f["excerpt"])
            for f in report["findings"]
            if f["rule"].startswith(prefix)
        }

    def test_facts_are_blocks_and_ignore_whitespace(self):
        facts = conformance.contract_facts(LAWS)
        self.assertEqual(
            set(facts),
            {
                "law-2-ci",
                "law-3-review",
                "law-4-merge",
                "law-5-tier",
                "law-7-human-todo",
                "law-9-roster",
            },
        )
        moved = conformance.contract_facts(
            LAWS.replace("age three minutes", "age  three\n minutes")
        )
        self.assertEqual(moved, facts)
        edited = conformance.contract_facts(
            LAWS.replace("three minutes", "five minutes")
        )
        self.assertEqual({k for k in facts if facts[k] != edited[k]}, {"law-3-review"})
        roster = conformance.contract_facts(
            LAWS.replace("Opus 5.5 drives", "Opus 5.5 rests")
        )
        self.assertEqual({k for k in facts if facts[k] != roster[k]}, {"law-9-roster"})
        # law 2 ends where law 3 opens: its continuation line belongs to it
        tail = conformance.contract_facts(LAWS.replace("absent CI", "missing CI"))
        self.assertEqual({k for k in facts if facts[k] != tail[k]}, {"law-2-ci"})

    def test_a_stale_laws_file_lends_no_fact_another_laws_text(self):
        old = (
            "1. **Never merge with failing CI.** Investigate.\n"
            "2. **Review every PR.** Heads age three minutes.\n"
            "5. **Surface human actions.** Name the file.\n"
            "9. **Know the tier.** T0 tombstone - T4 live wire.\n"
            "10. **Merge tested work.** Each model has its rung.\n"
        )
        self.assertEqual(conformance.contract_facts(old), {})

    def test_lock_round_trip_and_drift(self):
        repo = make_repo(self.root / "r", CLEAN)
        first = self.audit(repo)
        relies = set(first["relies_on"])
        self.assertTrue(
            {"law-3-review", "law-4-merge", "law-5-tier", "law-9-roster"} <= relies
        )
        self.assertEqual({r for r, _ in self.rules(first)}, {"contract-lock-missing"})
        lock = conformance.make_lock(LAWS, relies, AS_OF)
        self.assertEqual(
            set(lock["facts"]), relies & set(conformance.contract_facts(LAWS))
        )
        (repo / conformance.LOCK_FILE).write_text(json.dumps(lock), encoding="utf-8")
        self.assertEqual(self.rules(self.audit(repo)), set())
        # a fact the repo does not rely on changing opens nothing
        self.assertEqual(
            self.rules(self.audit(repo, LAWS.replace("Every loop", "Each loop"))),
            set(),
        )
        drift = self.rules(
            self.audit(repo, LAWS.replace("three minutes", "five minutes"))
        )
        self.assertEqual(drift, {("contract-drift", "changed: law-3-review")})
        # a fact the repo newly relies on but the lock does not pin
        lock["facts"].pop("law-9-roster")
        (repo / conformance.LOCK_FILE).write_text(json.dumps(lock), encoding="utf-8")
        self.assertEqual(
            self.rules(self.audit(repo)),
            {("contract-drift", "relied on, not locked: law-9-roster")},
        )
        # a fact the contract no longer has cannot be locked, so it is never drift
        renamed = LAWS.replace("5. **Authority", "- **Authority")
        lock = conformance.make_lock(renamed, relies, AS_OF)
        (repo / conformance.LOCK_FILE).write_text(json.dumps(lock), encoding="utf-8")
        self.assertEqual(self.rules(self.audit(repo, renamed)), set())
        # without a contract the lock is only validated
        plain = conformance.audit(repo, as_of=AS_OF, use_git=False)
        self.assertEqual(self.rules(plain), set())

    def test_invalid_lock_and_cli(self):
        repo = make_repo(self.root / "r", CLEAN)
        good = conformance.make_lock(LAWS, {"law-9-roster"}, AS_OF)
        for text in (
            json.dumps({**good, "contract": []}),
            json.dumps({**good, "locked": {}}),
            "{",
            json.dumps({"schema": "x", "facts": {}}),
            json.dumps(
                {"schema": conformance.LOCK_SCHEMA, "facts": {"law-9-roster": 1}}
            ),
        ):
            (repo / conformance.LOCK_FILE).write_text(text, encoding="utf-8")
            self.assertEqual(
                {r for r, _ in self.rules(self.audit(repo))},
                {"contract-lock-invalid"},
                text,
            )
        laws = self.root / "laws.md"
        laws.write_text(LAWS, encoding="utf-8")
        (repo / conformance.LOCK_FILE).unlink()
        out = io.StringIO()
        with contextlib.redirect_stdout(out), contextlib.redirect_stderr(io.StringIO()):
            code = conformance.main(
                [
                    str(repo),
                    "--contract",
                    str(laws),
                    "--print-lock",
                    "--as-of",
                    AS_OF.isoformat(),
                    "--no-git",
                ]
            )
        self.assertEqual(code, 0)
        printed = json.loads(out.getvalue())
        self.assertEqual(printed["schema"], conformance.LOCK_SCHEMA)
        self.assertEqual(printed["locked"], AS_OF.isoformat())
        with contextlib.redirect_stdout(io.StringIO()), contextlib.redirect_stderr(
            io.StringIO()
        ):
            self.assertEqual(
                conformance.main([str(repo), "--print-lock", "--no-git"]), 2
            )
            readme = self.root / "README.md"
            readme.write_text("# Not the laws\n", encoding="utf-8")
            self.assertEqual(
                conformance.main(
                    [str(repo), "--contract", str(readme), "--print-lock"]
                ),
                2,
            )

    def test_frozen_repositories_are_out_of_the_sweep(self):
        # a live declaration beside a stale frozen one binds (law 5: the strictest wins)
        for legacy, frozen in (
            ({"tier": 0}, False),
            ({"tier": 2, "status": []}, False),
            ({"tier": False}, False),
        ):
            files = dict(DRIFTED)
            files[".claude/tier.json"] = json.dumps(legacy)
            report = conformance.audit(
                make_repo(self.root / f"live{len(json.dumps(legacy))}", files),
                as_of=AS_OF,
                use_git=False,
            )
            self.assertEqual(report["frozen"], frozen, legacy)
            self.assertTrue(report["findings"], legacy)
        for declared in ({"tier": 0}, {"tier": 2, "status": "frozen"}):
            files = dict(DRIFTED)
            files[".agent-harness/tier.json"] = json.dumps(declared)
            report = conformance.audit(
                make_repo(self.root / str(len(declared)), files),
                as_of=AS_OF,
                use_git=False,
            )
            self.assertTrue(report["frozen"])
            self.assertEqual(report["findings"], [])


class ConformanceMutationTests(unittest.TestCase):
    """A rule without a fixture that fails when it is broken has no teeth."""

    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        base = Path(tmp.name)
        self.repos = [
            make_repo(base / "drifted", DRIFTED),
            make_repo(base / "clean", CLEAN),
            make_repo(base / "empty", {"README.md": "# none\n"}),
            make_repo(base / "declared", DECLARED),
        ]

    def observe(self):
        stale_days = conformance.DEFAULT_STALE_DAYS
        return [
            keyed(
                conformance.audit(
                    root, as_of=AS_OF, stale_days=stale_days, use_git=False
                )
            )
            for root in self.repos
        ]

    def patched(self, name, make):
        if (
            name == "ROUTE_OWNERS"
        ):  # exempt nothing, so the estate_merge description line is a route
            return mock.patch.object(
                conformance.Audit,
                "_merge_routes",
                _unexempt(conformance.Audit._merge_routes),
            )
        if name == "Audit._models":
            return mock.patch.object(
                conformance.Audit,
                "_models",
                _comments_as_pins(conformance.Audit._models),
            )
        if name == "Audit._clause":
            return mock.patch.object(conformance.Audit, "_clause", _whole_line)
        if name == "Audit.run":
            return mock.patch.object(
                conformance.Audit, "run", _ignore_declared_todo(conformance.Audit.run)
            )
        if name.startswith("Audit."):
            return mock.patch.object(conformance.Audit, name.split(".", 1)[1], make)
        return mock.patch.object(conformance, name, make(conformance))

    def test_every_mutant_is_caught(self):
        baseline = self.observe()
        survivors = []
        for label, (name, make) in MUTANTS.items():
            with self.subTest(mutant=label), self.patched(name, make):
                if self.observe() == baseline:
                    survivors.append(label)
        self.assertEqual(survivors, [], "these planted defects pass every fixture")


def _unexempt(original):
    def merge_routes(self, rel, number, line, kind):
        return original(
            self, rel, number, line.replace("estate_merge", "estate-tool"), kind
        )

    return merge_routes


def _ignore_declared_todo(original):
    def run(self, files):
        tier = self.tier
        self.tier = (
            lambda: {k: v for k, v in (tier() or {}).items() if k != "human_todo"}
            or None
        )
        return original(self, files)

    return run


def _whole_line(self, line, start, end, wrapped, ends=None):
    return f"{self.context} {line}"


def _comments_as_pins(original):
    def models(self, rel, number, line, kind, structured):
        if structured and line.lstrip().startswith("#"):
            line = line.lstrip().lstrip("#")  # the comment marker no longer shields it
        return original(self, rel, number, line, kind, structured)

    return models


def _bom_blind(original):
    def read_text(path):
        text = original(path)
        if text is not None and path.read_bytes().startswith(b"\xef\xbb\xbf"):
            return "\ufeff" + text
        return text

    return read_text


if __name__ == "__main__":
    unittest.main()
