"""Zero-dependency stdlib parallel unittest runner with LPT chunk scheduling.

    python3 -B engines/library/run_tests.py
    python3 -B engines/library/run_tests.py -s engines/library/tests -p 'test_*.py' -j 4

Discovers tests identically to ``python3 -m unittest discover``, distributes
work across isolated worker processes (each with its own TMPDIR), verifies
the exact total test count matches discovery, and fails closed on any failure,
error, unexpected success, worker crash, or empty suite.
"""
from __future__ import annotations

import argparse
import atexit
from concurrent.futures import ProcessPoolExecutor, as_completed
import contextlib
import fnmatch
import io
import math
import multiprocessing
import os
from pathlib import Path
import shutil
import sys
import tempfile
import time
import unittest

DEFAULT_START_DIR = Path(__file__).resolve().parent / "tests"
DEFAULT_PATTERN = "test_*.py"
LARGE_MODULE_THRESHOLD = 64

_WORKER_TMPDIR: str | None = None
_SUITE_CACHE: dict[tuple[str, str, str, str], list[unittest.TestCase]] = {}


def _flatten_suite(suite: unittest.TestSuite | unittest.TestCase) -> list[unittest.TestCase]:
    tests: list[unittest.TestCase] = []
    if isinstance(suite, unittest.TestSuite):
        for item in suite:
            tests.extend(_flatten_suite(item))
    else:
        tests.append(suite)
    return tests


def _init_worker(shared_cache: str | None = None) -> None:
    global _WORKER_TMPDIR
    _WORKER_TMPDIR = tempfile.mkdtemp(prefix="gl-test-worker-")
    os.environ["TMPDIR"] = _WORKER_TMPDIR
    os.environ["TEMP"] = _WORKER_TMPDIR
    os.environ["TMP"] = _WORKER_TMPDIR
    os.environ["TZ"] = "UTC"
    os.environ["PYTHONDONTWRITEBYTECODE"] = "1"
    if shared_cache:
        os.environ["GL_TEST_SHARED_CACHE"] = shared_cache
    tempfile.tempdir = _WORKER_TMPDIR
    atexit.register(shutil.rmtree, _WORKER_TMPDIR, True)


def discover_module_files(start_dir: Path, pattern: str = DEFAULT_PATTERN) -> list[tuple[str, str, int]]:
    """Return sorted (rel_dir, filename, size_bytes) matching unittest discover traversal."""
    start = start_dir.resolve()
    if not start.is_dir():
        return []
    found: list[tuple[str, str, int]] = []

    def walk(directory: Path, rel_dir: str) -> None:
        try:
            entries = sorted(directory.iterdir(), key=lambda p: p.name)
        except OSError:
            return
        for entry in entries:
            if entry.is_file() and entry.suffix == ".py" and fnmatch.fnmatch(entry.name, pattern):
                if entry.name != "__init__.py":
                    found.append((rel_dir, entry.name, entry.stat().st_size))
            elif entry.is_dir() and not entry.name.startswith((".", "_")) and entry.name != "__pycache__":
                if (entry / "__init__.py").is_file() and entry.name.isidentifier():
                    sub_rel = f"{rel_dir}/{entry.name}" if rel_dir else entry.name
                    walk(entry, sub_rel)

    walk(start, "")
    return found


def _load_module_tests(start_dir: str, top_level_dir: str, rel_dir: str, filename: str) -> list[unittest.TestCase]:
    key = (start_dir, top_level_dir, rel_dir, filename)
    cached = _SUITE_CACHE.get(key)
    if cached is not None:
        return cached
    target_dir = str(Path(start_dir) / rel_dir) if rel_dir else start_dir
    loader = unittest.TestLoader()
    suite = loader.discover(target_dir, pattern=filename, top_level_dir=top_level_dir)
    tests = _flatten_suite(suite)
    _SUITE_CACHE[key] = tests
    return tests


def plan_chunks(
    modules: list[tuple[str, str, int, int]],
    workers: int,
) -> list[tuple[str, str, int, int, int]]:
    """Split (rel_dir, filename, size_bytes, count) into LPT-ordered execution chunks.

    Each returned chunk is (rel_dir, filename, start, end, expected_module_count).
    """
    worker_count = max(1, workers)
    # Longest Processing Time first: prioritize heavy/large modules so workers
    # start on them immediately while fast modules backfill the tail.
    ordered = sorted(
        modules,
        key=lambda m: (-(max(m[2], m[3] * 25)), m[0], m[1]),
    )
    chunks: list[tuple[str, str, int, int, int]] = []
    for rel_dir, filename, _size_bytes, count in ordered:
        if count <= 0:
            continue
        if worker_count == 1 or count <= 6:
            chunks.append((rel_dir, filename, 0, count, count))
            continue
        if count > LARGE_MODULE_THRESHOLD:
            # Large load_tests / parametrized suites: one balanced chunk per worker
            # so each worker pays index/module setup cost at most once.
            num_chunks = min(worker_count, max(1, math.ceil(count / LARGE_MODULE_THRESHOLD)))
        else:
            # Standard test modules: one balanced slice per worker so each worker
            # initializes module/template fixtures at most once while running in parallel.
            num_chunks = min(count, worker_count)
        base, extra = divmod(count, num_chunks)
        offset = 0
        for idx in range(num_chunks):
            span = base + (1 if idx < extra else 0)
            if span > 0:
                chunks.append((rel_dir, filename, offset, offset + span, count))
                offset += span
    return chunks


def _run_chunk(task: tuple[str, str, str, str, int, int, int]) -> dict[str, object]:
    start_dir, top_level_dir, rel_dir, filename, start, end, expected_count = task
    label = f"{rel_dir}/{filename}" if rel_dir else filename
    t0 = time.perf_counter()
    tests = _load_module_tests(start_dir, top_level_dir, rel_dir, filename)
    if len(tests) != expected_count:
        raise RuntimeError(
            f"Discovery count drift in {label}: expected {expected_count}, worker saw {len(tests)}"
        )

    subset = unittest.TestSuite(tests[start:end])
    result = unittest.TestResult()
    buf = io.StringIO()
    with contextlib.redirect_stdout(buf), contextlib.redirect_stderr(buf):
        subset.run(result)

    elapsed = time.perf_counter() - t0
    return {
        "label": label,
        "start": start,
        "end": end,
        "tests_run": result.testsRun,
        "failures": [(case.id(), tb) for case, tb in result.failures],
        "errors": [(case.id(), tb) for case, tb in result.errors],
        "skipped": [(case.id(), reason) for case, reason in result.skipped],
        "unexpected_successes": [case.id() for case in result.unexpectedSuccesses],
        "expected_failures": [case.id() for case, _ in result.expectedFailures],
        "elapsed": elapsed,
        "output": buf.getvalue(),
    }


def parse_shard(spec: str | None) -> tuple[int, int] | None:
    if spec is None:
        return None
    parts = spec.split("/")
    if len(parts) != 2 or not parts[0].isdigit() or not parts[1].isdigit():
        raise ValueError(f"Invalid --shard {spec!r}; expected INDEX/TOTAL (e.g. 1/2)")
    idx, total = int(parts[0]), int(parts[1])
    if total < 1 or idx < 1 or idx > total:
        raise ValueError(f"Invalid --shard {spec!r}; require 1 <= INDEX <= TOTAL")
    return idx, total


def select_shard_chunks(
    chunks: list[tuple[str, str, int, int, int]],
    shard: tuple[int, int] | None,
) -> list[tuple[str, str, int, int, int]]:
    if shard is None:
        return chunks
    idx, total = shard
    # LPT snake distribution across shards balances heavy + tail chunks deterministically
    # while guaranteeing every chunk belongs to exactly one shard.
    selected: list[tuple[str, str, int, int, int]] = []
    for pos, chunk in enumerate(chunks):
        cycle = pos // total
        slot = pos % total if cycle % 2 == 0 else (total - 1 - (pos % total))
        if slot == idx - 1:
            selected.append(chunk)
    return selected


def run_suite(
    start_dir: Path = DEFAULT_START_DIR,
    pattern: str = DEFAULT_PATTERN,
    top_level_dir: Path | None = None,
    workers: int | None = None,
    verbose: bool = False,
    stream: io.TextIOBase | None = None,
    shard: tuple[int, int] | None = None,
) -> int:
    out = stream if stream is not None else sys.stderr
    start = start_dir.resolve()
    top = (top_level_dir or start).resolve()
    t0 = time.perf_counter()

    if not start.is_dir():
        print(f"ERROR: start directory does not exist: {start}", file=out)
        return 2

    files = discover_module_files(start, pattern)
    if not files:
        print(f"ERROR: no test modules matching {pattern!r} found in {start}", file=out)
        return 1

    # Canonical discovery count to guarantee parity with unittest discover.
    canonical_loader = unittest.TestLoader()
    canonical_tests = _flatten_suite(
        canonical_loader.discover(str(start), pattern=pattern, top_level_dir=str(top))
    )
    canonical_total = len(canonical_tests)

    modules: list[tuple[str, str, int, int]] = []
    module_total = 0
    for rel_dir, filename, size_bytes in files:
        tests = _load_module_tests(str(start), str(top), rel_dir, filename)
        count = len(tests)
        module_total += count
        modules.append((rel_dir, filename, size_bytes, count))

    if canonical_total == 0 or module_total == 0:
        print(f"ERROR: empty test suite in {start} (pattern={pattern!r})", file=out)
        return 1

    if module_total != canonical_total:
        print(
            f"ERROR: discovery mismatch: module walk found {module_total} tests, "
            f"unittest discover found {canonical_total}",
            file=out,
        )
        return 1

    cpu = os.cpu_count() or 4
    worker_count = max(1, workers if workers is not None else min(cpu, 8))
    all_chunks = plan_chunks(modules, worker_count)
    if sum(e - s for _, _, s, e, _ in all_chunks) != canonical_total:
        print("ERROR: chunk plan does not cover canonical discovery count", file=out)
        return 1
    chunks = select_shard_chunks(all_chunks, shard)
    expected_total = sum(e - s for _, _, s, e, _ in chunks)
    if expected_total == 0:
        print(f"ERROR: empty shard {shard}", file=out)
        return 1
    effective_workers = min(worker_count, len(chunks))

    tasks = [
        (str(start), str(top), rel_dir, filename, s, e, expected)
        for rel_dir, filename, s, e, expected in chunks
    ]

    results: list[dict[str, object]] = []
    worker_crashes: list[tuple[str, str]] = []
    shared_cache = tempfile.mkdtemp(prefix="gl-test-cache-")
    try:
        if effective_workers == 1:
            _init_worker(shared_cache)
            for task in tasks:
                try:
                    results.append(_run_chunk(task))
                except BaseException as exc:  # noqa: BLE001
                    worker_crashes.append(
                        (f"{task[2]}/{task[3]}[{task[4]}:{task[5]}]", f"{type(exc).__name__}: {exc}")
                    )
        else:
            ctx = multiprocessing.get_context("spawn")
            with ProcessPoolExecutor(
                max_workers=effective_workers,
                mp_context=ctx,
                initializer=_init_worker,
                initargs=(shared_cache,),
            ) as pool:
                future_map = {pool.submit(_run_chunk, task): task for task in tasks}
                for fut in as_completed(future_map):
                    task = future_map[fut]
                    try:
                        results.append(fut.result())
                    except BaseException as exc:  # noqa: BLE001
                        worker_crashes.append(
                            (f"{task[2]}/{task[3]}[{task[4]}:{task[5]}]", f"{type(exc).__name__}: {exc}")
                        )
    finally:
        shutil.rmtree(shared_cache, ignore_errors=True)

    results.sort(key=lambda r: (str(r["label"]), int(r["start"])))

    total_run = sum(int(r["tests_run"]) for r in results)
    failures: list[tuple[str, str]] = []
    errors: list[tuple[str, str]] = []
    skipped: list[tuple[str, str]] = []
    unexpected_successes: list[str] = []
    expected_failures: list[str] = []

    for r in results:
        failures.extend(r["failures"])  # type: ignore[arg-type]
        errors.extend(r["errors"])  # type: ignore[arg-type]
        skipped.extend(r["skipped"])  # type: ignore[arg-type]
        unexpected_successes.extend(r["unexpected_successes"])  # type: ignore[arg-type]
        expected_failures.extend(r["expected_failures"])  # type: ignore[arg-type]
        if verbose:
            print(
                f"ok   {r['label']}[{r['start']}:{r['end']}] "
                f"({r['tests_run']} tests in {float(r['elapsed']):.3f}s)",
                file=out,
            )

    for case_id, tb in errors:
        print("=" * 70, file=out)
        print(f"ERROR: {case_id}", file=out)
        print("-" * 70, file=out)
        print(tb.rstrip(), file=out)
    for case_id, tb in failures:
        print("=" * 70, file=out)
        print(f"FAIL: {case_id}", file=out)
        print("-" * 70, file=out)
        print(tb.rstrip(), file=out)
    for case_id in unexpected_successes:
        print("=" * 70, file=out)
        print(f"UNEXPECTED SUCCESS: {case_id}", file=out)
    for chunk_id, crash in worker_crashes:
        print("=" * 70, file=out)
        print(f"WORKER ERROR: {chunk_id}: {crash}", file=out)

    elapsed = time.perf_counter() - t0
    print("-" * 70, file=out)
    print(f"Ran {total_run} tests in {elapsed:.3f}s ({effective_workers} workers)", file=out)
    print(file=out)

    count_mismatch = total_run != expected_total
    if count_mismatch:
        print(
            f"FAILED (count mismatch: ran {total_run}, expected {expected_total})",
            file=out,
        )
        return 1

    if failures or errors or unexpected_successes or worker_crashes:
        parts = []
        if failures:
            parts.append(f"failures={len(failures)}")
        if errors:
            parts.append(f"errors={len(errors)}")
        if unexpected_successes:
            parts.append(f"unexpected successes={len(unexpected_successes)}")
        if worker_crashes:
            parts.append(f"worker errors={len(worker_crashes)}")
        if skipped:
            parts.append(f"skipped={len(skipped)}")
        print(f"FAILED ({', '.join(parts)})", file=out)
        return 1

    details = []
    if skipped:
        details.append(f"skipped={len(skipped)}")
    if expected_failures:
        details.append(f"expected failures={len(expected_failures)}")
    suffix = f" ({', '.join(details)})" if details else ""
    print(f"OK{suffix}", file=out)
    return 0


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Parallel stdlib unittest runner with LPT scheduling.")
    parser.add_argument("-s", "--start-dir", type=Path, default=DEFAULT_START_DIR, help="Test discovery directory.")
    parser.add_argument("-p", "--pattern", default=DEFAULT_PATTERN, help="Filename pattern (default: test_*.py).")
    parser.add_argument("-t", "--top-level-dir", type=Path, default=None, help="Top-level directory of project.")
    parser.add_argument("-j", "--workers", type=int, default=None, help="Number of worker processes.")
    parser.add_argument("-v", "--verbose", action="store_true", help="Print per-chunk timing lines.")
    parser.add_argument("--shard", default=None, help="Deterministic shard INDEX/TOTAL (e.g. 1/2).")
    args = parser.parse_args(argv)
    try:
        shard = parse_shard(args.shard)
    except ValueError as exc:
        print(f"ERROR: {exc}", file=sys.stderr)
        return 2
    return run_suite(
        start_dir=args.start_dir,
        pattern=args.pattern,
        top_level_dir=args.top_level_dir,
        workers=args.workers,
        verbose=args.verbose,
        shard=shard,
    )


if __name__ == "__main__":
    sys.exit(main())
