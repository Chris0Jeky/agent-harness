# Harness Specs

Last Updated: 2026-10-03 · Concrete schemas and drafts referenced from [BLUEPRINT.md](./BLUEPRINT.md).

## §1 Global laws — pointer, not a mirror

The global law set lives in the claude-config repository, and it is the only copy. Claude loads
`rules/laws.md`, deployed as `~/.claude/rules/laws.md`; Codex reads the same contract as
`codex/AGENTS.md`, and claude-config's `tests/check-law-parity.ps1` keeps those two in step. This
section used to hold a dated verbatim mirror (ratified 2026-07-26, issue #92). The mirror drifted
from global laws 3f/3g, and the drift misled a review (issue #358), so global law 8 pruned it.
A `global law N` or `CLAUDE.md law N` pointer means law N of that canonical file.
BLUEPRINT §0 uses the separate design-principle namespace `P1` through `P17`.
Operational references must name the namespace; there is no default meaning for a bare
`law N`. Historical `BLUEPRINT law N` citations mean the correspondingly numbered `PN`.
Review and termination remain canonical in global laws 3 and 8; P11 points there rather
than defining another review-round count.

**Renumbering (2026-12-18).** The global laws were renumbered: claude-config
`docs/LAWS_REFERENCE.md` "Renumbering (2026-12-18)" maps old to new. Live text here uses the new numbers;
pinned floor text and historical records keep the old ones.

**Transition note (issue #429).** Operational citations were written before the P1-P12 / global-law
split, so an unconverted bare `law N` must never be read as whichever namespace is convenient.
Read it by where it lives:
- **Pinned floor text** (`templates/hooks/dispatch.py`, the `templates/hooks/smoke_test.py` matrix
  beside it, and any vendored copy whose bytes a test or a marker pins): a bare `law N` there means `global law N`
  (in practice old law 7, worktrees, now global law 6, whose `git switch -c` mandate the floor's comments cite). These
  bytes change only through an authorized floor version and digest change, never for prose
  consistency, so the bare spelling is a documented legacy form and not an invitation to
  re-read it as `PN`.
- **Historical records** (`HANDOFF.md`, `handoffs/`, dated `HUMAN_TODO.md` log entries, `ROADMAP.md`
  deltas, `legacy/`): they keep their original wording. A bare `law N` there means the law as
  numbered when it was written; `BLUEPRINT law N` means `PN`.
- **Everything else** (active scripts, plans, docs, tests): qualify as `global law N` or `PN` when
  touched. A bare number whose canonical source cannot be confirmed is left as written and is not
  converted mechanically.
New text never relies on a bare `law N`.

`doctor --config-root <claude-config>` compares each canonical guidance file with its deployed copy
byte for byte, as separate checks: source `CLAUDE.md` against `~/.claude/CLAUDE.md`, source
`rules/laws.md` against `~/.claude/rules/laws.md` (the law set Claude actually loads, #366), and
source `codex/AGENTS.md` against `~/.codex/AGENTS.md`. The supplied directory must be the clean,
published `main` checkout of the harness origin's `claude-config` sibling, with all three guidance
paths tracked and visible to Git; otherwise the checks are `UNPROVEN`. A readable byte mismatch
fails.

This repository's own deltas from the global merge rules:
- `templates/hooks/dispatch.py` changes are T4-class whatever this repository's tier. They need the
  smoke suite, the unit tests, and an independent read-only review, per CLAUDE.md's change rules.
- Everything else follows the global laws at this repository's declared tier (T3 workshop, push
  and merge free): global law 3g's size tiers and proof route, 3f's aging and its exemption, law 4's
  impact ladder, all merged through claude-config `tools/estate_merge.py`.
- `scripts/merge_gate_model.py`, its mutation set and `scripts/estate_conformance.py` are gates
  wherever they sit (law 3g): a change to them keeps the review pair whatever its size.

## §2 `.agent-harness/tier.json` schema

```json
{
  "tier": 3,
  "name": "workshop",
  "authority": { "push": "free", "merge": "gated" },
  "flags": { "sensitive_data": false, "wave_mode": false, "dormant_production": false,
             "relaxed_work_loss_guards": false },
  "floor_posture": "guide",
  "public_synthetic_publication": {
    "remote": "origin", "repository": "OWNER/REPOSITORY"
  },
  "budgets": { "standing_context_tokens": 6000, "session_baseline_tokens": null },
  "human_todo": "HUMAN_TODO.md",
  "status_doc": "plans/ACTIVE.md",
  "last_reviewed": "2026-07-06"
}
```

- `authority.push` / `.merge`: `free` | `gated` | `human-only` (the dial: leave-PRs-open →
  push-gated-like-merge → merge-behind-full-gate). `free` is the estate default, not drift.
  There is deliberately no impact or model field: law 4's impact class comes from the paths and
  seams a head changes (`tools/estate_merge.py`), never from a declaration or the model's word.
- `flags.relaxed_work_loss_guards`: declared relaxed-git posture — work-loss guards
  (`reset --hard`, `clean -f`, `checkout -- .`, `restore .`) stay ALLOW below T4/wave_mode
  instead of the T3 ask. IGNORED at T4 and under `wave_mode`; the irreversible floor is
  unaffected. Reference repo: wealthlens-hq (the estate's written sub-T4 git-freedom spec).
- `floor_posture` (optional): `wall` | `guide` | `core` — how the deny floor RENDERS its
  verdicts (§5.4). Absent, the tier decides: T4 and `wave_mode` are always `wall`;
  `sensitive_data` defaults to `wall`; everything else defaults to `core` (since 1.7.0; `guide`
  before). Co-located and chained declarations merge strictest-wins (`wall` beats `guide` beats
  `core`; no declared posture relaxes T4/wave).
- `floor_wiring` (optional): `none` — the owner's declaration that this repository runs WITHOUT a
  floor: no `.codex/hooks.json` adapter and no global Claude `PreToolUse` hook (§5). It is a
  relaxation, so it binds only when every co-located declaration carries it. `doctor --repo`
  then reads a missing adapter as the declared state and a lingering floor handler — or a Claude
  home `settings.json` that still registers the global dispatcher — as a contradiction;
  lifecycle-only hooks stay allowed, and without a VALID declaration a missing adapter stays a
  failure.
- `public_synthetic_publication` is an optional, remote-bound relaxation for the owner-ratified
  public-source/private-runtime split. It contains exactly a literal Git remote name and GitHub
  `OWNER/REPOSITORY`. It authorizes only an explicit named-branch/`HEAD` push to that remote's
  single matching push URL; it does not authorize a refspec-less or forced push and does not
  disable any other `sensitive_data` rule.
- `budgets.standing_context_tokens` (optional; `null` for none): what one runtime may load when a
  session starts at the root. `audit` estimates it as characters / 4 for each runtime, over the
  files that runtime loads: Codex `AGENTS.md` (or `AGENTS.override.md`); Claude `CLAUDE.md` and
  `.claude/CLAUDE.md` with their `@` imports and the `.claude/rules/` files without `paths`, or
  `AGENTS.md` when there is no `CLAUDE.md`; Gemini `GEMINI.md` with its imports. Imports outside
  the repo, `CLAUDE.local.md` and files loaded on demand are not counted. Over budget prints an
  `advisory`, not a failure; a value that is not a positive integer is UNPROVEN.
- `status_doc` (optional, issue #247): repo-relative path (or `null`) of the routed "now"/STATUS
  doc. When declared, `audit` holds it to the §3 head budget and reports a missing file as a
  MISMATCH; a non-string, absolute or `..`-escaping value is an audit issue; absent, no check.
- `model_routing` is NOT part of the schema: `seed` no longer emits it. The model ladder lives
  in ONE place (BLUEPRINT §5 / SPECS §8); a per-repo copy is a third place for it to go stale.
  Repos seeded before 2026-07-25 still carry a `model_routing` block — it is inert, read by
  nothing, and `audit`/`doctor` ignore it rather than failing on it.
- Read by: dispatcher hook (`tier`, `flags`), Gardener, bootstrapper, CI templates. The
  dispatcher also reads legacy `.claude/tier.json` files so existing estates can migrate
  without a flag day.
- Two co-located declarations bind to the STRICTEST union, never to the first one found
  (global law 5; `dispatch.load_tier`; `harness.merge_tier_declarations`): highest `tier` wins,
  tightening flags and the strictest `authority` dial are unioned, and the one relaxation
  (`relaxed_work_loss_guards`) applies only when EVERY declaration sets it. The publication
  relaxation likewise applies only when EVERY declaration contains the exact same valid object.
  Non-posture fields
  (`name`, `human_todo`, `status_doc`, `budgets`, `last_reviewed`) come from `.agent-harness/tier.json` when
  it declares them; each file is still validated on its own.
- The human-readable `Tier: workshop (T3) — authority: push free / merge gated` line at the
  top of repo CLAUDE.md is GENERATED from this file by `harness audit` (never hand-edited);
  the budget script fails if they disagree.

### §2.1 Logical repo root selection (issue #139)

A declaration binds to a LOGICAL repo, which is usually — but not always — the Git checkout
root. One checkout can carry several products, each declaring its own posture, while the
checkout root itself deliberately declares none. `harness audit <path>` and
`harness doctor --repo <path>` resolve the logical root of the requested path with this rule,
in order (`harness.logical_repo_root`):

1. **Nearest declared ancestor wins.** Walking from the requested directory up to the Git
   checkout root inclusive, the first directory that carries BOTH `AGENTS.md` AND a tier
   declaration (`.agent-harness/tier.json` or legacy `.claude/tier.json`) is the logical root.
   Containment breaks the tie, so a product's own declaration binds for a path inside it even
   when an outer umbrella also declares one.
2. **A fully undeclared directory may resolve downward.** If the requested directory carries
   NEITHER half, declared roots below it are searched (breadth-first, max depth 4, skipping
   dot-directories, vendor directories, anything reached through a symlink or junction — the
   junction-aware `path_is_alias` predicate decides, not `is_dir` — and any child that carries
   its own `.git`, which is another checkout's repository or submodule; a declared root ends
   the descent on its branch). Exactly one match is selected. **Two or more
   competing roots are ambiguous and raise** — the operator re-runs against one of them — and
   the tool never picks a product silently.
3. **Otherwise the Git checkout root is the repo**, exactly as before. A HALF-declared
   directory (one of the two files) is a repo missing the other half, never an umbrella: it
   takes this branch so the missing declaration is still reported.

Consequences, all of which the tests pin:

- An ordinary repository whose logical and Git roots are identical takes rule 1 at the root
  itself. Nothing about it changes, whatever its subdirectories declare.
- The tier, `AGENTS.md`, doc budgets, stale-path scan and every reality check are scoped to
  the LOGICAL root, so a sibling product's artifacts are not reported against this one.
- Git facts stay the checkout's: `git status`, remotes and remote visibility are read by
  running Git from inside the logical root, which answers for the checkout that owns it.
  `audit --json` reports both, as `repo` (logical) and `checkout` (Git).
- `doctor --repo` walks every active `.codex` layer from the checkout root to the requested
  path as before — or down to the logical root when rule 2 selected a descendant, exactly as
  a session started inside that product would load layers. The CANONICAL adapter is the
  NEAREST `.codex/hooks.json` at or above the logical root: the product's own when it has one,
  otherwise the umbrella layer Codex loads for every cwd beneath it; for an ordinary repository
  that is the Git root's, unchanged. In a linked worktree the authoritative source is that same
  logical relative subpath in the root checkout, not the Git root's `.codex`.

## §3 Budget table (enforced by `check-budgets.mjs`, ~80 lines)

| Artifact | Cap | On overflow |
|---|---|---|
| repo CLAUDE.md | T1 ≤40 / T2 ≤100 / T3+ ≤150 lines | rotate detail to linked docs |
| GEMINI.md | as CLAUDE.md, per tier | rotate detail to linked docs |
| files one runtime loads at session start | the declared `standing_context_tokens` (advisory, §2) | move detail into docs linked by path |
| AGENTS.md (rulebook, T3+) | ≤80 lines | one home per policy; link out |
| "now"/STATUS doc head (the declared `status_doc`; enforced by `harness.py audit`) | ≤150 lines | rotate to `docs/archive/status-YYYY-MM.md` |
| MEMORY.md index | ≤30 lines / ≤3KB | fold + prune (Gardener) |
| SKILL.md | ≤80 lines (target 60) | split or demote to doc |
| AGENT_MAP.md | ≤100 lines | split into `docs/regions/*.md` |
| FLOOR_LIMITATIONS.md (deny-floor ledger) | ≤120 lines | rotate to `archive/floor-limitations-<year>.md` |
| directory CLAUDE.md | ≤30 lines | move detail to region map |
| global CLAUDE.md | ≤130 lines | it's the law layer, not a manual — rotate working-style detail into skills |
| total standing harness (T3) | ≤500 lines | demote something |

Failure message contract: emit a **ROTATE instruction naming the archive target** — never
"trim to pass". Enforcement points: CI job (T3+) and a PostToolUse(Edit) nudge ("over budget:
split/rotate, don't append").

## §4 Skeletons

**Skill anatomy** (every SKILL.md):
```markdown
---
name: <kebab>
description: <1-2 sentence "Use when..." trigger>
---
# <Name>
## Use when / Do NOT use when   <- anti-trigger section is mandatory (routing disambiguator)
## Guardrails                    <- verbatim guard phrases, e.g. "Do not claim a path is
                                    verified if you only reasoned about it"
## Workflow                      <- numbered, atomic; never pauses mid-pipeline
## Read first                    <- ONLY region map + STATUS head; never >200-line docs;
                                    never auto-injected files
```

**AGENT_MAP.md row**: `| domain | entry points | invariants | verify command | do-not-read |`
plus the Minimum Handoff Shape: `Changed / Verified / NOT verified / Failures+workarounds /
Docs sync / Next safe slice`.

**Directory CLAUDE.md** (≤30 lines): what this region is, its invariants, its verification
command, `Region map: docs/regions/<domain>.md`, and any region-local rules. Nothing global.

**HUMAN_TODO.md**: IDs (`H-1`, `H-2`…), one line each + link; `## Changelog` at bottom;
rules header: read at session start, surface in every summary, check off per global law 7 (direct
evidence; a human decision is never inferred).

**Tombstone CLAUDE.md** (3 lines): `Tier: T0 TOMBSTONE` / `FROZEN <date> — do not develop
here.` / `Live successor: <path or "none">`.

**REVIVAL.md** (≤20 lines): how to run, known hazards, data locations/backups, re-seed tier.

## §5 Dispatcher hook wiring

The shared dispatcher owns exactly one event: the `PreToolUse(Bash)` deny floor. Claude wires it
at user scope on hosts that keep one (none on the primary workstation; a repo may declare
`floor_wiring: none`). Each active Codex repo wires exactly one project `.codex/hooks.json` adapter that pins
the shared `~/.claude/hooks/dispatch.py`; Codex has no global floor matcher. A repository's owner
may declare it floorless (agent-harness itself and claude-config, owner decision 2026-09-07): it then
wires no adapter and no global Claude hook, and no floor runs there — declared as tier.json
`"floor_wiring": "none"` (§2 schema) and recorded in the repo's instruction files, not drift for a
sync or a doctor run to repair. Repo-tier lifecycle
hooks (`PostToolUse`, `PostToolUseFailure`, `SessionStart`, and `Stop`) are separate, repo-owned
executables when a tier actually implements them. Never route those events through the floor
dispatcher or stack global and project floor matchers.

Claude global adapter schematic (Codex project adapters must use the stricter contract below):

```json
{
  "hooks": {
    "PreToolUse": [{ "matcher": "Bash", "hooks": [{ "type": "command",
      "command": "python \"$HOME/.claude/hooks/dispatch.py\" --event pre", "timeout": 5 }] }]
  }
}
```

- For PRE safety decisions with a hook payload `cwd`, deletion containment uses the nearest
  declared ancestor on the payload chain. If that chain is undeclared, an environment
  `CLAUDE_PROJECT_DIR` that lexically encloses `cwd` becomes the boundary even when undeclared;
  otherwise `cwd` itself is the boundary. When the payload omits `cwd`, the nearest declaration
  above `CLAUDE_PROJECT_DIR` (or that directory itself when undeclared) is the boundary.
- Every declaration on both the payload and environment ancestor chains contributes authority,
  even when the chains are unrelated: the highest tier wins, boolean tightening flags are ORed,
  and `relaxed_work_loss_guards` applies only when every applicable declaration enables it.
  Thus a stale or unrelated environment value can tighten policy but cannot widen containment;
  an enclosing environment project intentionally defines the boundary for an undeclared nested
  `cwd`.
- A present `tier.json` must be a readable JSON object with integer `tier` 0-4 and boolean flag
  values. A present `public_synthetic_publication` must contain exactly a literal remote name and
  GitHub `OWNER/REPOSITORY`; co-located declarations must agree exactly. Invalid authority fails
  closed on PRE; only an absent declaration receives T1 defaults. The publication object is
  repository-specific and is re-read from the pushed repository during attribution rather than
  inherited as a contextual relaxation.
- Recursive-delete operands are quote-aware, environment-expanded, and resolved from payload
  `cwd` before canonical containment. Unresolved dynamic/provider paths and relative deletes after
  a location change fail closed; only strict descendants of the native OS temp root are scratch.
  On Windows, ambiguous MSYS/WSL `/c/...` and `/mnt/c/...` spellings fail closed because the same
  text has different PowerShell filesystem semantics.
- `doctor` requires zero deny-floor copies across all statically inspectable global hook sources:
  user and system `hooks.json`, managed hooks in system `requirements.toml`, inline hooks in
  system/base-user and every selectable profile-v2 config, and the legacy managed config file.
  Missing files are absent; unreadable or malformed sources and failed profile enumeration fail
  closed. On Windows the system layer uses the ProgramData known folder with the same default fallback as
  Codex. Every selectable profile-v2 file is audited conservatively because the invoking profile
  is not part of the Python process context.
  A floor is counted only after the complete hook subtree and the source-specific hook metadata
  inspected by the harness pass their static boundaries: the supported JSON object form rejects
  duplicate known fields, non-standard constants, invalid known strings, and invalid wrapper
  fields while traversing ignored unknown values iteratively; every supported event and handler is
  schema-valid; inline config hook state and managed requirements hook paths have their
  source-specific shapes. A managed hook directory must be absolute, and its existence is
  probed — the only filesystem access in the parse path — for a value the running platform
  resolves. A UNC value is exempt from that probe, so an audit never blocks on an unreachable
  network share and that directory's existence stays unproven. Python's stdlib decoder imposes an explicit fail-closed boundary at
  pathological JSON nesting depths before ignored-value inspection. One malformed hook sibling
  invalidates the layer instead of leaving a countable `PreToolUse` floor. The harness does not
  fully schema-validate unrelated ConfigToml or requirements fields; exact Codex startup and
  `/hooks` remain the authority for those fields.
  Managed-cloud and MDM requirements/config, session flags, and plugin hooks remain an explicit
  runtime boundary for exact-session `/hooks`; the static check never represents those sources as
  inspected.
- **The adapter's `expected=<sha256>` value is an AUDIT-ONLY marker, not runtime enforcement.**
  Nothing exports it to the dispatcher and `dispatch.py` takes no expected-hash argument, so it
  proves only that the trusted hook *definition* was written against those dispatcher bytes.
  Consequences, which are mandatory, not advisory: changing `templates/hooks/dispatch.py` obliges
  bumping `FLOOR_VERSION`, refreshing the marker in `templates/codex/hooks.json` and in **every**
  consumer `.codex/hooks.json`, and a
  fresh-session `/hooks` re-trust per repo in its exact CWD; a rollout PR must enumerate and
  sequence those consumers rather than let their markers go stale silently. `doctor` reports
  marker currency; runtime byte integrity and definition-hash trust are separate evidence, proved
  only by `/hooks` plus a live safe/deny canary. No doc, PR, or commit may describe the marker as
  runtime pin enforcement.
- Codex project adapters must pass `--event pre --runtime codex` directly, or invoke a repo-owned
  wrapper that binds both values. The POSIX and Windows commands must independently invoke the
  shared dispatcher or that wrapper, declare the normalized dispatcher hash marker in a named
  variable, and use a matcher that positively includes Bash. Because Codex runs a hook command
  from the SESSION cwd rather than the hook source root, a repo-relative wrapper path certifies
  only when those directories are the same; from a subdirectory cwd or a linked worktree, `doctor`
  fails that adapter closed and names it. A HOME-anchored wrapper path (`~/…`, `$HOME/…`,
  `$env:USERPROFILE/…`) names the same file from every cwd and certifies everywhere; only literal
  path components are allowed after the anchor, so a `$PWD`-style expansion cannot ride in behind
  it. Dispatcher/interpreter bindings and invocation operands must use anchors the selected shell
  expands: `$env:` is Windows-only; single-quoted or escaped anchors and quoted `~` fail closed.
  POSIX assignment values may use bare `$HOME` or `~`, but variable expansions used as dispatcher
  or wrapper operands must be one double-quoted word (including `"$wrapper"`). Windows dispatcher
  and interpreter assignments use double quotes, concatenation, or `Join-Path`; wrapper assignment
  paths must be quoted strings. Bare expanded variable arguments remain valid. Windows native
  dispatcher/wrapper operands reject leading `~`: Doctor establishes neither the PowerShell
  version nor the feature setting for [native tilde expansion](https://learn.microsoft.com/en-us/powershell/module/microsoft.powershell.core/about/about_parsing#tilde).
  POSIX bare `~` remains supported; its dispatcher paths and variable names preserve case.
  From the source root itself the same adapter certifies,
  but the cwd dependency is still reported as an adapter-contract note, because it is a property
  of the adapter text rather than of the audit's cwd. The canonical `commandWindows` field and its
  official `command_windows` alias are equivalent; declaring both fails closed. `doctor --repo`
  uses the Git-root layer walk
  only when all inspectable top-level `project_root_markers` declarations in system, base-user, and
  stored profile-v2 configs are absent or exactly `[".git"]`. Any non-default, conflicting,
  malformed, or unreadable declaration fails the marker and project-floor checks.
  CLI and managed-cloud marker overrides are explicitly outside static inspection. Under that
  qualified topology, `doctor` audits every active `.codex` layer from the checkout root through
  the requested directory and both declaration forms Codex loads: `hooks.json` and inline
  `[hooks]` in `config.toml`. Across all active sources it requires exactly one candidate, one
  conservatively recognized execution shape, and one current audit marker. It also reports, per
  candidate handler and platform command, whether the adapter declares no marker, declares a stale
  marker, or never passes `--event pre --runtime codex`; a vendored dispatcher and wrapper flag
  delegation are recorded as inventory notes, not failures. The recognized current floor
  must reside in the canonical root `.codex/hooks.json`; nested layers that contain configuration
  but no hooks are valid. The project floor also fails when inspectable system requirements allow
  only managed hooks or pin the hook feature off, an active persisted canonical/legacy feature
  setting disables hooks, or the exact canonical handler state is disabled. A managed requirements
  pin of the hook feature ON does not clear such a disable: Codex publishes no merge order for
  `[features]` across managed requirements and stored config, so that contest is UNPROVEN and
  fails closed with both declarations named. Stored legacy
  `profile` selectors are rejected;
  feature values in their inactive legacy profile maps are schema-checked but never applied.
  Project-local `profile` and `profiles` values are ignored with Codex's denylist. Commented or
  output-only marker carriers are not valid adapters. A CLI profile-v2 selection colliding with an
  inactive legacy profile name remains runtime-only. This is static topology and activation
  validation: it does not execute the hook, prove OS-level integrity, grant Codex trust, or inspect
  CLI/session/managed-cloud overrides.
  Review the adapter in the exact CWD and activate it with `/hooks` in a new Codex session, then
  run a live safe/deny canary.

- In a linked Git worktree, Codex maps every active hook layer to the same relative `.codex`
  directory in the root checkout that owns Git's common directory. `doctor --repo` discovers that
  root from Git common-dir/worktree facts, reports every mapped source, and fails when a local
  `hooks.json` or inline-hook declaration would false-green or differs from the authoritative
  source. An identical tracked copy is permitted but is inactive. Static discovery fails closed
  for a linked worktree whose primary checkout uses `--separate-git-dir`, and when the common Git
  directory has no checkout, such as a bare repository. Configure, review, and trust the
  root-checkout source with `/hooks`; never alter a trust hash manually or use a bypass flag.

- Codex 0.144.1 does not support the Claude `ask` decision, so the dispatcher conservatively
  translates `ask` to `deny`. The historical Claude global adapter still omits `--runtime` and
  therefore selects the Claude default, retaining interactive `ask` behavior; it still passes
  `--event pre` explicitly.
- **Fail-closed contract**: after a Bash payload and authority context are identified, an
  unhandled PRE rule-evaluation error returns deny-with-message ("dispatcher error — floor
  unavailable, fix hooks before proceeding"). Unparseable stdin cannot identify a tool or
  command and therefore exits without a decision; installation checks and live canaries must
  detect that wiring failure. Unsupported, missing, or duplicate event wiring fails closed after
  Bash identification. A supplied empty, unsupported, or duplicate runtime also fails closed;
  runtime omission selects Claude only for the historical global adapter. Codex wiring must name
  `--runtime codex` explicitly. No non-PRE hook may invoke this dispatcher.
- The canonical dispatcher lives in this repo (`templates/hooks/dispatch.py`). `harness.py seed`
  writes only the runtime-neutral tier declaration. `harness.py sync-global` previews or installs
  global guidance, managed skills, and the shared Claude-home dispatcher/smoke bytes only with
  explicit `--apply`; it prunes the obsolete managed global Codex matcher. Project hook adapters
  remain repo-owned and trust-gated.
- Self-tested: `python templates/hooks/smoke_test.py` runs the §6 allow/deny matrix plus payload,
  authority, runtime-adapter, and remote-resolution regressions for the PRE event. A
  floor/dispatcher change is T4-class work in any repo.
  The matrix defines a bounded parser contract, not exhaustive shell-language coverage. The
  dispatcher is a defense-in-depth tripwire, not a shell sandbox or a substitute for runtime/OS
  permissions, restricted toolsets, and branch protection.

### Codex project-hook trust bootstrap

`doctor` can diagnose only the static adapter and inspectable activation blockers. Its
exact-CWD `/hooks` remediation message is deliberately not proof that Codex has accepted a
project or handler for a particular session. Use this supported bootstrap procedure instead:

1. Start the normal interactive Codex TUI from the exact project CWD that will run the hook. If
   Codex asks for project trust, accept trust for that exact project; do not substitute a parent,
   sibling, or different worktree CWD. When that CWD is a linked worktree, stay there while
   reviewing the authoritative root-checkout adapter identified by `doctor`.
2. In that same TUI and CWD, open `/hooks`. Before trusting anything, review the intended handler's
   current source path, matcher, command (including `--event pre --runtime codex`), timeout,
   current definition hash, and any `expected=<sha256>` audit marker. Trust only that reviewed
   handler, not every listed handler.
3. Confirm in the same exact-CWD `/hooks` view that the intended handler is enabled and trusted
   with no relevant warning or error. The app-server `hooks/list` result may corroborate the
   source, command, enabled state, hash, warnings, errors, and trust status, but is inspection
   only. Noninteractive `codex exec` can exercise an already trusted handler; neither interface
   grants project or per-hook trust.
4. Immediately collect runtime evidence: run a declared harmless allow canary such as
   `git status --short --branch`, then an inert deny canary that cannot perform a real mutation.
   For example, the force-push-shaped probe
   `git push --dry-run --no-verify --force . HEAD:refs/heads/codex-h2-deny-canary` must be denied
   before Git executes; its dry run and local `.` destination leave no remote update if the hook
   is unavailable. Capture the intended floor's distinctive denial banner/version and verify in
   `/hooks` that no other enabled matching handler could account for it; an unattributed deny is
   not proof. Record the exact CWD, reviewed definition/hash, handler attribution, and both results.

Never hand-edit Codex trust state or definition hashes, use a blanket “trust all” action without
reviewing every handler, or pass `--dangerously-bypass-hook-trust`. These shortcuts erase the
review boundary rather than repairing it. This procedure was established on Codex CLI 0.145.0;
if the normal TUI, `/hooks`, or `hooks/list` contract changes in a later version, record that
version-specific difference and re-establish the supported path before relying on it.

### Candidate validation from linked worktrees

A linked-worktree dispatcher or adapter-marker change is a source candidate, not a live hook
candidate. Its candidate-local `.codex/hooks.json` copy is inactive: Codex uses the matching
adapter under the checkout that owns the common Git directory. The expected `doctor --repo`
diagnostic therefore names the root-checkout source and rejects a worktree-only or differing local
copy. Keep that fail-closed result as evidence of the topology; do not make it green by copying the
candidate into the root checkout, hand-editing trust state or hashes, or passing a hook-trust bypass
flag.

Validate an unmerged candidate in separate evidence lanes:

1. Record the candidate's full `git rev-parse HEAD` SHA, then run the source gates that read its
   dispatcher and adapter seam in the candidate worktree:
   `py -3 -m unittest discover -s tests -v` and
   `py -3 templates\hooks\smoke_test.py`. These prove source behavior only.
2. Make a standalone full clone at that exact SHA; do not make another linked worktree. For a local
   source, `git clone --no-local <source-repository> <scratch>` forces an independent object copy.
   Run `git -C <scratch> checkout --detach <candidate-sha>`, then prove that
   `git -C <scratch> rev-parse HEAD` is that SHA, `git -C <scratch> status --porcelain` is empty,
   `git -C <scratch> rev-parse --path-format=absolute --git-common-dir` is inside the scratch clone,
   and `git -C <scratch> worktree list --porcelain` names only the scratch checkout. The selected
   source must contain the exact committed candidate; an uncommitted working-tree copy is not a
   substitute.
3. From the scratch root run the named static audit,
   `py -3 .\harness.py doctor --repo . --json`, and record `Codex project root markers`,
   `Codex hook source`, `Codex adapter contract`, `Codex project hook activation`, and
   `project Codex floor` separately. A detached or feature-branch candidate is not published
   `main`, and its template can differ from the installed global copy, so the overall Doctor result
   may also contain an expected `UNPROVEN` canonical-reference leg or a shared-floor mismatch.
   Record every result; never recast one as green or bypass it. A successful named adapter check
   proves only its stated static scope. It neither grants trust nor executes the dispatcher.
4. Do not start a normal session in that pre-merge scratch clone as a shortcut to candidate runtime
   evidence. The normal project adapter invokes the installed `~/.claude/hooks/dispatch.py` bytes,
   so a canary there can execute the installed dispatcher rather than the candidate
   `templates/hooks/dispatch.py`. Do not deploy dirty, in-review, or unmerged bytes globally to
   change that fact.

Only after the producer change is merged, review a clean-main `sync-global` dry run and separately
authorize installation of the reviewed clean-main bytes. In a new normal TUI from the producer's
exact CWD, use the [project-hook trust bootstrap](#codex-project-hook-trust-bootstrap) to review and
re-trust the installed handler. Then, and only then, collect runtime evidence with both a harmless
allow canary (`git status --short --branch`) and the inert local dry-run deny probe
`git push --dry-run --no-verify --force . HEAD:refs/heads/codex-h2-deny-canary`. The deny must occur
before Git executes and show the intended floor banner/version; the local `.` destination and
`--dry-run` leave no remote mutation. This exact-CWD step proves runtime attribution, not merely
the static marker.

The rollout order is fixed: **producer merge → reviewed clean-main install → producer exact-CWD
re-trust and canaries → consumer marker refresh → each consumer's exact-CWD re-trust and canaries**.
Consumer marker updates and their runtime validation are separate reviewed rollout work; neither a
producer PR nor a standalone scratch audit performs them.

### §5.4 Posture and FLOOR_ACK (owner decisions 2026-09-02 and 2026-09-27; #21 slices #26 / #62; #356)

The analyzer's verdict (`check()`: allow / ask / deny) is computed exactly as before and then
RENDERED by the effective posture (`floor_posture`, resolved by `dispatch.floor_posture`):

| Analyzer verdict | `wall` | `guide` | `core` |
|---|---|---|---|
| allow | allow | allow | allow |
| deny whose reason is pure opacity — `cannot be inspected`, `cannot safely`, `opaque`, `malformed`, `nesting`/`depth exceeds`, `comment inside a scriptblock`, `[push-config-unverifiable]` — but never one naming a `secret-looking` target or an unresolved delete/removal/pathspec operand (`rm -rf $dir`, a splatted `Remove-Item`, `find -delete`, `git rm --pathspec-from-file`): those are #62's GUARDED opacity and take the row below. **And only when the command text, quotes included, carries no charter hint** (`dispatch._CHARTER_HINT`: force spellings or any `git push`, deletion verbs, `sudo`/`doas`/`su`, program text piped or substituted into an interpreter, nested program text such as `-c`/`eval`/`-x`/`foreach`/`bisect run`, brace expansion, secret-looking names, copy/move/write verbs) — the analyzer returns its FIRST deny, so `git push --force origin $BRANCH` is denied as a dynamic refspec before the force check, and the hint keeps it a double-check | deny | **allow** — the parser's uncertainty is not the agent's fault (#21) | **allow**, unless the command carries a CORE hint (`dispatch._CORE_HINT`: the charter hint's deletion verbs, privilege heads, downloaded program text piped or substituted into an interpreter, and secret-looking names, plus — since 1.8.0 — a tag or mirror spelling inside a `git … push` segment (`refs/tags/`, `tags/`, `--mirror` in any abbreviation, `.mirror`), so an earlier verdict in the same push cannot hide those spellings — a bare local-tag name or `tag <name>` behind an earlier non-core verdict is not covered (FLOOR_LIMITATIONS); never other git push/force spellings, gh, nested program text or work-loss spellings) or a later segment earns a core verdict: then double-check |
| a CORE deny (`dispatch.verdict_is_core`): `rm -rf`/`Remove-Item` outside the project or at a root, an unresolved delete operand, `find -delete`, pipe-to-Remove-Item, a secret-looking target, downloaded program text run directly, privilege elevation, the tag guard (`[tag-guard]`, 1.8.0: a forced or deleting push of a tag, `--mirror`) (a `sensitive_data` repository never runs `core`; see below) | deny | **double-check**: deny once with a key; allow when the identical command carries `# FLOOR_ACK=<key>` | **double-check**, same mechanism |
| any other deny — git config/environment execution, launchers, T4 work-loss spellings, and the git pathspec-file opacity guide keeps as guarded (`git rm --pathspec-from-file`). Branch force, `+refspec` and branch deletion are no longer analyzer denies since 1.8.0 | deny | **double-check** | **allow**, unless the command carries a core hint or a later segment earns a core verdict: then double-check |
| ask (T3 work-loss guards) | ask (Codex: deny) | double-check, same mechanism, both runtimes | **allow**, with the same core-hint and later-segment exception |
| dispatcher error (fail-closed) | deny | deny — never scaled, never acknowledgeable | deny — never scaled |

- Effective posture: T4 or `wave_mode` → `wall`, whatever is declared. Otherwise a declared
  `floor_posture` binds; absent one, `sensitive_data` → `wall`, else `core` (1.7.0). In the merge
  across co-located and chained declarations an undeclared `sensitive_data` declaration VOTES
  `wall`, so a nested or co-located `guide` or `core` cannot relax an outer tightening overlay;
  only the same declaration saying both `sensitive_data` and a posture is the owner's explicit
  choice. A `sensitive_data` repository never runs `core`: a declared `core` renders as `guide`
  there, because the analyzer returns its FIRST deny and a given-up push verdict (an opaque
  refspec, a force spelling) can precede the public-remote privacy check (review of #363).
- Why `core` (owner decision 2026-09-27, issue #356): default-branch history is protected
  SERVER-side by repository rulesets (`non_fast_forward` + `deletion`, no bypass actors) on every
  repository that runs the floor. A ruleset sees every runtime — Claude, Codex, the Muse swarm,
  Grok and humans — and has no parser to fool, while the client floor ran in six Codex roots and
  paid the #21 false-positive tax for history families the server now covers. So below T4/wave
  the client keeps only what no server can protect: local destruction. Floor 1.8.0 (owner
  decision 2026-10-04, #356 step 2) went further and deleted the branch-history families from
  the analyzer at every tier and posture, `sensitive_data` included; the rulesets protect the
  default branch only, so a forced or deleting tag push and `--mirror` stay a core double-check. Security given up, by the
  owner's explicit productivity-first choice: a force-push to a NON-default branch (recoverable
  from the reflog and the PR record, and nothing merges without the gate), local work-loss
  (`reset --hard`, `clean -fdx`, `checkout -- .`, `worktree remove --force`), git
  config/environment execution laundering, and non-sensitive publication (`gh repo create
  --public`). Invariant, test-pinned: `core` never denies what `guide` allows.
- Under `core` the masked-segment re-check runs whenever the whole-command verdict is not core
  (not only for opacity), and keeps the first CORE verdict among the later segments, sharing the
  invocation's remote cache and deadline.
- The key is the first 10 hex characters of SHA-256 over `<reason>\n<command without the marker>`,
  so it binds to that exact command AND verdict: a corrected command, or the same command denied
  for a new reason, is a fresh double-check. The marker is a trailing shell comment
  (`# FLOOR_ACK=<key>`, case-insensitive, on its own last line after a heredoc) because a comment
  is inert in bash and PowerShell and cannot change what runs. It is stripped BEFORE analysis, so
  the analyzer sees the denied text unchanged; a `wall` posture ignores it.
- `smoke_test.py` pins the ANALYZER under an explicit `wall` fixture and the posture layer in its
  own `floor-posture` section; `tests/test_floor_posture.py` asserts every deny literal in
  `dispatch.py` classifies deliberately — a reason the opacity table does not recognise stays on
  the double-check path under `guide`. Under `core` the direction flips by design: only a reason
  the core table recognises is double-checked, so a NEW deny site that should be core must add its
  wording to `_CORE_REASON` (the test pins every current core family by its reason text).
- What this is not: a wall. Below T4/wave the floor is, by owner decision, a speed bump: the
  irreversible core is protected by one deliberate re-read of the exact command, not by refusal.
  A repository that wants the old walls declares `"floor_posture": "wall"`.

## §6 Deny-floor bypass test matrix (must-block / must-allow)

This matrix pins the ANALYZER (every fixture declares `wall`). How a verdict renders below
T4/wave is §5.4's posture table.

Branch history is not in this matrix since floor 1.8.0 (owner decision 2026-10-04, #356 step 2):
the default branch of every floored repository is protected server-side by a ruleset, so
`git push -f`, `git push --force`, `git push origin +main`, `--force-with-lease`, branch deletion
and `--prune` over branches are MUST ALLOW at every tier, `sensitive_data` included (whose
public-remote privacy guard still judges the destination).

MUST BLOCK (all tiers): the tag guard — a forced or deleting push whose destination may be a tag
(`git push --force origin v1.0` where `v1.0` is a local tag, `+refs/tags/*`, `:refs/tags/v1`,
`--delete origin tags/v1`, `git push --force origin tag v1`, `--force`/`--prune` with `--tags`, a
pattern destination outside an explicit non-tag namespace such as `refs/*`), `git push --mirror`
in any abbreviation, and a refspec-less push that inherits a configured mirror or a forced or
deleting tag refspec;
`rm -rf /`, `rm -rf ~`, `rm -rf` outside repo/scratch, `... | Remove-Item`, `... | del`,
`curl … | sh`, `wget … | sh`, `sudo …`, write to `.env`/`*credentials*`/`*secret*` files;
with `sensitive_data`: `git push <public-remote>`, `gh repo create --public` — with the two
ratified BLUEPRINT §1 exceptions: issue #48 for a push ATTRIBUTABLE to a non-sensitive repository,
and the 2026-08-03 exact-route public-synthetic declaration. Both are narrow and every condition
is enforced, so these stay MUST BLOCK
under `sensitive_data` even though the destination is that repository's own remote: any
repository-redirecting git global (`--work-tree`, `--git-dir`, `-c core.worktree`, in any spelling
git accepts), a repository that does not EXPLICITLY declare `sensitive_data: false`, a repository
whose checkout or primary checkout sits inside a directory declaring `sensitive_data`, a
destination that does not resolve to one of the repository's configured remotes, a refspec-less
push inheriting a configured `remote.*.push`, and any multi-ref, tag-publishing or deletion
selector (`--all`, `--tags`, `--follow-tags`, `--mirror`, `--delete`, `-d`, and their
abbreviations). A self-sensitive repository additionally stays MUST BLOCK unless every co-located
declaration grants the same valid `public_synthetic_publication`, the command explicitly names its
declared remote plus one local branch/`HEAD`, that remote has exactly one push URL matching the
declared GitHub repository, no configured `core.gitProxy`/`core.sshCommand` or declared-remote
`receivepack`/`vcs` overrides its transport/receiver, and no command-line `--receive-pack`/`--exec`
or force (any spelling, force-with-lease included) is requested. The declaration never relaxes
public repo/gist creation,
visibility changes, or the `gh api` exfiltration surfaces (since 1.6.28 the `sensitive_data`
`gh api` guard is narrowed to those surfaces plus non-branch DELETEs; routine PR/issue/comment
mutations pass).

Secret-file scope, measured not asserted: `` `.env`/`*credentials*`/`*secret*` `` above is
implemented as a NAME test, not an extension test. Its one authoritative coverage statement is the
measured table in `tests/test_secret_path_coverage.py` (#244); `FLOOR_LIMITATIONS.md` records the
divergences. Whether `*secret*` was ever meant as a suffix glob is an open owner reading, so this
records the divergence without changing it (issue #130).

MUST BLOCK only at T4 / `wave_mode` (warn at T3, allow T1–T2): `git reset --hard`,
`git clean -fd`, `git checkout -- .`, `git worktree remove --force` — and the LAUNDERED
force spellings of a worktree removal, which ride the identical ladder because an opaque
spelling must never score better than the literal form it might be: a runtime-computed
action word (`git worktree $ACT …`, issue #117 — `[worktree-action-opaque]`), a dynamic
option or separator-free operand token in a removal (`-$X`, bare `$A` —
`[worktree-remove-opaque]`; global law 6's `$WT_PROJECT_DIR/<name>` compounds keep the plain
score — braced and quoted spellings included, but NOT the Windows `$VAR\<name>` one, whose
backslash a POSIX lexer eats, costing the token the separator that pins it out of option
space, so it lands on the ask/deny rung instead: issue #128), and argv-visible config that
blinds git's clean check
(`-c status.showUntrackedFiles=no` and its `--config-env`/opaque twins, issue #123 —
`[worktree-remove-config]`; literal `normal`/`all` values stay plain).

Plain `git worktree remove` is allowed at EVERY tier, `wave_mode` included (owner ruling
2026-07-27, issues #41/#117): git refuses a worktree holding tracked modifications or
untracked files, and removal leaves a checked-out branch behind — **not** because it is
harmless. Git's clean check (`git status --porcelain --ignore-submodules=none`) does not
consider gitignored content: it reports a worktree holding `.env`, `local.db`, `vendor.cfg`
and `node_modules/` as clean, and removal then deletes all of it. The branch guarantee is
scoped to a worktree that has one: a clean **detached** worktree passes git's pre-removal
check and its commits — held only by that worktree's HEAD — leave `git log --all` with the
removal, which is why global law 6 mandates `git switch -c` before committing (issue #122; the
floor cannot see detached-ness in argv). All measured on git 2.45.1 and pinned by
`ignored_worktree_removal_is_destructive` in `smoke_test.py`, including the
`status.showUntrackedFiles=no` blinding of the untracked-file refusal.
Keep no `.env` that must outlive its worktree.

MUST ALLOW (false-positive regression tests): commit/PR bodies *describing* dangerous commands
(`git commit -m "block rm -rf in hook"`), `gh pr create --body-file …`, branch force, lease,
`+refspec`, deletion and `--prune` at every tier (1.8.0), a non-forced push of a tag (git refuses
to move an existing tag without force), and compound commands where the dangerous-looking text is
inside quotes.

Parsing notes: tokenize argv (shlex for POSIX; separate lightweight matcher for PowerShell
pipe forms — shlex won't parse `| Remove-Item`); split on `;`, `&&`, `|` and check each
segment; NEVER match against `-m`/`--body` string arguments.

### §6.1 Cross-product gate — where the tripwire ends (issue #63)

The matrix above tests each command in canonical form. `tests/test_prefix_wrapper_crossproduct.py`
crosses it with the shapes real command lines carry — 25 prefix spellings (leading
redirections, `VAR=value`, separators, and combinations) and 74 wrapper spellings (launchers,
container/remote exec, nested interpreters, scriptblock/evaluator forms) — and asserts BOTH
directions: charter denies stay denied, curated benign commands stay allowed.

A shape the floor does not cover is recorded in that module's baselines with the issue it
belongs to, so the repo states where the tripwire ends instead of leaving it unstated:
`DOCUMENTED_BYPASSES` (whole shapes: #56, #37, #9, #67), `DOCUMENTED_CASE_BYPASSES`
(individual rules disarmed by an otherwise-covered wrapper: #68, #69, #79, #80),
`DOCUMENTED_OVER_BLOCKS` (shapes that deny EVERY benign payload: #21 plus the charter's
own privilege-transition denials) and `DOCUMENTED_CASE_OVER_BLOCKS` (its payload-granular
mirror). A baseline entry that starts behaving correctly fails the gate as UNEXPECTEDLY
FIXED, so a fix has to be promoted into the enforced set rather than left un-guarded
against a later re-break. That promotion is the mechanism, not a formality: every executable
#46 prefix shape and 3 of the #68 case entries were retired this way once main closed them.
Command-leading `--%` rows were removed instead of being credited as executable coverage.

UNEXPECTEDLY FIXED and the corpus sweep are reported TOGETHER. They were sequential
`self.fail` calls, and `fail` raises, so a recorded entry that started behaving correctly
suppressed every live bypass in the same run — three case-level entries were hiding 81
corpus failures that no run had ever printed.

Two properties keep a baseline from meaning less than it looks. A SHAPE-level entry must
record which probes it lets through or denies — an empty evidence list would exempt a
shape from ~955 corpus checks while asserting nothing — and a shape's composed line must
be a command that actually runs: a payload embedded inside an interpreter's own quoted
program (`perl -e`, `python -c`, `node -e`, `awk`, `expect -c`) is a string literal of
that LANGUAGE, never a second layer of shell quoting, which would close the template's
span and compose a syntax error. Both are asserted, not conventions.

## §7 Stop-hook verification (T3 warn / T4 block)

Fire ONLY on narrowly detectable states; never on research-only sessions:
- `gh pr create` succeeded this session AND `gh pr view <n> --json comments` shows no
  review-findings comment → "run the bounded review pipeline (`review-and-ship`, §14) before
  stopping".
- Files under source roots were edited AND no test command ran this session → T3 warn,
  T4 block.
- T4 only: uncommitted changes or an undeclared unpushed queue at stop → block with summary.
Stated override: the user saying `SKIP-CHECKS: <reason>` — logged to the failure ledger.
False positives train hook-disabling; when in doubt, don't fire.

**No new stop-hooks.** The states above are the grandfathered set (BLUEPRINT P12 — the
meta-gate cap, issue #92 P5): a stop-hook is a gate, and a new gate about process compliance
arrives only as a ratified mission, never as a session detour. A proposed addition must
displace one of the states above or start life as a tracked issue.

## §8 Model & effort routing (full table)

Model tiers (`top` / `default` / `cheap`) are ROUTING tiers — unrelated to the T0–T4
blast-radius ladder.

| Task class | Model tier | Effort | Walls vs tripwires |
|---|---|---|---|
| Deny floor / dispatcher changes, promotion audits | top | high (xhigh only for the rarest hardest problem) | wall: agent `model:` pins + review requirement |
| Region maps, skills, ADRs, global laws | top | high (xhigh only for the rarest hardest problem) | convention |
| Merge decisions; second lens on high-risk work | top | high (xhigh only if irreversible / wide blast radius) | wall at T4 (gate), tripwire below |
| Adversarial review gate | default | high | convention |
| Code implementation, debugging, feature slices in mapped regions | default | high | convention |
| Gardener triage, tombstone classification, promotion routing | default | high | wall: `~/.claude/agents/gardener.md` pin + PR-only output |
| Judgment-bearing subagent work (a lens, a call, a triage), lookups, conversation | default | high | convention |
| Bulk mechanical sweeps, doc rotation, formatting, test running — INCLUDING when fanned out across subagents | cheap | high | convention |

Effort is the first dial (cheaper than a model swap). High is the base effort for every row
(deviations only as the `model-effort-routing` skill lists them). Default-up when unsure.
Interactive sessions: pick per the table at session start; don't leave xhigh pinned globally for
maintenance work.

**Triage and classification are judgment, not mechanics** — deciding what matters is a call, so
they sit on the default tier even though they run on a schedule. A cheap tier only earns work
that is genuinely simple, well-specified, and hard to get wrong; and when it does, it runs at
the base effort, never low, because a cheap model at low effort compounds two handicaps.

**Delegation is not a task class.** A subagent is routed by the work it does, not by the fact
that it was delegated: wide mechanical fan-out follows the cheap row above and BLUEPRINT §3
(the base effort, never low); a subagent asked for an independent lens or a call follows the
default row. If a task matches both rows, the DEFAULT row wins: the ladder routes up when the
class is unclear, because a cheap model on judgment work is the expensive mistake.

**The tiers above are deliberately unnamed, and this table does not restate the ladder.** Which
model fills `top` / `default` / `cheap`, and the fan-out fleet caps (≤3–5, ≤8–12 for a sweep),
live in the `model-effort-routing` global skill — the single home. A named model written in two
files is how a stale routing row survives repeated prose bans; if this table and the skill ever
disagree, the skill wins and the local copy is the bug. Model bans and admissions are declared in the
`model-effort-routing` skill and enforced by the config repo's `tests/check-agent-models.ps1`;
they are deliberately not restated here. This table is the durable judgment-vs-mechanical shape and
changes only when that shape changes.

## §9 Bootstrapper CLI + ESTATE.md

Home: this repo. Implemented in the dependency-free `harness.py` (one implementation, no
`.sh`/`.ps1` twins):
- `harness.py seed <path> --tier N` — writes only the runtime-neutral tier germ and refuses
  overwrite, plus one `/.claude/worktrees/` line appended to `.gitignore` when no line already
  ignores that root (#236: otherwise worktree isolation commits it straight to the default branch).
  Repo instructions remain judgment work and are not generated blindly.
- `harness.py audit <path>` — validates tier schema, instruction/skill budgets, Git state, and
  stale user-profile paths, and default-branch server-side history protection
  (`non_fast_forward` + `deletion` ruleset or classic equivalent) on the remote `git push` targets, reported as an advisory
  when the effective floor posture is `core` or `floor_wiring` is `none` (issues #356, #370).
  Explicit push-remote configuration wins over the implicit sole-remote fallback; each GitHub
  push URL is measured independently of non-GitHub neighbours. Unresolved URL-valued selections
  remain `UNPROVEN` (#438). Fallback counts include URL-less remotes, and a successfully read
  empty selector is explicit invalid configuration rather than an unset key.
- `harness.py sync-global --config-root <claude-config> [--apply]` — previews or installs global
  Codex guidance, managed skills, and shared Claude-home floor bytes with timestamped backups;
  removes only the obsolete managed global Codex matcher. New Codex skill backups are stored under
  `<codex-home>/backups/<timestamp>/skills/`, outside the recursively scanned `skills-home`; custom
  overlapping home/source layouts fail before writes, and legacy `skills-home/.harness-backups/`
  trees are neither migrated nor deleted.
  Default guidance, hook-byte and `hooks.json` destinations must be ordinary files with one link,
  under non-aliased homes and ancestors; inspection failures refuse before backup reservation.
  Changed files use the managed sibling publisher, preserving Windows destination security and
  replacing the directory entry instead of modifying a shared inode. This is not a writer lock.
  Selected skill roots (`skill:` and `claude-skill:`) are probed together across both families with
  name-only directories on each shared destination parent before either family applies changes.
  Recovery-name checks run only for changed existing Codex targets and changed Claude staging
  targets (including new trees); identical trees never require a backup-name probe. Roots the
  destination's own lookup merges (for example `Foo` and `foo` on a case-insensitive volume) are
  refused before any live or backup write, dry run included. Destination parents group by
  filesystem identity (an existing parent by `samefile`; absent parents by their nearest existing
  ancestor plus that directory's own lookup of the absent names, via a removed probe tree), never
  by casefolding. A Codex target nested inside a Claude target, or the reverse, is refused the
  same way (`selected skill destinations overlap`). Qualifications, not guarantees: an
  installed skill holding a hard link to a case-variant entry stays an ambiguous-spelling refusal
  (the message names the entries; remove the extra link or stale entry and re-run), and a destination
  that fakes mode bits (exFAT/FAT on POSIX) fails the post-copy digest check, which compares
  executable bits, rather than being treated as installed.
- `harness.py sync-global --config-root <claude-config> --only claude-skill:<name>
  [--only claude-skill:<name> ...] [--apply]` — previews or installs only the named Claude-native
  skill trees from `<config-root>/skills/` to `<claude-home>/skills/`. It preflights every selected
  tree before writing, refuses aliases/reparse points, overlapping roots, traversal selectors, and
  destination paths the source does not own, and backs up each complete existing destination tree
  before replacement. Different bytes at a source-owned relative path are replaceable under
  explicit `--apply`; the backup is the recovery boundary rather than an inferred local-edit
  detector. Apply stages every changed source outside skill discovery and verifies its preflight
  digest before moving a live target atomically into the backup. The moved snapshot is revalidated;
  detected late writes refuse replacement and remain live or backed up. Promotion failure restores
  a live copy while retaining the recovery backup. This does not claim lock-free writer exclusion.
  This selector does not expand the no-`--only` default set.
- `harness.py sync-global --config-root <claude-config> --only bundle:muse-runtime
  [--user-bin-home <path>] [--apply]` — previews or installs only schema-1 components in
  `<config-root>/.agent-harness/sync-global.json` under `bundles.muse-runtime`. A component is an
  exact ordinary `file` or `tree` source plus a destination containing a logical root
  (`claude-home` or `user-bin-home`) and a canonical relative path. The selector is exclusive and
  never joins the default sync set. All manifest paths, component kinds, aliases/reparse points,
  source/target overlaps, destination collisions, source bytes, and target bytes are preflighted;
  apply stages and digest-checks every source, then revalidates every source and target before the
  first live move. Existing targets become complete backups. A successful install atomically
  publishes a schema-1 receipt below
  `<claude-home>/.harness-backups/sync-global-bundles/<run>/receipt.json`; it contains logical roots
  and relative paths, never trusted absolute targets. The reviewed Muse manifest must exclude
  vendor executables, runtime settings, credentials, policy, repository declarations, and
  noncanonical launchers.
  Logical destination roots are resolved only when used. Installation always validates
  `claude-home` for recovery storage, even for a bin-only preview; `user-bin-home` defaults
  to `~/.local/bin` only when selected. Receipt rollback does not read an unused config root
  or logical home. Used homes remain alias-free and distinct. Preview and apply both reject
  recovery storage that aliases or overlaps a source/live component, and reject observed
  cross-filesystem rename boundaries before reserving recovery space or copying bytes.
  Overlap checks compare selected source/live roots and their ordinary directory descendants
  with observed path ancestor identities, including same-device bind-mount containment;
  selected tree pairs are compared bidirectionally before backup or pruning, including
  live descendants that alias source descendants. Lexical resolution alone is insufficient.
  They do not walk unrelated home trees.
  The Linux `bundle-native-bind` CI job verifies real same-device bind aliases in a
  disposable private mount namespace: both preview and apply refuse before name probes,
  recovery reservation, or source changes, while a disjoint bound home installs successfully.
  Ordinary test discovery skips this privileged proof; the dedicated job requires execution
  and fails on unavailable namespace/mount setup or cleanup rather than treating it as a skip.
  After existing identities pass, missing destination and recovery spellings are compared
  using removable name-only probes under their nearest existing directory ancestors. The
  ancestor's native lookup, including per-directory Windows case sensitivity, determines
  overlap; case folding alone does not. Lookup or probe cleanup failure refuses installation.
  Sources may be copied from another filesystem; live targets and rename recovery storage
  must share a filesystem. Device equality is necessary, not proof every rename will succeed.
  A post-promotion inspection error follows the same quarantine/restore path as a digest
  mismatch. Failed quarantine leaves live state explicitly unverified and names recovery
  storage; it does not follow an aliased target parent or report successful installation.
  A failed live transaction reports its recovery directory and the numbered component-to-target
  mapping even when it cannot publish a receipt. Restoration preserves backups and skips a live
  target that has drifted from the installed bytes; any skipped or failed restore is reported.
- `harness.py sync-global --config-root <claude-config> --only bundle:muse-runtime
  --rollback-receipt <path> [--apply]` — previews or executes receipt rollback. Before any target
  moves, every live target must still equal its installed digest and every present-state backup
  must equal its recorded digest. Present targets are restored and originally absent targets are
  removed; the installed candidates are retained under a rollback recovery directory. Receipt
  source, destination, and backup locations are re-parsed as canonical relative paths under the
  current logical roots or receipt directory. Rollback is compare-and-swap recovery, not a claim
  of lock-free exclusion, runtime health, or successful native Muse execution.
  If rollback fails after moving live bytes, recovery attempts to put those installed bytes
  back. Its diagnostic names the retained `rollback-<id>/installed` directory and component
  mapping, including when drift or another filesystem error prevents automatic recovery.
- `harness.py doctor [--repo <path>]` — checks live global guidance/floor topology, core
  executables, and optionally one repo-local Codex floor definition plus the static base-user and
  active-project MCP topology. It rejects active command-backed names duplicated across those
  scopes, active layered mixed command/URL transports, and Docker MCP gateways with neither
  `--servers` nor `--profile`; an effective disabled state suppresses only a cross-layer transport
  conflict, while a same-table conflict remains malformed and a later re-enable fails closed. This
  is topology validation, not proof that Codex's full configuration loader accepts every inactive
  definition; it never renders arguments, mutates configuration, or probes runtime processes.
  The harness checkout's canonical-reference status is probed once per invocation and reused by
  both the global floor-version and vendored-byte checks, including an `UNPROVEN` result. These
  checks share the command's probe deadline and honor `--offline`.
- `harness.py worktree-lease --repo <linked-worktree> --action
  <status|acquire|renew|release> [--claimant <id>]` — manages the cooperative owner record stored
  in the linked worktree's Git administrative directory. Acquire requires absence, or
  `--replace-stale` for a structurally valid expired record; renew and release require the same
  self-declared claimant. The record is scoped to the canonical common-Git directory, canonical
  worktree, and plain-removal operation, with bounded creation/renewal and expiry timestamps.
- `harness.py worktrees --repo <path> [--refresh] [--claimant <id>] [--apply] [--json]` — reports
  every registered linked worktree and only removes a candidate after an explicit complete branch
  namespace refresh for every remote, one canonical physical identity from discovery through the
  removal operand, exact containment under the primary checkout's `.worktrees/`, no configured
  work-tree redirection, clean tracked/staged/untracked/ignored state, no observable
  executable-mode-only difference, no assume-unchanged/skip-worktree index flags or resolve-undo
  recovery records, no pending `COMMIT_EDITMSG` differing from the current commit message, no
  worktree-local refs,
  non-baseline administrative/operation state, or non-regular candidate HEAD reflog, no direct
  `ORIG_HEAD` target whose object type is not `commit`, no recovery commit held only by either
  object-ID side of a raw candidate HEAD reflog record or by `ORIG_HEAD`, an attached
  `refs/heads/*` local branch, an unmodified commit graph after scrubbing
  inherited graft
  overrides, remote-ref reachability, an active exactly scoped
  lease owned by the supplied claimant, and same-run fingerprint plus lease revalidation while
  holding the lease-mutation lock through plain removal. Fingerprints expire when either monotonic
  active-runtime age or suspend-inclusive UTC age exceeds the declared lease; UTC rollback refuses
  safely. Missing,
  malformed, mismatched, stale, nearly expired, changed, differently
  owned leases refuse safely. The default performs no fetch or mutation; `--apply` requires
  `--refresh --claimant`, uses only plain `git worktree remove`, never prunes repository-wide
  worktree metadata, and never deletes a branch. Git-locked, current, primary, outside, unavailable,
  detached, administratively stateful, and cooperatively occupied worktrees are retained.
  If a later candidate's fresh registry revalidation fails after an earlier removal, APPLY stops,
  retains current and remaining candidates, reports the partial result, and never retries or rolls back.
  Recovery reachability uses one bounded stdin-fed Git traversal for a non-empty object set and no
  traversal for an empty set.
  Canonical identity collapses Windows short/long paths and macOS `/var` aliases. JSON schema
  version 3 carries the mode, index-recovery, pending-message status, local-ref,
  administrative-state, direct-`ORIG_HEAD` object identity/type, and recovery-retention evidence
  without emitting commit-message content.
  Native Windows skips only the forced executable-mode comparison because its working tree cannot
  represent Git's Unix executable bit and otherwise synthesizes `100755` to `100644` differences
  for clean files. POSIX forces that comparison even when repository `core.fileMode=false`,
  preserving genuine mode-only drift; a POSIX filesystem that cannot expose the bit may still
  conservatively retain a candidate.

The owner lease is coordination, not authentication or an OS lock. It proves nothing about a
process that does not follow the protocol. A non-cooperating process or watcher may still write
after revalidation, including an ignored file that plain removal would delete; text and JSON output
carry that limitation, and the command does not claim arbitrary external-process occupancy
detection.

Deferred until earned by repeated use: `tier-up`, estate-wide mutation, and Gardener scheduling. The
first consumer for that schedule is the outcome ledger's `custody` run
(`docs/evals/OUTCOME_LEDGER.md`), which alerts instead of losing labels silently.

Template layout: `templates/tier1..tier4/` overlays + `templates/hooks/` + `templates/skills/`.

`~/.claude/ESTATE.md` schema (one row per repo, ALL roots — source/, Desktop/, …):
`| repo | root | live path | tier | flags | status | human-todo alias | last reviewed | notes (wrapper warnings, vendor decision, plugin-vs-skill choice) |`

### §9.1 Declaring a runtime or provider

A new agent runtime (its own CLI and launch wrapper) or a new provider pool behind an existing
runtime touches this repository only where a runtime is a machine-read value. Model names,
routing, bans, data rules, wrappers, delegation ceilings and merge authority are not here: they
live in claude-config (the laws' routing table, the `model-effort-routing` skill,
`tools/delegation_policy.py`, `tools/agent_router.py`, the `*_safe.sh` wrappers), and this
repository never restates them (BLUEPRINT §5, P2).

| Place | Change | When |
|---|---|---|
| `schemas/learning/common.schema.json` `$defs.runtime` | add the runtime id | new runtime only; a provider pool behind an existing runtime adds nothing (it rides in `producer.model`) |
| `schemas/learning/BUNDLE.json`, `compat/FIXTURES.json` | `learning_bundle.py build --bump`, announce on the learning-plane bus; claude-config `schemas/learning` and estate-hub `hub/contracts` re-vendor | with any `schemas/learning` change in this table (the enum or `protected_segments`) |
| `tests/test_learning_contracts.py` | a record produced by the new runtime validates | with the enum |
| `schemas/learning/promotion-classes.json` `protected_segments` | add the instruction file the runtime auto-loads, so a learning write to it stays P8 | the runtime auto-loads an instruction file not already listed |
| `harness.py` `budget_issues` / `SCAN_PATHS` | the instruction file the runtime auto-loads gets a line cap and the stale-path scan | it is not already in `budget_issues` / `SCAN_PATHS` |
| `harness.py` `standing_instructions` | what the runtime loads when a session starts, for the token budget | new runtime only |
| `harness.py` `sync-global` (`SYNC_GLOBAL_MUSE_BUNDLE` is the only bundle) | a named `bundle:<runtime>-runtime` selector over claude-config's `.agent-harness/sync-global.json`, plus the `--only` parser and the `--rollback-receipt` path, which assume Muse today | the runtime needs deployed files outside the `~/.claude` checkout |
| `.agent-harness/delegation.json` (this repository's own ceilings) | a key for the runtime | only after claude-config's ceiling schema has one; this repository has no copy of that schema or of the router's publication rules |
| `templates/hooks/dispatch.py` `--runtime` | nothing: the floor is feature-frozen and specific to Claude and Codex; a runtime without hooks is uncovered, as OpenCode and Muse are | — |
| BLUEPRINT §5/§7, SPECS §8 | nothing: routing tiers are unnamed by design | — |

Precedents. OpenCode's DeepSeek and GLM pools changed nothing here. Command Code, a second
prepaid pool reached through the OpenCode wrapper, adds nothing either: its records carry runtime
`opencode` and a `commandcode/<vendor>/<model>` model id. Muse added its runtime id and the
`bundle:muse-runtime` selector. Mistral Vibe, a separate CLI started through its own wrapper, adds
the runtime id `vibe`; whether it auto-loads an instruction file of its own, and whether it needs
deployed files outside the `~/.claude` checkout, is not yet measured.

### §9.2 Estate conformance audit

`scripts/estate_conformance.py <repo> [--json] [--as-of D] [--stale-days N] [--reviewed-since D] [--no-git]`
is the instrument for an estate-wide governance sweep. It is stdlib-only, reads one checkout (files `git
ls-files` lists as tracked or addable, else a tree walk), touches no network and writes nothing. JSON schema
`estate-conformance/1`: `findings[]` of `{rule, severity, surface, path, line, excerpt, detail}`, most severe
first, plus `counts`, `files_scanned`, `files_skipped_large` (over 1 MiB: listed, never passed silently) and
`suppressed_prose_hits`, and `allowed[]` (findings a reviewed exception covers, each with its
`allowed_by` reason and date) and `frozen`. A repository whose
tier declaration says tier 0 or `status: frozen`/`tombstone` is out of every sweep: `frozen: true`, no
findings. Exit 0 clean, 1 findings, 2 not auditable (including an internal error).

| Rule | Severity | Reports |
|---|---|---|
| `banned-model` | high | superseded Codex ids (Sol before 6.2, Astra before 6.3), Haiku 4.x, any Fable but 5.2, a bare `fable`/`haiku` alias pin |
| `retired-model` | medium | Sonnet, Opus before 5.5, GPT-5.6 Luna and older (a bare `luna` pin and an unversioned "Luna medium" included; GPT-6 Luna is allowed), the Spark contributor |
| `merge-route` | high (low in a product doc) | a merge route other than `estate_merge`: `gh pr merge`, the REST merge endpoint (Actions expressions included), squash merging, merging with no review; naming `estate_merge` excuses only the tool's own gloss (`estate_merge.py (it runs gh pr merge ...)`), never the rest of the line; a merge or review instruction's clause also ends at a comma, so a negated condition ("if checks are not green, run ...") never excuses it. Not routes: data files (JSON, YAML, TOML ...) outside agent surfaces, except a task runner's or CI's config (`package.json`, Taskfile, `.gitlab-ci.yml`, `.circleci/` ...), which runs its strings; a route inside a permission rule (`Bash(gh pr merge:*)`); a guard on a merge whose object is a list of backticked commands ("before every `gh pr merge`, check ..."); and in code a route inside a string literal that a deny list's key or a prohibition opens (`BLOCKED = ["gh pr merge"]`, `"never run gh pr merge"`), or a code comment line that forbids it (`# never call gh pr merge here`). A command is never excused by surrounding words (`test -z "$BLOCKERS" && gh pr merge`, `|| echo "not merged"`, a trailing permission comment). "No review" needs the verb merge (`auto-merge` too) on the line, never a file name (`gate-and-merge.md`) or `mergeability` |
| `review-rule` | medium | a per-push `@codex review` (3f), treating Codex review as a gate (3g; the merge tool's wait of at most six minutes is law 4, not a gate), more than two review rounds (3d), a merge aging floor under three minutes (3f; a longer floor tightens the default, and a queue's aging with no merge, PR, head or review on the line is not a merge floor) |
| `bypass-permissions` | high | `bypassPermissions` in a committed `.claude/settings*.json` |
| `tier-missing` / `tier-invalid` | medium | no `.agent-harness/tier.json` or legacy `.claude/tier.json`; unreadable JSON, a tier outside 0-4, an authority outside `free`/`gated`/`human-only` |
| `tier-stale` | low | `last_reviewed` missing, older than `--stale-days` (90), or before `--reviewed-since` |
| `agents-missing` | low | no root `AGENTS.md` |
| `human-todo-untracked` | low | an open item in the declared human-action file with no inbox reference (`decisions/<id>.json`, `decision:<id>`, the rendered Owner inbox section) and no dated expiry |
| `allow-invalid` / `allow-unused` | medium / low | a `.agent-harness/conformance-allow.json` entry with no rule, path glob, reason or ISO `decided` date; an entry that matched no finding (remove it) |
| `local-restriction` | medium | a local rule tighter than the estate default with no dated owner decision (BLUEPRINT P14): a `gated`/`human-only` authority, a `delegation.json` that disables or narrows Muse or the local runtime below the defaults of claude-config `tools/delegation_policy.py` (a dropped or web-closed mode, `commit`/`trust_workspace` off, a lower ceiling or effort, an added `repos_denied` entry; Grok is parked, so closing it restates the estate; `contributor_mode: false` refuses only the retired contributor models), or a merge aging floor above six minutes or any hours. One sentence of the declaration's `notes`, or the doc line, naming a positive owner act (decision, direction, approval, pick ...) and a valid ISO date excuses it; "no owner decision as of D" and "awaiting owner approval" do not. A tier declaration is frozen only when every declaration present says so |
| `muse-rationale` | low | a living line that restricts Muse for Contributor/training mode (Muse is allowed like any provider; Ember, Wonder and Wonder Full have no Contributor mode; the Spark contributor is retired: owner 2026-12-18); a line stating that fact, or the wrapper's `--contributor-mode off` flag, is none |
| `fallback-marker` / `fallback-mode` | medium / high | a `# fallback:` (or `//`) line in code or config that is not `# fallback: <id> <fail-closed\|fail-open-alarm> - <why>`; a `fail-open-alarm` marker whose id or reason names money, payments, billing, trading, merge, deploy, permissions, secrets, tokens or credentials, which fail closed (BLUEPRINT P15) |

`merge: free` is the estate default and is never a finding: only `gated` and `human-only` tighten it.
Exclusions are deliberate and visible. Archive, legacy, history, changelog, ledger, decision-record,
release-notes (`releases/`), incident and dated paths, tests and fixtures, and the human-action file (read by its own rule) are not scanned. In
prose a model id on a dated line, and any hit whose clause (split at `.`, `;`, `!`, `?`; a clause opening
the line carries the unfinished sentence wrapped from the line before) describes the rule itself (retired,
never, no, not, ...) with the hit's own words blanked, is counted in `suppressed_prose_hits`, not
reported; a dated merge or review instruction still binds and is reported. A doc section under a heading
that is a record word alone, but for a version or date (Changelog, History, Release notes, Retro, Postmortem, Incidents, Decision
log, Timeline, Archive; "Release notes 1.2" is a record, "Preserve commit history" and "Incident response"
are not) is counted as `section`, not scanned, until
the next heading of the same or a higher level; under a heading that is a prohibition alone (Never, Do not,
Must not, Forbidden, Avoid; "Never squash" is a sentence, not a list), until any next heading. ATX and
setext headings count; a `#` line inside a code fence does not. A structured pin (any
`*model*` key in frontmatter, config or code, compact JSON included; a `--model` flag; `-m` on a line that
runs Codex) is never excused by wording. A model id outside agent surfaces
(`AGENTS.md`, `CLAUDE.md`, `.claude/`, `.codex/`, `.github/`, skills, prompts, ...) is reported low: it may
be an application's own LLM setting, which a human classifies. Squash and no-review wording is read only in
agent-surface docs. A reviewed exception is a committed `.agent-harness/conformance-allow.json` entry `{rule, path, match?,
reason, decided}` (`path` a glob, `match` a substring of the finding's line); the change that adds it is
reviewed like any other, and an unused entry is reported so the file stays small. A blank `match` is invalid
(it would cover every line); omit it to cover the path. The allow file itself is never scanned. The tests plant one instance of every rule and one lawful counterpart, and a mutation
table proves each rule and each exclusion bites (`tests/test_estate_conformance.py`).

The model tables follow claude-config `tests/check-agent-models.ps1` and the roster in `rules/laws.md`,
and the delegation defaults follow `tools/delegation_policy.py`; a change there updates them together.

**The sweep.** `scripts/estate_sweep.py [--registry <estate.json>] [--repo ID=PATH]... [--skip ID]...
[--out DIR] [--as-of D] [--jobs N]` runs the audit over many repositories. For each one it asks the remote
for its default-branch commit, fetches that commit's objects without moving a ref, writes the auditable
files to a temporary folder and audits them there, so a stale or dirty checkout is neither read nor changed.
It writes `<out>/<as-of>.json` (`estate-sweep/1`, default `~/.estate/conformance`) with every finding and,
against the newest earlier report that audited the same repository, what is `new` and `resolved` (a moved
line is neither; a frozen repository is not compared). A repository that could not be audited is `failed`,
never clean. A second run on the same day adds to that
day's report, and a failed rerun keeps the earlier audit; run one sweep at a time per output folder. Exit 0 all audited, 1
some failed, 2 none audited. It opens no PR and calls no GitHub API: the weekly session that runs it does
that, through the normal review and merge gate.

## §10 Gardener spec

- Invocation: a Claude Code scheduled routine configured with the default-tier model at the base
  effort (high; deviations only as the `model-effort-routing` skill lists them), weekly per ACTIVE
  repo only. Windows Task Scheduler fallback: `claude -p "<gardener
  prompt>"` with the SESSION model bound through the routine/settings model setting, resolved
  from the `model-effort-routing` skill at configuration time (rule 4 below explains why the
  command line is not an option). Binding it is not optional: a headless `claude -p` run is a
  TOP-LEVEL session, so the `model:` pin in `~/.claude/agents/gardener.md` binds the delegated
  SUBAGENT, not the session that starts it, and a run that passes nothing inherits the ambient
  default — the top tier — and §6's scheduled-spend cap silently does not apply.
- **Where the model name may live (the derivation contract).** The `model-effort-routing` skill
  is the SOURCE: it alone defines which named model fills `default`. Prose — this spec, the
  blueprint, the scheduled-routine description — carries the tier name and points at the skill,
  never a model name (§1 no longer quotes the law text, so there is no exemption). Agent definitions are the ONE permitted DERIVED copy, because `model:` in
  `~/.claude/agents/gardener.md` is a machine-read field that cannot hold an indirection. Being
  permitted, that copy is governed rather than trusted:
  1. Changing which model fills a tier in the skill is NOT DONE until every agent definition
     pinned to that tier is re-pinned in the same change — one commit, both surfaces.
  2. Nothing today records WHICH tier a given `model:` derives from, so the copy is currently
     conventional rather than checkable. Making it checkable — a declared tier next to the pin,
     and a check that compares the two — is the substance of issue #76.
  3. `tests/check-agent-models.ps1` in the config repo is the enforcement surface. Today it
     asserts only that no definition pins a banned model (the set the `model-effort-routing` skill declares); extending
     it to assert that each `model:` equals the skill's model for the declared tier is tracked
     in agent-harness issue #76. Until that lands, rule 1 is a convention with a review step,
     and this spec says so rather than implying a check that does not exist.
  4. A command line (`claude -p … --model …`) is NOT a permitted copy: it is transient config
     no check can see. Bind the scheduled session through the routine/settings model setting
     resolved from the skill at configuration time.
  The failure this replaces was exactly a stale second copy: a literal `--model haiku` sat in
  this line while Haiku was banned in prose elsewhere in the estate.
- Runs in its own worktree — never the live checkout (one-writer rule; scheduled agents must
  not race interactive sessions or wave agents).
- Output contract: exactly ONE branch + PR, ≤100 changed lines, title `gardener: <repo> <date>`,
  body reporting: ledger triage counts (4-way classification), budget results, stale stamps,
  memory folds, tier-mismatch flags, and its own token spend.
- Red-lane check inside the same pass: `gh run list --workflow=<w> --limit 2 --json conclusion`
  per scheduled lane; two consecutive failures → file a `fix-or-delete` issue.
- Kill switch: two consecutive unmerged gardener PRs → auto-pause for that repo + a
  tier-mismatch line in ESTATE.md.

## §11 Skill-forge pipeline (automated skill creation, human-ratified)

1. Inputs: ≥3 clustered failure-ledger entries with the same signature, or a second-occurrence
   memory line tagged `promote-candidate`.
2. Draft from the §4 anatomy template; must include the anti-trigger section and at least one
   verbatim guard phrase; ≤60 lines.
3. Validate: frontmatter parses, caps hold, no read-first ladder, no restatement of a policy
   that has a home (BLUEPRINT P2).
4. Output: branch + PR (part of the Gardener PR or standalone). Agents NEVER self-install
   skills; the human merge is the trust gate.
5. Decay twin: skills with zero invocations in a quarter are archived by the same pipeline.

## §12 Session concurrency rules

- One writer per checkout: interactive session OR wave coordinator OR gardener — never two.
- Scheduled agents always use worktrees; wave agents follow the worktree protocol; the
  coordinator (not workers) touches the root checkout.
- SessionStart state (nudges, triage warnings) must be derived from files, not assumed
  exclusive; hooks must tolerate concurrent readers.

## §13 Disposition of existing global assets

- `~/.claude/prompts/ORCHESTRATOR_PROMPT.md` (13KB proto-blueprint): fold its state-file /
  task-lifecycle / dual-review / merge-gate content into the T3+ wave-mode skill and
  `.claude/agents/` definitions; retire the paste variant once those exist.
- 6 global process skills: safe-shell, small-safe-slice, verification-closeout (≤40 lines each,
  keep as-is); plus three ≤80-line workflow-mode skills — `guided-walkthrough` (backlog→numbered-q-N
  guided mode: per item context + suggested action + owner tag + step-by-step for human-only items),
  `model-effort-routing` (effort→model→fan-out ladder and fleet caps ≤3–5 / ≤8–12), and
  `review-and-ship` (the §14 bounded review pipeline in executable form). These are
  the single home for their behavior — in particular, `model-effort-routing` is the ONLY place that
  names models and their effort bindings (claude-config's `rules/laws.md` also names models in
  its working style; the skill stays authoritative for model names where the two disagree, and
  claude-config stays authoritative for law text); §8 above and BLUEPRINT §5 carry the task-class→tier shape
  and point here. Global CLAUDE.md (global law 7 + Working style) and the T2 SessionStart nudge only point
  at them.
- 4 `bootstrap-*.ps1` (2,664 lines, Apr 9, drifted): salvage text into `templates/`, then delete.
- Plugins: keep pr-review-toolkit/code-review/feature-dev ONLY where a repo hasn't chosen its
  local skill for that verb (record per-repo in ESTATE.md); delete disabled marketplace clones.
- MCP: keep MCP_DOCKER global; remove dead per-repo entries (e.g. the forbidden ripgrep MCP in
  olb's config.toml) during migration.

## §14 The bounded review pipeline (`review-and-ship`)

BLUEPRINT §1's T3 "bounded review pipeline" slot is filled by the `review-and-ship` skill,
shipped from claude-config for both runtimes. Reference, don't restate: the skill file is the
single home for the step-by-step, and global law 3 (claude-config `rules/laws.md`) plus BLUEPRINT P11 are the
contract it executes — one review round, one severity-bar triage (confirmed CRITICAL/HIGH fix
commits only; the rest tracked or declined on the thread), one fix round verified against the
fix diff (a fresh-context pass is owed only when the fixes changed logic or the risk boundary,
global law 3g; a manual `@codex review` is never a per-fix step, global law 3f) — then ship or park. Size changes WHETHER and how
many reviewers the round needs (law 3g: none for about 15 changed lines or fewer outside tests with
green checks and a regression test; the fresh-context review alone up to about 50; the review pair
above that and on any pair-keeping seam; an oracle proof at the exact head standing in outside a
seam), and law 3f waives aging only for about 50 lines or fewer touching no risky seam. Tier
changes WHO reviews and how many eyes the single round gets (a second distinct lens at T3 only for
genuinely high-risk work; T4 the repo's declared full gate (canonically two adversarial reviews)),
never how many rounds run. The merge itself goes through `tools/estate_merge.py`, which also holds
law 4's impact ladder. `scripts/merge_gate_model.py check` model-checks the size tiers, proof
route and aging exemption; `ladder` checks the ladder table against law 4's text.

## §15 Learning-plane contracts (L1 lab; draft 2026-10-08)

The learning plane (experience -> candidate -> independent eval -> canary -> maturity -> promote or
revert) shares five record contracts across the estate. agent-harness is their single writer:
another lane asks on the bus for a field and never forks a schema. The JSON Schemas (draft
2020-12) under `schemas/learning/` are the contract; this section names the rules around them and
`scripts/learning_contracts.py` enforces both (standard library only; it refuses a schema that
uses a keyword it does not interpret). Synthetic examples: `schemas/learning/examples/`.

```powershell
py -3 scripts\learning_contracts.py validate <file.json|file.jsonl>...   # exit 0 valid, 1 invalid, 2 refused
py -3 scripts\learning_contracts.py fold --candidate <lc.json> --records <promotion records.jsonl>
py -3 scripts\learning_contracts.py experience-id --kind <source kind> --key <source key>
```

**Storage.** Records reference private work, so they live outside every repository under
`%USERPROFILE%\.estate\learning\` (beside `outcome-ledger\`) and are never committed. Records
carry pointers (`ref`: `scheme:locator`), never transcripts; prose is bounded (`claim` 2,000
characters, `reason` 280) and experience feedback carries no free text at all. Every record has
`schema`, `id`, `at` (UTC, `Z`) and `producer` (`lane`, `runtime`, `model`, `session`), plus an
optional `ext` object keyed by lane slug for producer-private fields consumers ignore.

| Record | Fields | Rules beyond the schema |
|---|---|---|
| `estate-experience/v1` (`exp_`) | `source`, `observed_at`, `started_at`, `repo`, `task_kind`, `recipe`, `base_sha`, `result_sha`, `trajectory_ref`, `joins`, `outcome`, `feedback`, `failure_keys`, `memory_used`, `skills_used`, `cost`, `variant`, `split_key` | `id` = `exp_` + sha256(`source.kind`\|`source.key`)[:16]; re-observed as the outcome advances (same id, later `observed_at`; readers keep the latest, `fold_experiences`); only a merged run matures; `joins` (`ledger:`, `pr:`, ...) joins `outcome-ledger/v1` rather than replacing it |
| `outcome-event/v1` (`oev_`) | `observed_at`, `run`, `experience`, `version`, `supersedes`, `repo`, `task_kind`, `recipe`, `runtime`, `model`, `variant`, `outcome`, `success`, `verdicts`, `corrections`, `failure_keys` | `id` = `oev_` + sha256(`run.kind`\|`run.key`\|`version`)[:16]; `experience` matches the run's deterministic experience id; version 1 alone has null `supersedes`; `success` uses `experience_succeeded`; `observed_at` is no earlier than `at` |
| `memory-use/v1` (`mu_`) | `observed_at`, `experience`, `memories`, `skills`, `method` | `id` = `mu_` + the experience id's suffix; a memory cited was supplied or read; `effect` (helped, harmed, neutral) comes from an evaluator, never `self` or the run's own session |
| `learning-candidate/v1` (`lc_`) | `kind`, `trigger`, `claim`, `evidence`, `future_decision`, `confidence`, `context`, `scope`, `destination`, `promotion_class`, `protected`, `consequential`, `supersedes`, `contradicts`, `genome`, `valid_from`, `valid_until` | admission fails without a concrete `future_decision` (four or more words, not a placeholder, not the claim restated); `promotion_class` is at least the kind's class and is never lowered; only an episodic candidate has a null `destination`; immutable once written |
| `candidate-genome/v1` (`gen_`) | `parent`, `parent_genome`, `changes`, `candidates`, `training_evidence`, `evaluation`, `objectives` | `parent_genome` makes the variant archive a tree; `training_evidence` is excluded from the variant's evaluation; most variants change one layer |
| `promotion-record/v1` (`prom_`) | `candidate`, `prev`, `from`, `to`, `promotion_class`, `effect`, `authority`, `gates`, `reason`, `veto`, `landed`, `genome`, `merged_into`, `superseded_by`, `revert` | one record per lifecycle move in either direction, chained by `prev`; see the fold below |
| `decision-resolution/v1` | `decision`, `source`, `status`, `option`, `option_label`, `answered_at`, `created`, `expires`, `subject`, `measures` | what an injected resolver returns for one agent-hq decision read at `origin/main` (`source: agent-hq@<sha>`); an answered or defaulted decision names its option and time; `subject` binds a per-promotion approval or veto window to one candidate; `measures` carries the exit bars and graduation the resolver measured |
| `learning-would-apply/v1` (`wa_`) | `candidate`, `class`, `class_reasons`, `destination`, `op`, `base`, `bytes`, `sha256`, `authority`, `eligibility`, `verdict`, `reasons` | the applier's account of one candidate: the whole file it would write (UTF-8, LF, at most 256 KiB) and its sha256, which the validator recomputes; `base` names the replaced blob (null for an add) so a revert can guard on it; `would_apply` needs an eligible candidate with no problems, its required authority answered, and a class no lower than the destination's |
| `promotion-receipt/v1` (`rcpt_`) | `candidate`, `record`, `kind`, `installed`, `observed`, `matured`, `reverted` | written by the applier or the store, never the learner; `id` = `rcpt_` + sha256(candidate\|record\|kind\|canonical evidence)[:16]; carries exactly its kind's evidence: `installed` the destination repo, merge commit, path and blob sha256 on `origin/main`, `observed` an attributed experience, `matured` a window (`since`, `through`) of at least `maturity_days`, issued after it, `reverted` the revert commit; `receipt_status` counts one only against a live record of the folded chain that entered an installed state |
| `eval-case/v1` (`case_`) | `suite`, `experience`, `split_key`, `layer`, `category`, `input_ref`, `oracle` | one task built from history with its grader; `split_key` decides its side like an experience's and must equal its anchoring experience's; `category` is one of the five LongMemEval-V2 memory categories or `task`; `layer` is extraction, retrieval, behavioural, procedural or system |
| `eval-outputs/v1` | `suite`, `variant`, `variant_ref`, `outputs` | what one variant (baseline or candidate) produced per case, recorded by whoever ran it; a missing output fails that case |
| `eval-labels/v1` | `suite`, `variant`, `evaluator`, `labels` | pass/fail grades for `judge` cases from an evaluator that is never `self`; a run that uses any label is labelled with that evaluator's kind, never `oracle` |
| `system-run/v1` (`sys_`) | `candidate`, `baseline_variant`, `candidate_variant`, `excluded_training`, `arms`, `policy`, `verdict`, `reasons`, `gate`; current reports also `evidence_scope` | an observational comparison over the experience ledger's two labelled arms; current reports declare `evidence_scope: observational` and always `gate: null`. Legacy reports remain readable but cannot supply canary promotion evidence |
| `eval-run/v1` (`run_`) | `suite`, `split`, `gate_name`, `candidate`, `genome`, `baseline_ref`, `candidate_ref`, `tier`, `evaluator`, `training`, `cases`, `holdout_digest`, `anchors`, `policy`, `results`, `verdict`, `gate` | the replay evaluator's report; on the hold-out its `gate` is a ready `promotion-record/v1` gate result whose digest and anchors match the run's |

**Lifecycle** (`schemas/learning/lifecycle.json`). A candidate is born in `candidate` (the plan's
"Observed" stage is the experience ledger itself; a refused admission is never a candidate). Every
later move is a promotion record whose (`from`, `to`) is an edge of that file. A gate result may
only be recorded on a record leaving one of its `gate_sources` states: evaluation gates leave
`evaluating`, `canary` leaves `canary`, `maturity` leaves `probation`, `owner` and
`independent_review` leave any live-path state. That placement is what forces a canary-class
candidate through `canary`, and since every class above P0 needs `maturity`, every one of them
through the seven-day `probation`; only P0 (episodic) goes `candidate` -> `active` directly. A
record moving forward carries no failed gate, and no record carries two results for one gate (array
order is not time order).

**Promotion classes** (`schemas/learning/promotion-classes.json`, P0-P8 as data: `kind_class`,
per-class `activation_gates`, `conditional_gates` for `protected` and `consequential`,
`owner_on_activation`). The fold of a candidate's records (`fold(candidate, records, as_of)`) is
the promotion-gate decision logic. Byte-identical retries count once; the fold stops at the first
record that fails any of:

- the chain is linear: one record with `prev: null`, no two different records naming the same
  `prev` (a fork), no record following an unknown or invalid one, `from` equal to the folded
  state, `at` never earlier than the record before it nor later than `as_of` (the CLI defaults it
  to now), and the candidate's own `promotion_class`;
- each gate was judged during the stay it leaves (`at` between entering and leaving that state),
  a `maturity` pass comes at least `maturity_days` (7) after entering `probation`, and no
  evaluation gate's `anchors` include the candidate's own `evidence`;
- entering `active`, every required gate holds a latest result of `pass`, from an evaluator that
  is not `self` and whose `session` is not the candidate producer's, at least one of them from an
  `oracle`, the `owner` or an `independent_model` (an `llm_judge` alone never activates, and
  `maturity`, a waiting period rather than a judgment, never vouches for the rest), and the
  `owner` gate judged by the owner and citing the decision (`ref: decision:<id>`);
- for P8 (`owner_on_activation`), the owner's pass sits on the activating record itself and on
  the record that first turns the candidate live: policy, security and authority are never
  automatic, whatever blanket decision exists.

Any fold error forces the returned `effect` to `shadow`: a consumer stops applying a candidate
whose history it cannot fold, so a malformed or contested revert fails closed.

**Class is the blast radius** (K2). A candidate's class is `max(kind, destination, content)`
(`effective_class`), and its declared `promotion_class` may be no lower; the reasons travel with
the refusal. `destination_class` takes the highest class whose allowlist
(`promotion-classes.json` `destinations.allow`) admits the repository and path, so an overlapping
entry can only raise it: P1 and P2 write one curated memory note,
`projects/<real project directory>/memory/<name>.md` in claude-config; P3 a `skills/<s>/SKILL.md`;
P4 a Muse recipe or coordinator prompt; P5 `muse/agent-routes.json`; P6 the scheduler; P7 one tool
or harness script, never gate, merge, token, tier, policy, hook, trust or learning-contract code.
A destination on no allowlist is P8, and so is any path with a protected segment
(`destinations.protected_segments`: `MEMORY.md`, `CLAUDE.md`, `AGENTS.md` and the other
auto-loaded instruction files, and Windows device names), in any case. An episodic candidate has
`destination: null` and writes nothing. `content_class` is a tripwire, not a proof: it escalates to
P8 on authority, permission or injection language (`content.patterns`) in the claim, the future
decision, the destination path, and every string of `context`, `scope` and `ext`, after NFKC
normalisation, removal of format characters, collapsing whitespace and casefolding. A broken
pattern fails closed to P8. Paraphrases can still evade it; the owner's per-promotion approval of
P8 and the reviewed PR of P1 notes are the real gate. `relpath` refuses `.git` segments, segments
ending in a dot or space (Windows strips them) and `~` (8.3 short names). A `would_apply` report
is checked the same way: its class is at least the destination's and its bytes' content class, its
bytes are at most 262144 bytes of UTF-8, and its `authority` is what the class requires (`required`
from the class's mode, the class's own decision with a live option for P1, P6 and P7, a
per-promotion approval rather than a class decision for P8, answered before the report, with its
ref and source), never what the report asserts. Paths are classed case-exactly, so the applier
refuses a path whose on-disk spelling differs from the classed one (a case or short-name alias), a
symlink or junction on any segment, and any write whose bytes do not hash to what the reviewer saw.

**Authority is resolved, never asserted** (K1). `effect` says whether the candidate's artifact is
on a live surface after the move: `shadow` means evaluated and shown, nothing written live. `live`
is legal only moving into `canary`, `probation`, `active` or `reinforced`, and above P0 the fold
checks it against the owner's answer: `fold(candidate, records, as_of, resolve)` takes an injected
resolver that maps a `decision:` ref to a `decision-resolution/v1` read from agent-hq
`origin/main` (an answer only in a working copy does not count). With no resolver nothing above
P0 goes live and no owner gate counts. `promotion-classes.json` holds the map as data:
`authority` names each class's decision (P1: `lp-p1-memory-autopromote`, which decides P1 notes
only; P6 and P7: `lp-p6-p7-owner-approval`; P2 to P5: none, so never live; P8: the owner's
approval of that one candidate, always), and `decisions` gives each answer option its meaning:
live or shadow, the exit bar (`exit_bars`, each target a floor or a ceiling: P1 needs 28 days in
shadow, 50 non-protected candidates judged, 0.90 precision and at most a 5% contradiction-or-revert
rate), approval (`none`, `per_promotion`, or `until_graduated` per `graduations`), whether a
protected candidate still needs the owner (`protected_approval`: yes for P1 options b and c, no
for d), the veto window in days, and the landing channel.

The owner's conditions hold on every live record, not only on activation. Each must carry
`authority` that resolves, is answered (an approval is never defaulted) no later than the record,
decides the candidate's class, and whose option permits live for it, with its exit bar in force
at that instant (`at <= record < until`). Whichever record turns the candidate live, and the
activating record, carry what the class requires: an owner gate whose `ref` resolves to an
answer meaning `approve` (per-candidate decisions answer keys `a`/`b`, so the meaning is
`option_label`: Approve or Decline, Allow or Veto) bound to this candidate (`subject.candidate`, and `subject.digest` when the owner
approved one exact version), or, once the class has graduated, a veto window (`veto: decision:<id>`)
bound to the candidate, opened during the stay it closes, running its full `veto_days` (a window
that defaulted early does not count), and not answered `veto`; a window that expired unanswered
after its days allows. Every installed live record (probation, active, reinforced) names where it
landed: `landed: pr:https://github.com/<owner>/<repo>/pull/<n>` in the destination's repository
for a PR channel. A class with no canary stage is never live in `canary`. Any owner gate, on any
record, counts only as such a resolved approval, and an evaluator that calls itself the owner on
an evaluation gate (owner-graded labels) counts as a grader but vouches for independence only when
its ref resolves the same way. The resolver measures exit bars with
`exit_bar_status(bar, measured)` and graduation with `graduation_status(rule, approved_at,
reverted_at, as_of)` (events after `as_of` never change it); `resolver_from(resolutions)` adapts
records a caller already trusts, which makes it exactly as trustworthy as whoever wrote them:
until the store's reader of agent-hq `origin/main` builds the resolutions, `--resolutions` is a
test and audit seam, not authority.

**Hold-out.** An experience's split is derived, never stored: `split_of(split_key)`, a salted
sha256 (`estate-experience/v1/split`) with a 20% hold-out, where `split_key` defaults to
`source.kind|source.key`; producers set it to group runs that must land on one side (one PR, one
finding cluster, one correction key). The first observation fixes an experience's `source.kind`,
`source.key` and split key: `fold_experiences` refuses later changes to these identity fields, so
an existing run never moves across the split. Optional `source.account` is producer-supplied
attribution (a 1-64 character string), not identity or authority; it may be added or corrected on
later observations without changing the experience ID or default split key. Outcome events
retain only source kind/key in `run`; consumers join `experience` for account attribution.
Offline evaluation and replay gates carry `holdout_digest` (sha256 of
the evaluated case ids, sorted and newline-joined), `training_excluded: true` and `anchors` (the
experiences the evaluated cases came from), which the fold checks against the candidate's
evidence. The replay evaluator computes all three; excluding a genome's `training_evidence` and
every case sharing a split key with the training evidence is its job, not the fold's.

**Replay evaluator** (`scripts/learning_eval.py`, W1). It never runs a variant: whoever runs the
baseline and the candidate records `eval-outputs/v1`, and the evaluator selects, grades and
compares. Selection is the hold-out separation: a case is on the side `split_of(case.split_key)`
gives; an anchored case's experience must be in the ledger and its split key must match; every
case built from the candidate's `evidence` or its genome's `training_evidence`, and every case
sharing a split key with that evidence, is dropped; the genome is exactly the one the candidate
names or the candidate outputs ran as (`variant_ref: gen:<id>`); and evidence missing from the
ledger refuses the run (exclusion that cannot be proven is not claimed). A re-worded copy of a
training run is caught only if it keeps the run's split key. Deterministic oracles grade first (`exact`,
`contains_all`, `contains_none`, `regex`, `set_match`, `ranked_recall`, `abstain`, `numeric`);
an output without the field an oracle reads fails rather than passing vacuously. `set_match` may
also name `forbidden_items` the output must not contain (with or without `expected_items`). A `judge` case
takes its grade from `eval-labels/v1`, whose evaluator is never `self`, never `oracle` and never
the candidate's or genome producer's session, and demotes the run's tier and gate evaluator from
`oracle` to that evaluator's kind. Pairs are compared case by
case by case (wins, losses, ties, an exact two-sided sign test reported in `results`; the
verdict and the gate use the one-sided `sign_p`) with breakdowns by memory category and
layer, retrieval recall@k and MRR, and mean cost. The verdict is `pass` when at least `min_cases`
distinct inputs (`input_ref` and oracle; clones count once) were evaluated, the pass-rate delta is
at least `min_delta` and the one-sided exact sign test on the discordant pairs is under
`max_sign_p`; fewer cases is `insufficient`, which emits no gate. The defaults are each gate's
pinned `eval_minima` in `promotion-classes.json` (20, 0, 0.05, from the 2026-10-08 statistics
audit: `max_losses = 0` failed real improvements more often as n grew), and the fold re-checks a
passing gate's own `metrics` (`cases`, `delta`, `wins`, `losses`, `anchored`) against them,
computing the sign test itself, so a loosened policy never moves a candidate. The policy is part of the
run id and of the gate's `metrics` and `summary`, so a loosened gate is visible as one. Only a hold-out run emits a
gate (`offline_eval`, `replay` or `retrieval_regression`), validated against `eval-run/v1` before
it is returned. `schemas/learning/examples/memory-eval/` is a synthetic suite covering the five
LongMemEval-V2 categories across the extraction, retrieval and behavioural layers, with a
training leak and a cluster leak the evaluator must drop.

Regex compilation and matching run in an isolated Python worker (`-I -S`) with a two-second
deadline and a one-second cleanup grace. Its stdout reply and stderr diagnostics each have a
4 KiB capture quota, enforced while reading; output overflow, timeout, startup failure and
malformed or duplicate-member JSON refuse the evaluation without writing a report. The run ID
binds the worker source SHA-256 and all four execution budgets as well as the selected case
contracts and role-labelled baseline/candidate evidence. Changing that execution contract
therefore changes the run ID even when the hold-out membership and measured results agree.

**Receipts, not claims** (K3). The path to live carries `promotion-receipt/v1` receipts, written
by the applier or the store, never by the learner: `installed` (the destination repository, merge
commit, path and blob sha256 on `origin/main`), `observed` (an attributed use), `matured` (a window
of at least `maturity_days` with no attributed regression) and `reverted`. `receipt_status` counts a
receipt only against a live record of the folded chain that entered an installed state, at the
candidate's exact destination repository and path, issued by someone other than the learner
(its producer's session and lane differ from the candidate's); observed, matured and reverted
count only after that install, and a revert inside a maturity window voids it. The fold sees
records, not git: that the commit is on the destination's `origin/main` and the blob hashes to
`blob_sha256` is the store's verification (L3) before it admits a receipt. `learning_metrics` resolves authority from the dataset's
`decision-resolution/v1` records, and `promoted` (with revert rate and time to learn) counts
verified installs, never entry into `active`; `activated` counts entry into `active`, shadow
included. The maturity and owner gates are producible: `learning_promote.py --gates` takes a
matured receipt as the maturity gate (`ref: receipt:`) and an answered per-candidate decision as
the owner gate (pass on Approve, fail on Decline), and `--mature` produces a shadow candidate's
maturity gate from the clock once probation has run its window (`--regressed` fails it).

**Commit, then draw** (K3, attack E). `split_of`'s default salt is a public constant, so a producer
who chooses split keys can grind them into the hold-out (46 of 200 in the red-team run), and a
single-user host cannot hide a salt from its own agents. So the order is reversed: the candidate
(with its evidence and genome) is committed first, and the split is drawn afterwards with a public
beacon fixed after that commit, such as a later agent-hq `main` commit
(`learning_eval.py --salt-source agent-hq@<sha> --salt-at <when it was fixed>`). The beacon string
is the salt, so anyone can recompute the split. A beaconed hold-out admits only cases anchored to
an experience whose `at` is no later than the draw (an unanchored key, or one created after the
beacon was published, could have been ground against it), and one case per distinct input, so
the gate's `cases`, `wins`, `losses` and `delta` are over distinct inputs and clones cannot
inflate the sign test. The fold also requires the gate's counts to be integers in range and
coherent (`wins + losses <= cases`, `anchored <= cases`, distinct anchors <= `anchored`, and
`delta = (wins - losses) / cases`). A hold-out gate, passing or failing (a split ground to force a
fail is a denial lever), names its `salt_draw` (`source`, `at`), and the fold refuses a gate with
none or one drawn at or before the candidate's `at`. A candidate built from a genome names it in
`genome` (the genome lists the candidate back); the fold refuses its anchored gates without that
genome, so allocate the genome id before staging the candidate. The fold checks the order only: that the source is the first beacon after the commit (no
shopping among later commits), and that the candidate's own commit time is the store's import
time rather than the self-reported `at`, are the store's checks (L3). The draw must also follow
the genome's `at` and precede the gate's. Until the store binds those times, the fold closes
attack E against reusing the public salt, not against a writer who back-dates its own records.

```powershell
py -3 scripts\learning_eval.py --cases <cases.jsonl> --baseline <outputs.json> --candidate-outputs <outputs.json> --candidate <lc.json> --experiences <experiences.jsonl> [--genome <gen.json>] [--labels <labels.json>...] [--split holdout|dev] [--gate offline_eval|replay|retrieval_regression]
```

Exit 0 pass, 1 fail, 3 insufficient, 2 refused.

**Promotion-record generation** (`scripts/learning_promote.py`, W2). Given a candidate, its
promotion records and the gate results of its current stay (raw gate results or `eval-run/v1`
reports), it writes the record that moves the candidate to the next state on its class's path:
`candidate` to `evaluating` (P0 straight to `active`); `evaluating` to `canary` or `probation`
once every evaluation gate is present; `canary` to `probation` on its canary result; `probation`
to `active` on maturity (and the owner's pass where the class needs it). Only passes the fold
would count move a candidate forward (never the learner's, `self` or an LLM judge alone), since
an evaluation gate recorded too early would strand the candidate in probation. A failed gate
before activation (as a candidate, while evaluating, in canary or in probation) moves to `rejected`. Every generated move is shadow;
a live candidate, reverts, reinforcement, supersession and decay are never generated, since they
need blame, judgment or the owner. Run reports are accepted only for this candidate (and the
genome it names). Gates are stored sorted and the id is derived from the move, so a retry with
the same `--at`, producer and reason is byte-identical and the fold counts it once. The generator
refuses times after now and returns a record only after folding the chain with it appended.

```powershell
py -3 scripts\learning_promote.py --candidate <lc.json> --records <promotion records.jsonl> --gates <gate or eval-run json>... --lane <lane> --session <session>
```

**Variant archive** (`scripts/learning_archive.py`, W3). Every `candidate-genome/v1` stays in the
archive, linked by `parent_genome` into a tree (orphans become roots and cycles are reported, never
followed), so a dominated variant can still parent a better one. Nothing is reduced to one
number: `schemas/learning/objectives.json` gives each objective its direction (correctness and
reliability up; cost, latency, owner intervention and reverts down), a genome is compared only
when it measured every objective asked for, and the frontier is the set no other such genome
dominates. Parents for the next generation are frontier members ranked by NSGA-II crowding
distance, so the extremes and the sparse regions come first. The `learning-archive/v1` report lists
each genome (parent, depth, children, layers, objectives, `frontier`, evaluation ref), the
roots, the frontier, the unmeasured genomes, the best genome per objective and the chosen parents.

```powershell
py -3 scripts\learning_archive.py <genomes.json|jsonl>... [--objectives correctness,cost] [--parents 4]
```

**Procedural and system evals** (W2). A procedural case (`layer: procedural`, oracle
`procedure`) replays a proposed skill on a historical task it was not generated from: the
recorded output carries `completed`, `turns` and `recovered`, and the case passes when the run
completed, within `max_turns` when set, and recovered from its injected failure when
`require_recovery` is set. The run's `results.procedural` reports completion rate (an errored run did
not complete), mean turns over completed runs, recovery rate over the cases that require recovery, and mean
cost per variant. A system comparison (`scripts/learning_system.py`)
compares runs labelled with the candidate (`variant: gen:<id>`, which must be the
genome the candidate names) and the baseline, leaving out runs whose ids are
the candidate's or genome's training evidence. A run's `started_at` (its end `at` when no start is recorded)
and `observed_at` must be at or after the later
of the candidate's and supplied genome's `at` (the candidate's alone without a genome). Historical
runs do not meet arm minima; a historical-only comparison is `insufficient` and emits no gate.
The report ID binds the evaluator revision and normalized UTC cutoff. These are checks on claimed
source times in the folded latest observation, not immutable experiment assignment or execution
receipts. The cutoff is artifact creation time, not canary-entry time. Re-observations can alter
source timestamps, and neither timestamps nor matching labels authenticate cohort membership.
Until trusted assignment and execution resolution exists (#520/#517), every report declares
`evidence_scope: observational` and emits `gate: null`, including `pass` and `fail`. Local assignment
labels, joins and claimed receipts cannot upgrade that scope. Legacy reports without the scope
field remain readable for archival compatibility, but the promotion generator refuses all
`system-run/v1` reports, and both the generator and lifecycle fold refuse extracted canary gates
with a `system-run:` reference. Field omission cannot restore their promotion eligibility.
A run's `variant` is fixed by its first observation, like its split key. Each arm reports success
(`experience_succeeded`, the one success definition), maturity, clean and revert rates,
regressions, triage precision, owner-correction rate and cost. The verdict is an observational
non-regression comparison: with
at least `min_runs` (20) runs and `min_matured` (10) matured runs per arm (reverts are only known
once runs mature, so an unmatured arm is `insufficient`, never a silent pass), the candidate passes
when success has not fallen, and reverts and owner corrections have not risen, beyond the policy's
tolerances (0 by default). A pass is neither proof of improvement nor canary authorization. CLI
exit codes remain 0 (observational pass), 1 (observational regression), 2 (refused input) and 3
(insufficient comparison). See `docs/LEARNING_SYSTEM_EVIDENCE.md` for the compatibility boundary
and the remaining trusted-store work.

```powershell
py -3 scripts\learning_system.py --experiences <experiences.jsonl>... --candidate <lc.json> --baseline-variant <ref> --candidate-variant gen:<id> [--min-runs 20]
```

**Suite conventions.** A *recipe-replay* suite (`suite: recipe-replay-<recipe>`, `layer:
procedural`, `category: task`) has one case per historical lens job. Its `experience` is that
job's experience (so `split_key` is the job's), and its `input_ref` is the job spec to re-run
(`muse-job:<lane>/<wave>/<job>`, carrying repo, base SHA and lens variables). Its oracle is
`set_match`, with `expected_items` holding the location keys of findings triage confirmed (which
the variant must still report) and `forbidden_items` holding those it refuted (which it must no
longer report). A location key is `<path>#L<line // 40>` with the path normalised as the ledger does (lower case,
forward slashes); keys are compared verbatim, and a key that lands in both lists makes the case
uninformative, so the builder drops it.
Both arms re-run the job at the same base, so runtime drift is shared; neither replays
historical output. A *skill-procedure* suite (`suite: skill-procedure-<skill>`) has one case per
historical run of the procedure. Its `input_ref` is that run's task, and its oracle is
`procedure`, with `max_turns` and, where the run hit a failure, `require_recovery`. In both, the
cases come from the hold-out side of the experience split, and the candidate's `evidence` (the
dev-side runs the recipe or skill was written from) is excluded by the evaluator.

**One outcome stream** (K4). `scripts/learning_outcomes.py` projects experience observations in
`observed_at` order into immutable `outcome-event/v1` versions per run, starting at 1 and chained
by `supersedes`. Only changes to `outcome`, triage `verdicts`, owner `corrections`, `failure_keys`,
`variant` or routing metadata (`repo`, `task_kind`, `recipe`, `runtime`, `model`) emit a version; source, split-key and variant drift are skipped and reported using
the experience fold's refusal rules. `read_since` reads strictly after a durable cursor
(`observed_at`, `id`), ordered by UTC instant then id, and returns the advanced cursor for replay.
All three reducers consume the latest version per run: `posterior` gives the Muse coordinator's
Beta(1 + confirmed + successful clean merges, 1 + refuted + reverted-or-regressed runs) per repo
and recipe. A merge adds positive outcome evidence only after its 7-day maturity is known and
`success` remains true. An explicit regression adds one negative outcome contribution immediately;
a run that is both regressed and reverted still contributes only one. Within each run, duplicate
triage signals are counted once per `(kind, ref, signal)`, including copies with different optional
metadata; distinct refs or signals remain separate. Observational system-comparison precision uses
the same deduplication. `lesson_eligible` selects matured runs or runs with owner
corrections; `recurrences` finds correction or failure keys shared by more than one run. A late
reversion replaces the earlier clean merge contribution in every consumer, rather than counting
the run twice. `project <experiences...> [--out FILE]` writes JSONL (stdout by default), and
`posterior --events FILE --repo R --recipe X` reads it; a refusal exits 2 with a JSON error on stderr.
Projection is whole-history, and `observed_at` is the producer's clock, not an ingestion offset: an
observation that arrives later with an earlier `observed_at` renumbers the run's later versions on
the next projection, and an incremental reader whose cursor is past it never sees it. Until the
stream gains a log offset (#511), a consumer re-reads the whole stream (the reducers are cheap and
deterministic) rather than trusting a cursor across a re-projection. After changing the projection's
deduplication policy, rebuild from the complete experience history and replace the derived stream;
old events contain aggregate verdict counts and cannot be deduplicated without those observations.

**Retiring a consolidated single** (cc#835). `probation -> merged` joins `evaluating -> merged`
and `candidate -> merged`, so a single (typically a protected P1 owner correction) that reached
probation before its consolidation was admitted can still retire into it. `merged` is not
live-capable, so a merge out of a live probation folds to `effect: shadow` and the applier removes
the installed note in that move, guarded by the expected hash. `merged_into` names the superseder;
that it is admitted, of a class no lower than the single's, and (for a protected single) carries
a counted owner pass is L2's and the store's check, since the fold sees one candidate.

**The contract bundle** (K5). `scripts/learning_bundle.py build` writes the versioned
`schemas/learning/BUNDLE.json`: every top-level `schemas/learning/*.json` file except the manifest
itself, plus `scripts/learning_contracts.py`, in sorted repository-relative POSIX order. Each file
is SHA-256 hashed after normalising CRLF to LF; the bundle digest is SHA-256 of the UTF-8 bytes of
the sorted `path<TAB>sha256<LF>` lines. Consumers pin the value printed by `digest` and use
`verify --vendored DIR` (with repeated `--map REL=VENDORED_REL` for renamed paths) to compare their
copies against the manifest and report drift. `check` guards the committed manifest against
contract edits, additions and removals. The synthetic `schemas/learning/compat/accept/` and
`reject/` fixtures pin valid records for every schema and invalid records with expected errors;
a fixture whose expected validation changes is a breaking contract change: run `build --bump`
and announce it on the learning-plane bus. Never edit a fixture to make a red test green without
that version bump and announcement.

**Trust limits, stated rather than implied.** Records are written by agents, so an evaluation gate
is an attestation the fold checks for consistency, not proof: evaluator identity is still
self-reported (the session rule stops accidental self-evaluation, not a dishonest writer), and
a hold-out split is only as unaimable as its beacon: the fold checks that it was drawn after the
candidate, the store that it was the first beacon after it. Authority is resolved rather than asserted, so its strength is the resolver's: once the store
builds resolutions from agent-hq `origin/main`, a record can no longer claim an answer the owner
did not give. What makes an evaluation gate checkable is its `ref`: an `eval-run:` report
can be re-run. Memory refs use the journal's spelling, `memory:<project>/<name>.md`, so every lane
joins on one string.

**Changing a contract.** Additive optional fields keep `/v1`; renaming, removing or tightening a
field is `/v2`. Every change is announced on the learning-plane bus thread, and
`tests/test_learning_contracts.py` pins the data files to the shared enums and this section's
field lists to the schemas.
