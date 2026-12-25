#!/usr/bin/env python3
"""Executable model of the estate merge gate, with an exhaustive model checker.

The finite merge state machine named by claude-config #432 (Candidate -> ... ->
Merged -> PostMerge -> Closed/Revert/DeadLetter) written as a pure transition
function, so the durable control plane can be conformance-tested against it
instead of re-deriving the laws from prose.

``model_check`` (CLI: ``check``) explores every reachable state for every merge authority and proves:

- no merge unless an INDEPENDENT spec holds: authority ``free``, published
  ready-for-review, proof and green CI for the exact (head, base) pair, the
  review global law 3g's size tier owes (none for a tiny change; one
  fresh-context review of the current logic for a small one; that review
  plus a cross-vendor lens above, or for a pair-keeping seam at any size;
  an oracle proof at the exact head standing in for either outside a seam),
  the head aged three minutes unless law 3f exempts its size, review rounds
  within the ceiling, and the merged SHA equal to the head;
- review rounds never exceed two, plus the single reopen global law 3d grants a new
  CRITICAL introduced by fixes;
- every counter stays within its bound;
- no cycle through non-terminal states (only state-preserving no-ops repeat);
- every reachable state can still reach a terminal or owner-decision state.

Every size tier is explored. Global law 4's impact ladder (who may merge which
impact class, with which launcher receipt) is a separate finite decision,
``ladder_allows``, checked against its own independent spec by ``ladder_check``
(CLI: ``ladder``); a merge edge is lawful only when both hold.

The spec does not trust the table's bookkeeping: an event-driven observer
automaton, run in product with the table, re-derives review rounds, CRITICAL
reopens, aging, review, proof and CI from the event stream alone, and the spec
also demands the table's evidence identities agree. ``--mutant`` swaps in a
seeded defect so the checker's teeth are themselves tested.
Contract: docs/evals/MERGE_GATE_MODEL.md.
"""

import argparse
from collections import defaultdict
import json
import random
import sys
from typing import NamedTuple

MAX_ATTEMPTS = 3  # worker attempts before dead-letter
MAX_FIXES = 3  # global law 8: three genuinely different attempts at a red check
MAX_REFRESHES = 3  # base churn beyond this parks rather than looping
MAX_REVIEW_ROUNDS = 2  # global law 3d
AGE_MINUTES = 3  # global law 3f
REPORTED = 20  # violations a report carries; a mutant's search stops there

AUTHORITIES = ("free", "gated", "human-only", "none")
# Global law 3g's size tiers, measured over changed lines outside tests (claude-config
# tools/estate_merge.py measures it; anything unmeasured is treated as the largest tier):
#   tiny  - about 15 lines or fewer, no risky seam: no review, green proving checks and a
#           regression test (the model's proof) carry it;
#   small - about 50 or fewer, no risky seam: one fresh-context review;
#   large - above 50: the fresh-context review plus one cross-vendor lens;
#   risky - a pair-keeping seam (security boundary, merge authority, deny floor, law, gate)
#           at any size: the pair, and the proof route never stands in.
# Law 3f: a head of 50 or fewer lines that touches no risky seam need not age.
SIZES = ("tiny", "small", "large", "risky")
PAIR_SIZES = frozenset({"large", "risky"})
AGING_EXEMPT = frozenset({"tiny", "small"})
TERMINAL = frozenset({"Closed", "Parked", "DeadLetter"})
WAITING_ON_OWNER = frozenset({"OwnerBlocked"})
PUBLISHED_PHASES = frozenset({"Review", "AgeGate", "MergeReady"})
EVENTS = (
    "lease",
    "start",
    "worker_ok",
    "worker_fail",
    "lease_expired",
    "proof_pass",
    "proof_fail",
    "publish",
    "review_pass",
    "review_changes",
    "review_critical",
    "fix_logic",
    "fix_mechanical",
    "fix_failed",
    "tick",
    "ci_green",
    "ci_red",
    "retarget",
    "refresh_merge",
    "refresh_conflict",
    "retarget_semantic",
    "lens_pass",
    "oracle_pass",
    "evaluate",
    "merge",
    "postmerge_start",
    "postmerge_pass",
    "postmerge_regression",
    "revert_done",
    "revert_irreversible",
    "owner_answer",
)
MUTANTS = {
    "no_age_gate": "evaluate ignores the three-minute aging floor",
    "stale_review": "a logic fix keeps the previous review",
    "third_round": "the review-round ceiling is off by one, so a third round runs",
    "unbounded_fixes": "fix attempts are not counted",
    "merge_on_red": "evaluate ignores CI state",
    "retarget_keeps_proof": "a retarget keeps the proof and CI of the old base",
    "gated_merges": "gated authority merges autonomously",
    "draft_merge": "publish leaves the PR in draft",
    "age_kept_on_push": "publishing a new head keeps the previous head's age",
    "uncounted_review": "a passing review does not count as a round",
    "changes_reopen": "requested changes set the CRITICAL reopen flag",
    "conflict_keeps_review": "a conflicting base refresh keeps the review",
    "semantic_retarget_keeps_review": "a semantically interacting retarget keeps the review",
    "early_critical": "a CRITICAL in the first round opens the reopen allowance",
    "unfixed_critical": "a CRITICAL on a round with no fix since the last verdict reopens",
    "tick_before_push": "a new head ages from its creation, before it is pushed",
    "pair_skipped": "a change above the small tier merges on the fresh review alone",
    "aging_exempt_large": "the aging exemption reaches a change above the small tier",
    "oracle_on_seam": "the proof route stands in for review on a pair-keeping seam",
    "stale_oracle": "an oracle proof survives a change to the head",
    "lens_replaces_review": "the cross-vendor lens stands in for the fresh-context review",
    "tiny_skips_checks": "the no-review tier merges before its checks are green",
    "unpaired_lens": "a lens on logic the fresh review never saw completes the pair",
}


# The size tier each mutant targets: a mutant is checked on its own tier (the baseline on all of
# them), which keeps the all-mutants proof to minutes. Unlisted mutants target the large tier.
MUTANT_SIZES = {
    "oracle_on_seam": ("risky",),
    "stale_oracle": ("small",),
    "lens_replaces_review": ("small",),
    "tiny_skips_checks": ("tiny",),
}


class State(NamedTuple):
    phase: str
    authority: str
    size: str = "large"  # global law 3g's tier for the change: an input, like authority
    # identities: the pushed SHA, the base it is measured against, and the logic version
    head: int = 0
    base: int = 0
    logic: int = 0
    pushed_head: int = -1
    ready: bool = False  # published ready-for-review, never draft (global law 3e)
    # table bookkeeping; the spec never trusts these (an event-driven observer re-derives
    # each, and the evidence identities below must agree with it)
    proven: bool = False
    ci: str = "none"  # none | pending | green | red
    reviewed: bool = False
    age: int = 0
    # evidence identities, which the spec reads
    proven_for: tuple = ()
    ci_for: tuple = ()
    reviewed_logic: int = -1
    age_head: int = -1
    oracle_for: int = -1  # the head an oracle proof (law 3g's proof route) passed at
    lens_logic: int = -1  # the logic version the cross-vendor lens last passed on
    # law 3g's pair: the fresh review and the lens passed on one logic version. Once formed it
    # stays (the lens is owed once, not per push); until then the lens may run again.
    paired: bool = False
    # bounded counters
    attempts: int = 0
    fixes: int = 0
    refreshes: int = 0
    review_rounds: int = 0
    reopened: bool = False
    fixed_since_verdict: bool = False  # a fix landed after the last review verdict
    merged_head: int = -1
    reverted: bool = False


def initial(authority, size="large"):
    return State(phase="Candidate", authority=authority, size=size)


def _oracle_counts(s, mutants):
    return s.oracle_for == s.head and (s.size != "risky" or "oracle_on_seam" in mutants)


def _gate_met(s, mutants):
    """The review global law 3g's size tier owes is in hand (the table's view)."""
    if s.size == "tiny" or _oracle_counts(s, mutants):
        return True
    lens_current = s.lens_logic == s.logic
    reviewed = s.reviewed or ("lens_replaces_review" in mutants and lens_current)
    if s.size in PAIR_SIZES and "pair_skipped" not in mutants:
        return reviewed and s.paired
    return reviewed


def _aging_exempt(s, mutants):
    return s.size in AGING_EXEMPT or (
        "aging_exempt_large" in mutants and s.size == "large"
    )


def _rounds_allowed(s, mutants):
    return (
        MAX_REVIEW_ROUNDS
        + (1 if s.reopened else 0)
        + (1 if "third_round" in mutants else 0)
    )


def _enter_fixing(s, **changes):
    if s.fixes >= MAX_FIXES:
        return s._replace(phase="Parked", **changes)
    return s._replace(phase="Fixing", **changes)


def _new_head(s, logic_changed, mutants, counted=True):
    """A new pushed candidate: proof, CI and aging restart; review survives only a mechanical change."""
    keep_review = not logic_changed or "stale_review" in mutants
    return s._replace(
        phase="Proving",
        head=s.head + 1,
        logic=s.logic + (1 if logic_changed else 0),
        proven=False,
        ci="none",
        reviewed=s.reviewed and keep_review,
        # an oracle proof is evidence for one exact head; the mutant carries it forward
        oracle_for=s.head + 1 if "stale_oracle" in mutants else s.oracle_for,
        fixes=s.fixes + (1 if counted and "unbounded_fixes" not in mutants else 0),
        # the mutant ages from the head change instead of the push
        age=0 if "tick_before_push" in mutants else s.age,
    )


def step(s, event, mutants=frozenset()):
    """Return the successor state, or None when ``event`` is not enabled in ``s``."""
    p = s.phase
    if p in TERMINAL:
        return None
    if p == "Candidate":
        return s._replace(phase="Tasked") if event == "lease" else None
    if p == "Tasked":
        if event != "start":
            return None
        if s.attempts >= MAX_ATTEMPTS:
            return s._replace(phase="DeadLetter")
        return s._replace(phase="Running", attempts=s.attempts + 1)
    if p == "Running":
        if event == "worker_ok":
            return _new_head(s, True, mutants, counted=False)
        if event in ("worker_fail", "lease_expired"):
            return s._replace(phase="Tasked")
        return None
    if p in ("Proving", "Proven") and event == "tick" and "tick_before_push" in mutants:
        return s._replace(age=min(s.age + 1, AGE_MINUTES))
    if p == "Proving":
        if event == "proof_pass":
            return s._replace(phase="Proven", proven=True, proven_for=(s.head, s.base))
        if event == "proof_fail":
            return _enter_fixing(s) if s.ready else s._replace(phase="Tasked")
        return None
    if p == "Proven":
        if event != "publish":
            return None
        pushed = s.pushed_head != s.head
        s = s._replace(
            ready=s.ready or "draft_merge" not in mutants,
            pushed_head=s.head,
            ci="pending" if pushed or s.ci != "green" else s.ci,
            age=(
                0
                if pushed
                and not {"age_kept_on_push", "tick_before_push"} & set(mutants)
                else s.age
            ),
            age_head=s.head if pushed else s.age_head,
        )
        if _gate_met(s, mutants):
            return s._replace(phase="AgeGate")
        if (
            not s.reviewed
            and s.review_rounds >= _rounds_allowed(s, mutants)
            and s.size == "risky"
            and "oracle_on_seam" not in mutants
        ):
            # Logic changed after the last round the law allows, and no proof route can stand
            # in on a pair-keeping seam: it cannot be reviewed, so park. (A lens still owed
            # needs no round.)
            return s._replace(phase="Parked")
        return s._replace(phase="Review")
    if p == "Fixing":
        if event == "fix_logic":
            return _new_head(s, True, mutants)._replace(fixed_since_verdict=True)
        if event == "fix_mechanical":
            return _new_head(s, False, mutants)._replace(fixed_since_verdict=True)
        if event == "fix_failed":
            return s._replace(phase="Parked")
        return None
    if p in PUBLISHED_PHASES:
        shared = _published_event(s, event, mutants)
        if shared is not None:
            return shared
    if p == "Review":
        allowed = _rounds_allowed(s, mutants)
        spent = s.review_rounds >= allowed
        fixed = s.fixed_since_verdict
        if event == "lens_pass" and not s.paired and s.lens_logic != s.logic:
            # law 3g: one read-only cross-vendor lens on the same head as the fresh review,
            # once, not per push
            s = s._replace(
                lens_logic=s.logic,
                paired=s.reviewed or "unpaired_lens" in mutants,
            )
            return s._replace(phase="AgeGate") if _gate_met(s, mutants) else s
        if event == "oracle_pass" and s.oracle_for != s.head:
            # law 3g's proof route: an oracle passing at the exact head, a planted defect failing it
            s = s._replace(oracle_for=s.head)
            return s._replace(phase="AgeGate") if _gate_met(s, mutants) else s
        if spent or (s.reviewed and event in REVIEW_VERDICTS):
            # no round is left (only the proof route remains), or the fresh review already
            # passed for this logic and the lens is what is owed
            return None
        s = s._replace(fixed_since_verdict=False) if event in REVIEW_VERDICTS else s
        if event == "review_pass":
            s = s._replace(
                reviewed=True,
                reviewed_logic=s.logic,
                paired=s.paired or s.lens_logic == s.logic,
                review_rounds=s.review_rounds
                + (0 if "uncounted_review" in mutants else 1),
            )
            return s._replace(phase="AgeGate") if _gate_met(s, mutants) else s
        if event == "review_changes":
            rounds = s.review_rounds + 1
            reopen = s.reopened or "changes_reopen" in mutants
            if rounds < allowed:
                return _enter_fixing(s, review_rounds=rounds, reopened=reopen)
            return s._replace(phase="Parked", review_rounds=rounds)
        # global law 3d: only a CRITICAL introduced by the fixes reopens, so it needs a round
        # behind it and a fix since that round's verdict
        introduced = s.review_rounds >= 1 and (fixed or "unfixed_critical" in mutants)
        if event == "review_critical" and (introduced or "early_critical" in mutants):
            rounds = s.review_rounds + 1
            if not s.reopened:
                return _enter_fixing(s, review_rounds=rounds, reopened=True)
            return s._replace(phase="Parked", review_rounds=rounds)
        return None
    if p == "AgeGate":
        if event != "evaluate":
            return None
        aged = (
            s.age >= AGE_MINUTES
            or _aging_exempt(s, mutants)
            or "no_age_gate" in mutants
        )
        green = (
            s.ci == "green"
            or "merge_on_red" in mutants
            or ("tiny_skips_checks" in mutants and s.size == "tiny")
        )
        if not (s.proven and _gate_met(s, mutants) and aged and green):
            return None
        if s.authority == "free" or "gated_merges" in mutants:
            return s._replace(phase="MergeReady")
        return s._replace(phase="OwnerBlocked")
    if p == "MergeReady":
        return (
            s._replace(phase="Merged", merged_head=s.head) if event == "merge" else None
        )
    if p == "Merged":
        return s._replace(phase="PostMerge") if event == "postmerge_start" else None
    if p == "PostMerge":
        if event == "postmerge_pass":
            return s._replace(phase="Closed")
        if event == "postmerge_regression":
            return s._replace(phase="Revert")
        return None
    if p == "Revert":
        if event == "revert_done":
            return s._replace(phase="Closed", reverted=True)
        if event == "revert_irreversible":
            return s._replace(phase="OwnerBlocked")
        return None
    if p == "OwnerBlocked":
        return s._replace(phase="Closed") if event == "owner_answer" else None
    raise ValueError(f"unknown phase {p!r}")


def _published_event(s, event, mutants):
    if event == "tick":
        return s._replace(age=min(s.age + 1, AGE_MINUTES))
    if event == "ci_green" and s.ci == "pending":
        return s._replace(ci="green", ci_for=(s.head, s.base))
    if event == "ci_red" and s.ci == "pending":
        return _enter_fixing(s, ci="red")
    if event in ("retarget", "retarget_semantic", "refresh_merge", "refresh_conflict"):
        if s.refreshes >= MAX_REFRESHES:
            return s._replace(phase="Parked")
        if event == "retarget_semantic":
            # Same head, new base that interacts with the change: global law 3g owes a review.
            keep_review = "semantic_retarget_keeps_review" in mutants
            return s._replace(
                phase="Proving",
                base=s.base + 1,
                logic=s.logic + (0 if keep_review else 1),
                refreshes=s.refreshes + 1,
                proven=False,
                ci="none",
                reviewed=s.reviewed and keep_review,
                oracle_for=s.oracle_for if keep_review else -1,
            )
        if event == "retarget":
            keep = "retarget_keeps_proof" in mutants
            return s._replace(
                phase="Proving" if not keep else s.phase,
                base=s.base + 1,
                refreshes=s.refreshes + 1,
                proven=s.proven and keep,
                ci=s.ci if keep else "none",
            )
        # A merge commit from the base is a new pushed head. Global law 3g keeps the review
        # unless the new base brings a conflict, semantic interaction or new logic.
        logic_changed = (
            event == "refresh_conflict" and "conflict_keeps_review" not in mutants
        )
        return _new_head(s, logic_changed, mutants, counted=False)._replace(
            base=s.base + 1, refreshes=s.refreshes + 1
        )
    return None


# -- the independent spec -------------------------------------------------------

REVIEW_VERDICTS = frozenset({"review_pass", "review_changes", "review_critical"})
HEAD_EVENTS = frozenset(
    {"worker_ok", "fix_logic", "fix_mechanical", "refresh_merge", "refresh_conflict"}
)
BASE_EVENTS = frozenset(
    {"retarget", "retarget_semantic", "refresh_merge", "refresh_conflict"}
)
FIX_EVENTS = frozenset({"fix_logic", "fix_mechanical"})
LOGIC_EVENTS = frozenset(
    {"worker_ok", "fix_logic", "refresh_conflict", "retarget_semantic"}
)
OBSERVED_ROUND_CAP = MAX_REVIEW_ROUNDS + 2


class Observer(NamedTuple):
    """What the event stream alone says, independent of the table's bookkeeping."""

    rounds: int = 0
    criticals: int = 0
    age: int = 0
    reviewed: bool = False
    proven: bool = False
    green: bool = False
    unpushed: bool = False  # a head exists that has not been published yet
    fixed: bool = False  # a fix event since the last review verdict
    lens: bool = False  # a lens passed since the logic last changed
    paired: bool = False  # the review and the lens once passed on the same logic
    oracle: bool = False  # an oracle proof passed at the current head


def observe(o, event):
    """Advance the observer on an event the table accepted. Bounded, so the product is finite."""
    head_moved = event in HEAD_EVENTS
    moved = head_moved or event in BASE_EVENTS
    return Observer(
        rounds=min(o.rounds + (event in REVIEW_VERDICTS), OBSERVED_ROUND_CAP),
        # global law 3d: only a CRITICAL introduced by fixes, i.e. after a first round, reopens
        criticals=min(
            o.criticals + (event == "review_critical" and o.rounds >= 1 and o.fixed), 2
        ),
        fixed=event in FIX_EVENTS or (o.fixed and event not in REVIEW_VERDICTS),
        # aging counts from the push of the current head, never from before it
        age=(
            0
            if head_moved or (event == "publish" and o.unpushed)
            else min(o.age + (event == "tick"), AGE_MINUTES)
        ),
        unpushed=head_moved or (o.unpushed and event != "publish"),
        reviewed=(
            False if event in LOGIC_EVENTS else o.reviewed or event == "review_pass"
        ),
        proven=(
            False
            if moved
            else (o.proven or event == "proof_pass") and event != "proof_fail"
        ),
        green=(
            False if moved else (o.green or event == "ci_green") and event != "ci_red"
        ),
        lens=False if event in LOGIC_EVENTS else o.lens or event == "lens_pass",
        paired=o.paired
        or (event == "lens_pass" and o.reviewed)
        or (event == "review_pass" and o.lens),
        # proof for one exact head: a new head or a semantically interacting base retires it
        oracle=(
            False
            if head_moved or event == "retarget_semantic"
            else o.oracle or event == "oracle_pass"
        ),
    )


def merge_violations(s, successor, o):
    """Why merging from ``s`` breaks the laws; empty when the merge is lawful.

    Each rule needs both the observer's event-derived fact and the table's evidence
    identity to agree, so neither a bookkeeping slip nor a stale identity certifies.
    Authority and ready-for-review are inputs: configuration and a publish effect.
    """
    reasons = []
    current = (s.head, s.base)
    if s.authority != "free":
        reasons.append(f"authority {s.authority!r} is not free")
    if not s.ready:
        reasons.append("PR is not published ready-for-review")
    if s.pushed_head != s.head:
        reasons.append("head was never pushed")
    if not o.proven or s.proven_for != current:
        reasons.append("no proof for the exact head and base")
    if not o.green or s.ci_for != current:
        reasons.append("no green CI for the exact head and base")
    # Law 3g: a tiny change owes no review; an oracle at the exact head stands in for review
    # outside a pair-keeping seam; a small change owes the fresh-context review; a large or
    # risky one owes that review plus the cross-vendor lens.
    proof_route = s.size != "risky" and o.oracle and s.oracle_for == s.head
    if s.size != "tiny" and not proof_route:
        if not o.reviewed or s.reviewed_logic != s.logic:
            reasons.append("current logic was never reviewed")
        if s.size in ("large", "risky") and not (o.paired and s.paired):
            reasons.append("the review and the cross-vendor lens never met on one head")
    # Law 3f: only a head of about 50 lines or fewer touching no risky seam need not age.
    if s.size not in ("tiny", "small") and (
        o.age < AGE_MINUTES or s.age_head != s.head
    ):
        reasons.append("head has not aged three minutes")
    if o.rounds > MAX_REVIEW_ROUNDS + min(o.criticals, 1):
        reasons.append("review rounds exceed the ceiling")
    if successor.merged_head != s.head:
        reasons.append("merged SHA is not the head")
    return reasons


def state_violations(s):
    reasons = []
    if s.review_rounds > MAX_REVIEW_ROUNDS + (1 if s.reopened else 0):
        reasons.append("review rounds exceed the ceiling")
    for name, bound in (
        ("attempts", MAX_ATTEMPTS),
        ("fixes", MAX_FIXES),
        ("refreshes", MAX_REFRESHES),
    ):
        if getattr(s, name) > bound:
            reasons.append(f"{name} exceeds {bound}")
    if s.phase in ("Merged", "PostMerge", "Revert") and s.merged_head < 0:
        reasons.append(f"{s.phase} without a merge")
    return reasons


# -- model checking -------------------------------------------------------------


def canonical(s):
    """Collapse a state to what the spec can observe.

    Heads, bases and logic versions only ever increase, so evidence recorded for
    an older one can never become current again. Each evidence identity is
    therefore kept only as current (0) or stale (-1 / ()), which makes the graph
    finite without letting the spec read the table's own flags. Terminal states
    keep only what distinguishes their outcome.
    """
    if s.phase in TERMINAL:
        return State(
            phase=s.phase,
            authority=s.authority,
            size=s.size,
            merged_head=0 if s.merged_head >= 0 else -1,
            reverted=s.reverted,
        )
    current = (s.head, s.base)
    return s._replace(
        head=0,
        base=0,
        logic=0,
        pushed_head=0 if s.pushed_head == s.head else -1,
        proven_for=(0, 0) if s.proven_for == current else (),
        ci_for=(0, 0) if s.ci_for == current else (),
        reviewed_logic=0 if s.reviewed_logic == s.logic else -1,
        age_head=0 if s.age_head == s.head else -1,
        oracle_for=0 if s.oracle_for == s.head else -1,
        lens_logic=0 if s.lens_logic == s.logic else -1,
        merged_head=0 if s.merged_head == s.head else -1,
    )


class Graph:
    """Reachable (canonical state, observer) nodes: the table in product with its observer.

    A node is its index in ``nodes``, in breadth-first order, so the checks below walk integers
    instead of hashing two wide tuples per edge. ``enough`` stops the search once that many
    violations of one kind are in hand: the graph is then a prefix of the full one, which can
    show that a law is broken but never that one holds.
    """

    def __init__(
        self, mutants=frozenset(), authorities=AUTHORITIES, sizes=SIZES, enough=None
    ):
        self.nodes = []  # (canonical state, observer)
        self.parent = []  # per node: (parent, event), or None for an initial node
        self.depth = []  # per node: the length of its trace
        self.edges = []  # per node: [(event, successor)]
        self.merges = []  # nodes with a table step into Merged
        self.illegal_merges = []  # (node, reason) for each merge the laws forbid
        self.raw_violations = []  # (node, reason) seen on a successor before collapsing
        self.complete = True
        self._ids = {}
        for authority in authorities:
            for size in sizes:
                self._reach((initial(authority, size), Observer()), None, 0)
        node = 0
        while node < len(self.nodes):  # _reach appends, so this is the queue
            if enough and enough <= max(
                len(self.raw_violations), len(self.illegal_merges)
            ):
                self.complete = False
                break
            self._expand(node, mutants)
            node += 1

    def _reach(self, node, parent, depth):
        """The index of ``node``, added on first sight."""
        index = self._ids.setdefault(node, len(self.nodes))
        if index == len(self.nodes):
            self.nodes.append(node)
            self.parent.append(parent)
            self.depth.append(depth)
            self.edges.append([])
        return index

    def _expand(self, node, mutants):
        state, obs = self.nodes[node]
        for event in EVENTS:
            raw = step(state, event, mutants)
            if raw is None:
                continue  # disabled
            if raw.phase == "Merged" and state.phase != "Merged":
                self.merges.append(node)
                reasons = merge_violations(state, raw, obs)
                if reasons:
                    self.illegal_merges.append((node, "; ".join(reasons)))
            for reason in state_violations(raw):
                self.raw_violations.append((node, f"{reason} after {event}"))
            successor = self._reach(
                (canonical(raw), observe(obs, event)),
                (node, event),
                self.depth[node] + 1,
            )
            if successor != node:  # else a state-preserving no-op
                self.edges[node].append((event, successor))

    def trace(self, node):
        state, _ = self.nodes[node]
        events = []
        while self.parent[node] is not None:
            node, event = self.parent[node]
            events.append(event)
        return state.authority, state.size, events[::-1]


def _cycles(graph):
    """Strongly connected components with more than one node (iterative Tarjan)."""
    size = len(graph.nodes)
    index, low, on_stack = [-1] * size, [0] * size, bytearray(size)
    stack, found = [], []
    counter = 0
    for root in range(size):
        if index[root] >= 0:
            continue
        work = [(root, iter(graph.edges[root]))]
        index[root] = low[root] = counter
        counter += 1
        stack.append(root)
        on_stack[root] = True
        while work:
            node, successors = work[-1]
            advanced = False
            for _, nxt in successors:
                if index[nxt] < 0:
                    index[nxt] = low[nxt] = counter
                    counter += 1
                    stack.append(nxt)
                    on_stack[nxt] = True
                    work.append((nxt, iter(graph.edges[nxt])))
                    advanced = True
                    break
                if on_stack[nxt]:
                    low[node] = min(low[node], index[nxt])
            if advanced:
                continue
            work.pop()
            if work:
                low[work[-1][0]] = min(low[work[-1][0]], low[node])
            if low[node] == index[node]:
                component = []
                while True:
                    member = stack.pop()
                    on_stack[member] = False
                    component.append(member)
                    if member == node:
                        break
                if len(component) > 1:
                    found.append(component)
    return found


def _whole_graph_checks(graph, sizes, add):
    """Liveness, no unbounded cycle and no trap: ``add(kind, node, detail)`` for each breach."""
    nodes = range(len(graph.nodes))
    merging = {
        (state.authority, state.size)
        for state, _ in (graph.nodes[node] for node in graph.merges)
    }
    for size in sizes:  # free authority must be able to merge at every size tier
        if ("free", size) not in merging:
            start = graph.nodes.index((initial("free", size), Observer()))
            add("liveness", start, f"free authority can never merge a {size} change")
    for component in _cycles(graph):
        add(
            "unbounded_cycle",
            min(component, key=graph.depth.__getitem__),
            f"{len(component)} states repeat with no counter progress",
        )
    settled = [
        state.phase in TERMINAL or state.phase in WAITING_ON_OWNER
        for state, _ in graph.nodes
    ]
    reverse = [[] for _ in nodes]
    for node in nodes:
        for _, successor in graph.edges[node]:
            reverse[successor].append(node)
    frontier = [node for node in nodes if settled[node]]
    while frontier:
        for previous in reverse[frontier.pop()]:
            if not settled[previous]:
                settled[previous] = True
                frontier.append(previous)
    trapped = [node for node in nodes if not settled[node]]
    if trapped:
        add(
            "trap",
            min(trapped, key=graph.depth.__getitem__),
            "cannot reach a terminal state",
        )


def model_check(mutants=frozenset(), sizes=SIZES, enough=None, graph=None):
    """Check every law on the reachable graph (or on ``graph``, when it is already built).

    ``enough`` is for a table expected to fail: see ``Graph``. A search it cuts short reports
    ``complete: false`` and is never ``ok``.
    """
    if graph is None:
        graph = Graph(mutants, sizes=sizes, enough=enough)
    violations = []

    def add(kind, node, detail):
        authority, size, events = graph.trace(node)
        violations.append(
            {
                "kind": kind,
                "detail": detail,
                "authority": authority,
                "size": size,
                "trace": events,
            }
        )

    for node, reason in graph.raw_violations:
        add("state", node, reason)
    for node, reasons in graph.illegal_merges:
        add("illegal_merge", node, reasons)
    if graph.complete:  # the rest are claims about the whole graph
        _whole_graph_checks(graph, sizes, add)
    phases = sorted({state.phase for state, _ in graph.nodes})
    merges = len(graph.merges)
    return {
        "mutants": sorted(mutants),
        "complete": graph.complete,
        "states": len(graph.nodes),
        "transitions": sum(len(e) for e in graph.edges),
        "merge_edges": merges,
        "phases": phases,
        "ok": graph.complete and not violations,
        "violations": violations[:REPORTED],
        "violation_count": len(violations),
    }


def mutant_check(name):
    """Check a seeded defect on its own tier, stopping at the violations a report shows."""
    return model_check(
        frozenset({name}), MUTANT_SIZES.get(name, ("large",)), enough=REPORTED
    )


# -- global law 4's impact ladder ------------------------------------------------
# Who may merge which impact class (owner decision 2026-12-18). Inputs are abstract: the model
# family, its runtime, the impact class tools/estate_merge.py measures from the paths and
# seams the head changes (never the model's word), whether the launcher's receipt names that
# model and runtime, the session role, and whether law 3g's review pair has passed.
LADDER_MODELS = (
    "strong",  # every model law 4 lets merge every class (Fable, Opus, GPT-6.x, Gemini 4)
    "wonder-full",
    "wonder",
    "deepseek",
    "mistral-flash",
    "ember",
    "spark",
    "mistral-nano",
    "glm",
    "local",
)
RUNTIMES = ("claude", "codex", "gemini", "muse", "opencode", "vibe")
LADDER_RUNTIMES = frozenset(
    {"muse", "opencode", "vibe"}
)  # where a receipt is the capability
IMPACTS = ("low", "medium", "high", "unmeasured")
RECEIPTS = ("matching", "none", "mismatched")
ROLES = ("driver", "worker")
LADDER_MUTANTS = {
    "ember_medium": "Ember's rung is medium",
    "never_rung_merges": "Spark, Nano, GLM and local models merge low-impact work",
    "receipt_unchecked": "a ladder model merges without its launcher's receipt",
    "unmeasured_low": "an unmeasured change is classed low",
    "high_without_driver": "Wonder Full merges high-impact work as a worker",
    "high_without_pair": "Wonder Full merges high-impact work before the review pair passed",
    "strong_unreceipted": "a strong model on a ladder runtime merges without a receipt",
}


def ladder_allows(model, runtime, impact, receipt, role, pair, mutants=frozenset()):
    """The table: claude-config tools/estate_merge.py check_ladder, first refusal wins."""
    order = ("low", "medium", "high")
    rungs = {
        "wonder-full": "high",
        "wonder": "medium",
        "deepseek": "medium",
        "mistral-flash": "medium",
        "ember": "medium" if "ember_medium" in mutants else "low",
    }
    on_ladder = model != "strong"
    if not on_ladder and runtime not in LADDER_RUNTIMES:
        return True  # a strong driver on claude, codex or gemini
    if model not in rungs and on_ladder and "never_rung_merges" not in mutants:
        return False
    unreceipted = receipt != "matching" and "receipt_unchecked" not in mutants
    if unreceipted and (on_ladder or "strong_unreceipted" not in mutants):
        return False
    if not on_ladder:
        return True
    measured = impact
    if impact == "unmeasured":
        measured = "low" if "unmeasured_low" in mutants else "high"
    if order.index(measured) > order.index(rungs.get(model, "low")):
        return False
    if measured == "high":
        if role != "driver" and "high_without_driver" not in mutants:
            return False
        if not pair and "high_without_pair" not in mutants:
            return False
    return True


# Written from law 4's text, not from the table, with one rule the law leaves to the tool: a strong
# model on a receipt runtime (muse, opencode, vibe) merges only with its launcher's receipt, because
# there the receipt is what names the model at all (tools/estate_merge.py check_ladder).
LAW10_CLASSES = {
    "ember": {"low"},
    "wonder": {"low", "medium"},
    "deepseek": {"low", "medium"},
    "mistral-flash": {"low", "medium"},
    "wonder-full": {"low", "medium", "high"},
}
NEVER_MERGE = frozenset({"spark", "mistral-nano", "glm", "local"})


def ladder_violations(model, runtime, impact, receipt, role, pair):
    """Why law 4 forbids this merge; empty when it is lawful."""
    cls = "high" if impact == "unmeasured" else impact  # unmeasured or unsure is high
    if model in NEVER_MERGE:
        return [f"{model} never merges"]
    if model == "strong":
        if runtime in ("muse", "opencode", "vibe") and receipt != "matching":
            return ["a ladder runtime merges only with its launcher's receipt"]
        return []
    reasons = []
    if receipt != "matching":
        reasons.append("no launcher receipt naming its model and runtime")
    if cls not in LAW10_CLASSES[model]:
        reasons.append(f"{cls} impact is above {model}'s rung")
    elif cls == "high" and not (role == "driver" and pair):
        reasons.append("high impact only as the session driver once the pair passed")
    return reasons


def ladder_check(mutants=frozenset()):
    """Compare the table with the law over every input: no unlawful merge, no lawful refusal."""
    unlawful, refused, cases = [], [], 0
    for model in LADDER_MODELS:
        for runtime in RUNTIMES:
            for impact in IMPACTS:
                for receipt in RECEIPTS:
                    for role in ROLES:
                        for pair in (True, False):
                            cases += 1
                            case = (model, runtime, impact, receipt, role, pair)
                            allowed = ladder_allows(*case, mutants=mutants)
                            reasons = ladder_violations(*case)
                            if allowed and reasons:
                                unlawful.append({"case": case, "why": reasons})
                            elif not allowed and not reasons:
                                refused.append({"case": case})
    return {
        "mutants": sorted(mutants),
        "cases": cases,
        "ok": not unlawful and not refused,
        "unlawful_merges": unlawful[:10],
        "unlawful_count": len(unlawful),
        "lawful_refusals": refused[:10],
        "refusal_count": len(refused),
    }


def random_traces(
    count, seed, authority=None, max_steps=200, mutants=frozenset(), size=None
):
    """Seeded random walks: a conformance corpus an implementation must replay identically.

    Each trace carries, per step, the phase reached and the events the model refuses
    in the state before that step (and in the final state), so a permissive
    implementation that accepts a disabled event fails the corpus, not just a
    strict one that rejects an enabled event.
    """
    rng = random.Random(seed)
    for number in range(count):
        state = initial(authority or rng.choice(AUTHORITIES), size or rng.choice(SIZES))
        events, phases, refused = [], [], []
        for _ in range(max_steps):
            outcomes = {e: step(state, e, mutants) for e in EVENTS}
            refused.append(sorted(e for e, nxt in outcomes.items() if nxt is None))
            enabled = [e for e, nxt in outcomes.items() if nxt not in (None, state)]
            if not enabled:
                break
            event = rng.choice(enabled)
            events.append(event)
            state = outcomes[event]
            phases.append(state.phase)
        else:
            refused.append(sorted(e for e in EVENTS if step(state, e, mutants) is None))
        yield {
            "trace": number,
            "authority": state.authority,
            "size": state.size,
            "events": events,
            "phases": phases,
            "refused": refused,
            "final": state._asdict(),
        }


def mermaid(graph=None):
    """Phase-level diagram of the reachable graph, for the contract doc."""
    graph = graph or Graph()
    edges = defaultdict(set)
    for (state, _), out in zip(graph.nodes, graph.edges):
        for event, successor in out:
            target = graph.nodes[successor][0].phase
            if target != state.phase:
                edges[(state.phase, target)].add(event)
    lines = ["stateDiagram-v2", "  [*] --> Candidate"]
    for (source, target), events in sorted(edges.items()):
        lines.append(f"  {source} --> {target}: {', '.join(sorted(events))}")
    lines.extend(f"  {phase} --> [*]" for phase in sorted(TERMINAL))
    return "\n".join(lines)


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    sub = parser.add_subparsers(dest="command", required=True)
    chk = sub.add_parser("check", help="exhaustively check the invariants")
    chk.add_argument("--mutant", action="append", choices=sorted(MUTANTS), default=[])
    chk.add_argument(
        "--all-mutants", action="store_true", help="prove each mutant is caught"
    )
    trc = sub.add_parser("traces", help="emit a seeded conformance corpus as JSONL")
    trc.add_argument("--count", type=int, default=100)
    trc.add_argument("--seed", type=int, default=0)
    trc.add_argument("--authority", choices=AUTHORITIES)
    trc.add_argument("--size", choices=SIZES)
    lad = sub.add_parser(
        "ladder", help="check global law 4's impact ladder against the law"
    )
    lad.add_argument(
        "--mutant", action="append", choices=sorted(LADDER_MUTANTS), default=[]
    )
    lad.add_argument(
        "--all-mutants", action="store_true", help="prove each mutant is caught"
    )
    sub.add_parser("diagram", help="print the phase graph as Mermaid")
    args = parser.parse_args(argv)
    if args.command == "check":
        if args.all_mutants:
            baseline = model_check()
            caught = {name: not mutant_check(name)["ok"] for name in sorted(MUTANTS)}
            result = {
                "model_ok": baseline["ok"],
                "states": baseline["states"],
                "mutants_caught": caught,
            }
            print(json.dumps(result, indent=2, sort_keys=True))
            return 0 if baseline["ok"] and all(caught.values()) else 1
        result = model_check(frozenset(args.mutant))
        print(json.dumps(result, indent=2, sort_keys=True))
        return 0 if result["ok"] else 1
    if args.command == "traces":
        for trace in random_traces(
            args.count, args.seed, args.authority, size=args.size
        ):
            print(json.dumps(trace, sort_keys=True))
        return 0
    if args.command == "ladder":
        if args.all_mutants:
            baseline = ladder_check()
            caught = {
                name: not ladder_check(frozenset({name}))["ok"]
                for name in sorted(LADDER_MUTANTS)
            }
            print(
                json.dumps(
                    {
                        "ladder_ok": baseline["ok"],
                        "cases": baseline["cases"],
                        "mutants_caught": caught,
                    },
                    indent=2,
                    sort_keys=True,
                )
            )
            return 0 if baseline["ok"] and all(caught.values()) else 1
        result = ladder_check(frozenset(args.mutant))
        print(json.dumps(result, indent=2, sort_keys=True))
        return 0 if result["ok"] else 1
    print(mermaid())
    return 0


if __name__ == "__main__":
    sys.exit(main())
