"""Run the deny-floor smoke matrix with its static cases spread over every core.

`templates/hooks/smoke_test.py` starts one dispatcher process per case, one after another: 2,057 of
its cases, and about nine tenths of its time, are the static command matrix. This runs the same
suite from the same file and only changes how those cases wait. Each is started ahead of its turn
on a pool, and `run_smoke` takes the answers in its own order, so the output, the accounting and
the exit code are its own. Every other section still runs one case at a time, after the matrix.

It lives here, not in smoke_test.py, because that file is vendored floor text: repositories carry
copies whose bytes the audit compares (SPECS §1).

    python scripts/smoke_parallel.py [--jobs N]
"""

from __future__ import annotations

import argparse
from concurrent.futures import ThreadPoolExecutor
import importlib.util
import os
from pathlib import Path

SMOKE = Path(__file__).resolve().parents[1] / "templates" / "hooks" / "smoke_test.py"


def load_smoke():
    spec = importlib.util.spec_from_file_location("smoke_test", SMOKE)
    if spec is None or spec.loader is None:
        raise RuntimeError(f"unable to load {SMOKE}")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def start_static_cases(smoke, pool) -> None:
    """Queue every static case, and give `run_smoke` each answer when it asks for that case.

    `run_smoke` asks for the static cases first and in order. A call that is not the next one
    means it changed, so it stops the run rather than hand over another case's answer.
    """
    run_case = smoke.run_case
    cases = [(command, tier, flags) for command, tier, flags, _ in smoke.CASES]
    answers = [pool.submit(run_case, *case) for case in cases]
    turn = iter(zip(cases, answers))

    def next_answer(*args, **kwargs):
        case, answer = next(turn)
        if args != case or kwargs:
            raise RuntimeError(f"run_smoke asked for {args!r}, expected {case!r}")
        if case is cases[-1]:
            smoke.run_case = (
                run_case  # the matrix is over: later sections run their own
            )
        return answer.result()

    smoke.run_case = next_answer


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    parser.add_argument("--jobs", type=int, default=os.cpu_count() or 1)
    jobs = parser.parse_args(argv).jobs
    smoke = load_smoke()
    pool = ThreadPoolExecutor(max(jobs, 1))
    try:
        start_static_cases(smoke, pool)
        smoke.main()  # exits 0 or 1 itself
    finally:
        pool.shutdown(cancel_futures=True)
    return 1  # it returned without a verdict


if __name__ == "__main__":
    raise SystemExit(main())
