#!/usr/bin/env python3
"""Run the conformance audit over every estate repository at its remote default branch.

For each repository the sweep asks the remote for its default-branch commit, fetches that commit's
objects without moving any ref, writes the auditable files to a temporary folder and runs
``estate_conformance.py`` there. A working checkout is never audited: it may be stale or hold
someone's unfinished work, and nothing in it is changed.

The report (``<out>/<as-of>.json``, schema ``estate-sweep/1``) holds every repository's findings and,
against the newest earlier report that audited the same repository, what is new and what is resolved.
A repository that could not be audited is listed as ``failed``, never as clean. A second run on the
same day adds to that day's report: it replaces the rows it audited and keeps the others.

Repositories come from a registry (``--registry``, the agent-hq ``registry/estate.json`` schema) and
from ``--repo ID=PATH``. Local paths and private names belong in those arguments, never in this file.

Exit 0: every repository was audited (findings or not). Exit 1: at least one failed. Exit 2: nothing
was audited, or the arguments are unusable.
"""

from __future__ import annotations

import argparse
from collections import Counter
from concurrent.futures import ThreadPoolExecutor
from datetime import date
import importlib.util
import json
import os
from pathlib import Path
import platform
import posixpath
import re
import signal
import subprocess
import sys
import tempfile

SCHEMA = "estate-sweep/1"
HERE = Path(__file__).resolve().parent
AUDIT = HERE / "estate_conformance.py"
_SPEC = importlib.util.spec_from_file_location("estate_conformance", AUDIT)
conformance = importlib.util.module_from_spec(_SPEC)
_SPEC.loader.exec_module(conformance)

GIT_TIMEOUT = 300
AUDIT_TIMEOUT = 900
REPORT_NAME = re.compile(r"^\d{4}-\d\d-\d\d\.json$")
SHA = re.compile(r"^[0-9a-f]{40,64}$")
GIT_REDIRECTS = frozenset(
    {
        "GIT_DIR",
        "GIT_WORK_TREE",
        "GIT_COMMON_DIR",
        "GIT_INDEX_FILE",
        "GIT_OBJECT_DIRECTORY",
        "GIT_ALTERNATE_OBJECT_DIRECTORIES",
        "GIT_NAMESPACE",
    }
)


class SweepError(Exception):
    """The sweep's arguments or one repository cannot be used; the message says why."""


def run(command: list[str], timeout: float, env: dict, stdin: bytes = b"") -> tuple:
    """Exit code, stdout and stderr, through files: a child that outlives a timeout blocks no pipe."""
    with (
        tempfile.TemporaryFile() as given,
        tempfile.TemporaryFile() as out,
        tempfile.TemporaryFile() as err,
    ):
        given.write(stdin)
        given.seek(0)
        process = subprocess.Popen(
            command,
            stdin=given,
            stdout=out,
            stderr=err,
            env=env,
            start_new_session=os.name != "nt",
        )
        try:
            process.wait(timeout)
        except subprocess.TimeoutExpired:
            _kill_tree(process)
            raise
        out.seek(0)
        err.seek(0)
        return process.returncode, out.read(), err.read()


def _kill_tree(process: subprocess.Popen) -> None:
    try:
        if os.name == "nt":
            subprocess.run(
                ["taskkill", "/PID", str(process.pid), "/T", "/F"],
                stdin=subprocess.DEVNULL,
                stdout=subprocess.DEVNULL,
                stderr=subprocess.DEVNULL,
                timeout=30,
            )
        else:
            os.killpg(process.pid, signal.SIGKILL)
    except (OSError, subprocess.SubprocessError):
        pass
    process.kill()


def git(repo: Path, *args: str, stdin: bytes = b"") -> bytes:
    # no inherited GIT_DIR or the like, and no local replacement object in place of a real one
    env = {k: v for k, v in os.environ.items() if k not in GIT_REDIRECTS}
    env.update(
        GIT_TERMINAL_PROMPT="0", GCM_INTERACTIVE="never", GIT_NO_REPLACE_OBJECTS="1"
    )
    try:
        code, out, err = run(["git", "-C", str(repo), *args], GIT_TIMEOUT, env, stdin)
    except (OSError, subprocess.SubprocessError) as exc:
        raise SweepError(f"git {args[0]}: {type(exc).__name__}") from exc
    if code:
        lines = err.decode("utf-8", "replace").strip().splitlines()
        raise SweepError(f"git {args[0]}: {lines[-1] if lines else 'failed'}")
    return out


def remote_head(repo: Path) -> str:
    """The remote default branch's commit, its objects fetched; no ref or FETCH_HEAD is written."""
    if git(repo, "rev-parse", "--show-prefix").strip():
        raise SweepError("the configured path is inside another repository")
    commit = None
    for line in git(repo, "ls-remote", "origin", "HEAD").decode().splitlines():
        sha, _, ref = line.partition("\t")
        if ref == "HEAD" and SHA.match(sha):  # the pattern also matches refs/x/HEAD
            commit = sha
    if commit is None:
        raise SweepError("the remote names no default branch")
    try:
        git(repo, "cat-file", "-e", f"{commit}^{{tree}}")
    except SweepError:
        git(
            repo,
            "fetch",
            "--quiet",
            "--no-tags",
            "--no-write-fetch-head",
            "--no-auto-maintenance",
            "--no-recurse-submodules",
            "--no-prune",
            "--refmap=",
            "origin",
            "HEAD",
        )
        git(repo, "cat-file", "-e", f"{commit}^{{tree}}")
    return commit


def blobs(repo: Path, wanted: list[tuple[str, int]]) -> list[bytes]:
    """The contents of the named blobs, given as (object id, size)."""
    if not wanted:
        return []
    request = "".join(f"{sha}\n" for sha, _ in wanted).encode()
    data = git(repo, "cat-file", "--batch", stdin=request)
    bodies, position = [], 0
    for sha, size in wanted:
        header = f"{sha} blob {size}\n".encode()
        start = position + len(header)
        if data[position:start] != header or len(data) <= start + size:
            raise SweepError(f"git cat-file: unexpected object for {sha}")
        bodies.append(data[start : start + size])
        position = start + size + 1
    return bodies


def declared_todo(bodies: list[bytes]) -> set[str]:
    """Paths the tier files name as ``human_todo``: the audit reads that file whatever its type."""
    named = set()
    for body in bodies:
        try:
            data = json.loads(conformance.decode(body) or "")
        except ValueError:
            continue  # the audit reports an unreadable tier file itself
        rel = data.get("human_todo") if isinstance(data, dict) else None
        if isinstance(rel, str) and rel.strip():
            named.add(posixpath.normpath(rel.strip().replace("\\", "/")))
    return named


def export(repo: Path, commit: str, target: Path) -> int:
    """Write the files the audit reads. A link becomes a file holding its target, as git does here."""
    tree = {}
    for entry in git(repo, "ls-tree", "-r", "-l", "-z", commit).split(b"\0"):
        meta, _, raw = entry.partition(b"\t")
        if raw and meta.split()[1] == b"blob":
            _mode, _kind, sha, size = meta.decode().split()
            tree[raw.decode("utf-8", "surrogateescape")] = (sha, int(size))
    limit = conformance.MAX_BYTES
    tiers = [tree[rel] for rel in conformance.TIER_FILES if rel in tree]
    named = declared_todo(blobs(repo, [tier for tier in tiers if tier[1] <= limit]))
    wanted = {
        rel: found
        for rel, found in tree.items()
        if rel in named
        or (
            conformance.kind_of(rel)
            and not {part.lower() for part in rel.split("/")[:-1]}
            & conformance.SKIP_DIRS
        )
    }
    root = target.resolve()
    small = {rel: found for rel, found in wanted.items() if found[1] <= limit}
    for rel, body in zip(small, blobs(repo, list(small.values()))):
        _write(root, rel, body, len(body))
    for rel in wanted.keys() - small.keys():
        _write(root, rel, b"", wanted[rel][1])  # the audit reports it as too large
    return len(wanted)


def _write(root: Path, rel: str, body: bytes, size: int) -> None:
    path = (root / rel).resolve()
    if root not in path.parents or ":" in rel:
        raise SweepError(f"path {rel!r} cannot be written on this host")
    try:
        path.parent.mkdir(parents=True, exist_ok=True)
        # "x": two names this file system folds into one fail, they never hide each other
        with open(path, "xb") as handle:
            handle.write(body)
            handle.truncate(size)
        if not path.is_file() or path.stat().st_size != size:  # a device name
            raise OSError("not stored")
    except OSError as exc:
        raise SweepError(f"cannot write {rel!r}: {type(exc).__name__}") from exc


def run_audit(folder: Path, as_of: date) -> dict:
    command = [sys.executable, str(AUDIT), str(folder), "--json", "--no-git"]
    command += ["--as-of", as_of.isoformat()]
    try:
        code, out, err = run(
            command, AUDIT_TIMEOUT, {**os.environ, "PYTHONIOENCODING": "utf-8"}
        )
    except (OSError, subprocess.SubprocessError) as exc:
        raise SweepError(f"audit: {type(exc).__name__}") from exc
    if code not in (0, 1):
        lines = err.decode("utf-8", "replace").strip().splitlines()
        raise SweepError(lines[-1] if lines else f"audit: exit code {code}")
    try:
        report = json.loads(out.decode("utf-8"))
    except ValueError as exc:
        raise SweepError("audit: unreadable report") from exc
    if not isinstance(report, dict) or report.get("schema") != conformance.SCHEMA:
        raise SweepError("audit: unexpected report schema")
    return report


def sweep_one(name: str, path: Path, as_of: date) -> dict:
    row = {"id": name, "status": "failed", "commit": None, "error": None}
    try:
        if not path.is_dir():
            raise SweepError("no checkout at the configured path")
        row["commit"] = remote_head(path)
        with tempfile.TemporaryDirectory(prefix="estate-sweep-") as tmp:
            row["files_exported"] = export(path, row["commit"], Path(tmp))
            report = run_audit(Path(tmp), as_of)
        for key in ("findings", "allowed", "counts", "files_scanned"):
            row[key] = report[key]
        for finding in report["findings"]:
            finding_key(finding)  # a malformed one fails here, not in the comparison
        row["files_skipped_large"] = report["files_skipped_large"]
        row["status"] = "frozen" if report["frozen"] else "audited"
    except SweepError as exc:
        row["error"] = str(exc)
    except Exception as exc:  # one repository never takes the others down
        row["error"] = f"internal error: {exc!r}"
    return row


def finding_key(finding: dict) -> tuple:
    """A finding's identity across weeks: its line number may move."""
    return (
        finding["rule"],
        finding["path"],
        finding["excerpt"] or finding["detail"],
    )


def surplus(findings: list[dict], others: list[dict]) -> list[dict]:
    """The findings that ``others`` does not hold, counting repeats."""
    left = Counter(finding_key(f) for f in others)
    extra = []
    for finding in findings:
        key = finding_key(finding)
        if left[key]:
            left[key] -= 1
        else:
            extra.append(finding)
    return extra


def read_report(path: Path) -> dict | None:
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None
    return data if isinstance(data, dict) and data.get("schema") == SCHEMA else None


def earlier_reports(out: Path, as_of: date) -> list[dict]:
    """Earlier readable reports, newest first."""
    names = [p for p in out.glob("*.json") if REPORT_NAME.match(p.name)]
    names = sorted((p for p in names if p.stem < as_of.isoformat()), reverse=True)
    return [report for report in map(read_report, names) if report]


def compare(row: dict, earlier: list[dict]) -> None:
    """Add ``compared_with``, ``new`` and ``resolved`` against the last audit of this repository.

    A frozen repository was not audited, so it neither compares nor serves as a baseline.
    """
    row.update(compared_with=None, new=None, resolved=None)
    if row["status"] != "audited":
        return
    for report in earlier:
        for old in report["repositories"]:
            if old["id"] == row["id"] and old["status"] == "audited":
                row["compared_with"] = report["as_of"]
                row["new"] = surplus(row["findings"], old["findings"])
                row["resolved"] = surplus(old["findings"], row["findings"])
                return


def merge_same_day(report: dict, before: dict) -> None:
    """Keep the rows of an earlier run today that this run did not audit."""
    rows = {row["id"]: row for row in before["repositories"]}
    for row in report["repositories"]:
        old = rows.get(row["id"])
        if row["status"] == "failed" and old and old["status"] != "failed":
            rows[row["id"]] = {**old, "rerun_error": row["error"]}
        else:
            rows[row["id"]] = row
    report["repositories"] = [rows[name] for name in sorted(rows)]
    for key in ("not_on_this_host", "skipped"):
        report[key] = sorted({*report[key], *before[key]} - rows.keys())


def registry_repositories(path: Path, host: str) -> tuple[dict[str, Path], list[str]]:
    """The registry's repositories with a checkout on this host, and the ids of those without."""
    try:
        rows = json.loads(path.read_text(encoding="utf-8"))["repositories"]
        here, elsewhere = {}, []
        for entry in rows:
            if entry["id"] in here or entry["id"] in elsewhere:
                raise ValueError(f"{entry['id']} is listed twice")
            local = entry["paths"].get(host)
            if local:
                here[entry["id"]] = Path(local)
            else:
                elsewhere.append(entry["id"])
    except (OSError, ValueError, KeyError, TypeError, AttributeError) as exc:
        raise SweepError(f"registry {path} is unusable: {exc!r}") from exc
    return here, elsewhere


def select(args) -> tuple[dict[str, Path], list[str]]:
    chosen, elsewhere = {}, []
    if args.registry:
        chosen, elsewhere = registry_repositories(args.registry, args.host)
    for item in args.repo:
        name, separator, path = item.partition("=")
        if not (name and separator and path):
            raise SweepError(f"--repo takes ID=PATH, not {item!r}")
        if name in chosen:
            raise SweepError(f"repository {name!r} is named twice")
        chosen[name] = Path(path)
    unknown = sorted(set(args.skip) - set(chosen) - set(elsewhere))
    if unknown:
        raise SweepError(f"--skip names no known repository: {', '.join(unknown)}")
    chosen = {name: path for name, path in chosen.items() if name not in args.skip}
    if not chosen:
        raise SweepError("no repository to audit: pass --registry or --repo")
    return chosen, sorted(set(elsewhere) - set(args.skip))


def severities(findings: list[dict]) -> str:
    return " ".join(
        f"{level} {sum(f['severity'] == level for f in findings)}"
        for level in conformance.SEVERITY_ORDER
    )


def summary(report: dict) -> str:
    rows = report["repositories"]
    audited = [r for r in rows if r["status"] == "audited"]
    failed = [r for r in rows if r["status"] == "failed"]
    everything = [f for r in audited for f in r["findings"]]
    lines = [
        f"estate sweep {report['as_of']} (tool {report['tool_commit'] or 'unknown'}): "
        f"{len(audited)} audited, {len(rows) - len(audited) - len(failed)} frozen, "
        f"{len(failed)} FAILED; {severities(everything)}"
    ]
    lines += [f"  FAILED  {r['id']}: {r['error']}" for r in failed]
    lines += [
        f"  RERUN FAILED  {r['id']}: {r['rerun_error']}; today's earlier audit is kept"
        for r in rows
        if r.get("rerun_error")
    ]
    for row in audited:
        if row["compared_with"]:
            change = (
                f"; new {len(row['new'])}, resolved {len(row['resolved'])} "
                f"since {row['compared_with']}"
            )
        else:
            change = "; first audit"
        if row["files_skipped_large"]:
            change += f"; {len(row['files_skipped_large'])} file(s) too large to scan"
        if row["findings"] or row["resolved"] or row["files_skipped_large"]:
            lines.append(f"  {row['id']}: {severities(row['findings'])}{change}")
    if report["not_on_this_host"]:
        lines.append(f"  not on this host: {', '.join(report['not_on_this_host'])}")
    if report["skipped"]:
        lines.append(f"  skipped by request: {', '.join(report['skipped'])}")
    return "\n".join(lines)


def tool_commit() -> str | None:
    try:
        return git(HERE, "rev-parse", "HEAD").decode().strip()
    except SweepError:
        return None


def save(out: Path, report: dict) -> Path:
    out.mkdir(parents=True, exist_ok=True)
    final = out / f"{report['as_of']}.json"
    partial = final.with_suffix(f".{os.getpid()}.partial")
    partial.write_text(json.dumps(report, indent=1), encoding="utf-8")
    os.replace(partial, final)
    return final


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    parser.add_argument("--registry", type=Path, help="agent-hq registry/estate.json")
    parser.add_argument(
        "--host",
        default=platform.node(),
        help="registry paths key (default: this host)",
    )
    parser.add_argument(
        "--repo",
        action="append",
        default=[],
        metavar="ID=PATH",
        help="also audit the repository checked out at PATH (repeatable)",
    )
    parser.add_argument(
        "--skip", action="append", default=[], metavar="ID", help="leave one out"
    )
    parser.add_argument(
        "--out",
        type=Path,
        default=Path.home() / ".estate" / "conformance",
        help="folder of the dated reports (default: ~/.estate/conformance)",
    )
    parser.add_argument("--as-of", type=date.fromisoformat, default=None)
    parser.add_argument("--jobs", type=int, default=4, help="repositories at once")
    args = parser.parse_args(argv)
    as_of = args.as_of or date.today()
    try:
        chosen, elsewhere = select(args)
    except SweepError as exc:
        print(f"sweep: {exc}", file=sys.stderr)
        return 2
    with ThreadPoolExecutor(max(1, args.jobs)) as pool:
        rows = list(
            pool.map(lambda item: sweep_one(*item, as_of), sorted(chosen.items()))
        )
    earlier = earlier_reports(args.out, as_of)
    for row in rows:
        compare(row, earlier)
    report = {
        "schema": SCHEMA,
        "as_of": as_of.isoformat(),
        "tool_commit": tool_commit(),
        "repositories": rows,
        "not_on_this_host": elsewhere,
        "skipped": sorted(args.skip),
    }
    before = read_report(args.out / f"{report['as_of']}.json")
    if before:
        merge_same_day(report, before)
    path = save(args.out, report)
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(errors="replace")
    print(summary(report))
    print(f"report: {path}")
    failed = sum(row["status"] == "failed" for row in rows)
    return 2 if failed == len(rows) else int(failed > 0)


if __name__ == "__main__":
    sys.exit(main())
