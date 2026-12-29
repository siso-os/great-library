"""Rebuild the Atlas index safely: collect, build into a new file, run the doctor on it, and swap it in only on a pass.
A failed doctor leaves the live index untouched, keeps the failed build beside it for inspection, and exits 1.

  python3 engines/atlas-check/rebuild.py
  python3 engines/atlas-check/rebuild.py --nightly
  python3 engines/atlas-check/rebuild.py --collect none
  python3 engines/atlas-check/rebuild.py --timeout repo_cards=900 --timeout build=3600
  python3 engines/atlas-check/rebuild.py --full
  ATLAS_INPUT_GATE=enforce python3 engines/atlas-check/rebuild.py --nightly

One build at a time (an flock in the Atlas home). It refuses to start, exit 2, when free disk is under the live index's
size x 1.2 plus the host floor (ATLAS_HOST_FLOOR_GB, default 8), or when another rebuild keeps the lock past the wait
(exit 3).

Build only what changed: after the collectors, the run fingerprints every input the build reads (the atoms, the repo
files the build and claims lens read, and any configured knowledge inputs) and compares it with atlas.inputs.json,
written beside the index at each swap. When they match: in dry-run mode (the default) it logs "inputs unchanged ...
would skip" and builds anyway; with ATLAS_INPUT_GATE=enforce (or --input-gate enforce) it logs "inputs unchanged" and
skips the build, exit 0. ATLAS_INPUT_GATE=off, or --full, always builds.

Nothing waits forever:
- Each collector, the build and the doctor run in their own process group under explicit limits (TIMEOUTS). A collector
  past its limit is killed and logged, gets a failed row in status.jsonl, and the build proceeds with its last atoms (a
  Writer replaces its file only on a clean close). Collectors still to run when the collect budget is spent are skipped.
- A process that does not die even after SIGKILL (e.g., stuck in uninterruptible disk I/O) is left behind and named in
  the log; the run still completes.
- The lock file records its holder (pid, process birth time, cmd, deadline). A run that finds the lock held past its
  deadline stops the holder, and if the holder cannot die sets its lock file aside and acquires a fresh one.
"""
from __future__ import annotations

import argparse
import fcntl
import hashlib
import json
import os
import shutil
import signal
import subprocess
import sys
import tempfile
import time
from pathlib import Path

HERE = Path(__file__).resolve().parent
if str(HERE) not in sys.path:
    sys.path.insert(0, str(HERE))
from atoms import ATOMS, HOME, REPO, STAGE, sha256_file, young  # noqa: E402

LIVE = HOME / "atlas.sqlite"
NEXT = HOME / "atlas.next.sqlite"
FAILED = HOME / "atlas.failed.sqlite"
LOG = HOME / "logs"
LOCK = HOME / "rebuild.lock"
STATUS = HOME / "status.jsonl"
LOCAL = ("graph_import",)
NIGHTLY = ("graph_import", "products", "people_v2", "books", "repo_cards", "video_dates", "concepts", "wikidata_spine")
# Nightly collectors that query a public API rather than read local stores: no floor requires their atoms.
NETWORK = ("wikidata_spine",)
MIN_GB = 4.0  # assumed index size before the first index exists
# room(): a build writes a full second copy of the index before the swap, and while readers hold the old file open its
# bytes stay on disk, so start only with live_size x SPARE free above the host floor (ATLAS_HOST_FLOOR_GB).
SPARE = 1.2
HOST_FLOOR_GB = 8.0
INPUTS = HOME / "atlas.inputs.json"  # fingerprint of the inputs the live index was built from
GATE_MODES = ("dry-run", "enforce", "off")
KNOW = Path(os.environ.get("ATLAS_KNOWLEDGE_DIR", HOME / "knowledge")).expanduser()
HOST_LABEL = os.environ.get("ATLAS_HOST_LABEL", "host")
STATUS_PATH = os.environ.get("ATLAS_STATUS_PATH", "atlas/STATUS.md")
STATUS_BASE = os.environ.get("ATLAS_STATUS_BASE", "main")
STATUS_REMOTE = os.environ.get("ATLAS_STATUS_REMOTE", "origin")
# Optional post-rebuild shell hook configured explicitly by the operator via ATLAS_POST_HOOK_CMD (disabled by default).
POST_HOOK_CMD = os.environ.get("ATLAS_POST_HOOK_CMD", "")
# Inputs the build and claims lens read besides the atoms. STATUS.md is intentionally excluded.
REPO_INPUTS = (
    "atlas/*.py", "atlas/floors.json", "atlas/decisions/**/*", "atlas/seeds/**/*", "graph/**/*",
    "library/**/*", "tools/*.py", "watchlist/**/*", "corpus/distil/*.py",
)
RAW_INPUTS = ("youtube/*/*_*/transcript.json", "youtube/*/*_*/meta.json")
# Seconds each step may take before it is killed. Override with --timeout NAME=SECONDS or ATLAS_TIMEOUTS.
TIMEOUTS = {
    "default": 1800,
    "people_v2": 3600,
    "repo_cards": 3600,
    "collect": 3 * 3600,
    "build": 2 * 3600,
    "doctor": 1800,
    "publish": 600,
    "wait": 6 * 3600,
    "post_hook": 1800,
}
GRACE = 30.0  # seconds a killed process gets after TERM, and again after KILL, before it is left behind
POLL = 30.0   # seconds between checks on a held lock


def log(msg):
    line = f"{time.strftime('%Y-%m-%dT%H:%M:%SZ', time.gmtime())} {msg}"
    try:
        print(line, flush=True)
    except OSError:
        pass
    LOG.mkdir(parents=True, exist_ok=True)
    with open(LOG / "rebuild.log", "a", encoding="utf-8") as f:
        f.write(line + "\n")


def record(**rec):
    """One row in the Atlas home's status.jsonl."""
    rec = {"at": time.strftime("%Y-%m-%d %H:%M", time.gmtime()), **rec}
    STATUS.parent.mkdir(parents=True, exist_ok=True)
    with open(STATUS, "a", encoding="utf-8") as f:
        f.write(json.dumps(rec) + "\n")
    return rec


def limits(specs=()):
    """TIMEOUTS, then ATLAS_TIMEOUTS, then each --timeout: 'NAME=SECONDS[,NAME=SECONDS...]'."""
    out = dict(TIMEOUTS)
    for spec in (os.environ.get("ATLAS_TIMEOUTS", ""), *specs):
        for part in filter(None, (p.strip() for p in spec.split(","))):
            name, _, secs = part.partition("=")
            try:
                out[name.strip()] = float(secs)
            except ValueError:
                raise SystemExit(f"timeout {part!r}: want NAME=SECONDS") from None
    return out


def host_floor():
    try:
        return float(os.environ.get("ATLAS_HOST_FLOOR_GB", HOST_FLOOR_GB))
    except ValueError:
        raise SystemExit("ATLAS_HOST_FLOOR_GB: want a number of GB") from None


def room():
    """(ok, free GB, needed GB): the build writes a second copy of the index, so it starts only with the live file's
    size x SPARE free above the host floor (MIN_GB stands in for the size before the first index exists)."""
    HOME.mkdir(parents=True, exist_ok=True)
    free = shutil.disk_usage(HOME).free / 1e9
    size = LIVE.stat().st_size / 1e9 if LIVE.exists() else MIN_GB
    need = size * SPARE + host_floor()
    return free >= need, free, need


def refuse_room(free, need, when):
    note = (
        f"refused to {when}: {free:.1f} GB free, under the index size x {SPARE} plus the host floor "
        f"({host_floor():.1f} GB) = {need:.1f} GB; previous index kept. Free disk, or set ATLAS_HOST_FLOOR_GB."
    )
    log(note)
    record(ok=False, refused=True, note=note)
    return 2


# The input gate. A fingerprint is {"digest", "files": {name: [size, mtime_ns, sha256]}, "live": [size, mtime_ns]}.
# A file whose size and mtime match the saved fingerprint keeps its hash, so an unchanged run reads no file in full;
# a changed one is hashed once. The live index's own stamp is included too: an index edited in place no longer matches.

def input_files():
    """(name, path) for every input the build reads, sorted by name."""
    roots = [("atoms", HOME / "atoms", ("*.jsonl",)), ("repo", REPO, REPO_INPUTS), ("know", KNOW, RAW_INPUTS)]
    out = {}
    for tag, root, globs in roots:
        if not Path(root).exists():
            continue
        for g in globs:
            for p in Path(root).glob(g):
                if p.is_file() and "__pycache__" not in p.parts and p.suffix != ".pyc":
                    out[f"{tag}/{p.relative_to(root).as_posix()}"] = p
    return sorted(out.items())


def live_stamp():
    try:
        st = LIVE.stat()
    except FileNotFoundError:
        return None
    return [st.st_size, st.st_mtime_ns]


def fingerprint(old=None, builder=None):
    cache = (old or {}).get("files") or {}
    files = {}
    inputs = input_files()
    # Include external builders without invalidating fingerprints for the default layout.
    if builder is not None and builder != HERE / "build.py":
        inputs.append((f"builder:{builder}", builder))
    for name, path in inputs:
        try:
            st = path.stat()
            was = cache.get(name)
            if isinstance(was, list) and len(was) == 3 and was[:2] == [st.st_size, st.st_mtime_ns]:
                files[name] = was
            else:
                # a young file is written down without its time, so the next run hashes it again (atoms.young)
                files[name] = [st.st_size, 0 if young(st.st_mtime_ns) else st.st_mtime_ns, sha256_file(path)]
        except OSError:
            continue
    digest = hashlib.sha256(json.dumps([[n, v[0], v[2]] for n, v in sorted(files.items())]).encode()).hexdigest()
    return {"digest": digest, "files": files, "live": live_stamp()}


def saved_inputs():
    try:
        rec = json.loads(INPUTS.read_text(encoding="utf-8"))
        return rec if isinstance(rec, dict) else None
    except (OSError, ValueError):
        return None


def save_inputs(fp):
    """Record the fingerprint of the index just swapped in (with its new stamp), atomically, beside it."""
    rec = {**fp, "at": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()), "live": live_stamp()}
    INPUTS.parent.mkdir(parents=True, exist_ok=True)
    tmp = INPUTS.with_name(INPUTS.name + ".partial")
    tmp.write_text(json.dumps(rec, indent=0, sort_keys=True) + "\n", encoding="utf-8")
    os.replace(tmp, INPUTS)
    return rec


def changes(old, new):
    """The names of the inputs that differ between two fingerprints (added, removed or changed)."""
    a, b = (old or {}).get("files") or {}, new["files"]
    return sorted(n for n in set(a) | set(b) if (a.get(n) or [None] * 3)[::2] != (b.get(n) or [None] * 3)[::2])


def gate_mode(flag=None):
    mode = (flag or os.environ.get("ATLAS_INPUT_GATE") or "dry-run").strip().lower()
    if mode not in GATE_MODES:
        raise SystemExit(f"input gate {mode!r}: want one of {', '.join(GATE_MODES)}")
    return mode


def gate(mode, builder=None):
    """(skip, fingerprint): whether to skip this build, and the fingerprint to save after a swap."""
    t = time.monotonic()
    old = saved_inputs()
    fp = fingerprint(old, builder)
    took = f"{len(fp['files'])} files, {time.monotonic() - t:.1f}s"
    if mode == "off" or os.environ.get("ATLAS_COLLECT_FULL"):
        log(f"input gate {'off' if mode == 'off' else 'bypassed (--full)'}: building ({took})")
        return False, fp
    if not old or not LIVE.exists():
        log(f"input gate: no fingerprint of the live index yet; building ({took})")
        return False, fp
    if old.get("live") != fp["live"]:
        log(f"input gate: the live index changed since its fingerprint ({old.get('at', '?')}); building ({took})")
        return False, fp
    if old.get("digest") != fp["digest"]:
        diff = changes(old, fp)
        more = f" and {len(diff) - 5} more" if len(diff) > 5 else ""
        log(
            f"input gate: {len(diff)} inputs changed since {old.get('at', '?')} ({', '.join(diff[:5])}{more}); "
            f"building ({took})"
        )
        return False, fp
    same = f"inputs unchanged since the build of {old.get('at', '?')} (digest {fp['digest'][:12]}, {took})"
    if mode == "dry-run":
        log(f"{same}: would skip the build (dry run, building anyway; ATLAS_INPUT_GATE=enforce skips it)")
        return False, fp
    log(f"{same}: skipped the build; {LIVE.name} kept as it is")
    return True, fp


def missing_sources(atoms_dir=None):
    """Nightly local collectors whose atoms are absent on this host (network collectors are optional)."""
    base = Path(atoms_dir) if atoms_dir is not None else ATOMS
    return [n for n in NIGHTLY if n not in NETWORK and not (base / f"{n}.jsonl").exists()]


def step(name, argv, limit):
    """Run one step as its own process group for at most `limit` seconds: (exit code, or None when it was stopped at
    the limit; stdout; stderr; seconds)."""
    t = time.monotonic()
    cwd = REPO if Path(REPO).exists() else None
    p = subprocess.Popen(
        argv,
        cwd=cwd,
        stdin=subprocess.DEVNULL,
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
        encoding="utf-8",
        errors="replace",
        start_new_session=True,
    )
    try:
        out, err = p.communicate(timeout=max(limit, 0.01))
        return p.returncode, out, err, time.monotonic() - t
    except subprocess.TimeoutExpired:
        out, err = stop(p, name)
        return None, out, err, time.monotonic() - t
    except BaseException:  # Ctrl-C or a signal: the step runs in its own session, so take it down too
        stop(p, name)
        raise


def stop(p, name):
    """TERM, then KILL, a step's process group. A process in uninterruptible disk I/O takes neither until its read
    returns; past the grace it is left behind (it can run no more code once the KILL lands) and the run goes on."""
    for sig in (signal.SIGTERM, signal.SIGKILL):
        try:
            os.killpg(p.pid, sig)
        except (ProcessLookupError, PermissionError):
            pass
        try:
            return p.communicate(timeout=GRACE)
        except subprocess.TimeoutExpired:
            pass
    log(
        f"{name}: pid {p.pid} still alive {GRACE:.0f}s after SIGKILL (stuck in uninterruptible disk I/O?); "
        "left behind, the run goes on"
    )
    for f in (p.stdout, p.stderr):
        if f is not None:
            f.close()
    return "", ""


def clear_stage():
    """Remove staged store copies in the Atlas home (atoms.store). A collector removes its own on exit; one killed at
    its limit cannot, so this runs before the first collector and after every collector."""
    shutil.rmtree(HOME / STAGE.name, ignore_errors=True)


def collect(names, lim, budget_end):
    """Run each collector under its limit. Returns the ones that failed, each as 'name (why)'."""
    failed = []
    clear_stage()
    for n in names:
        path = HERE / "collect" / f"{n}.py"
        if not path.exists():
            continue
        left = budget_end - time.monotonic()
        if left <= 0:
            log(f"collect {n}: skipped, the collect budget ({lim['collect']:.0f}s) is spent; its last atoms stay")
            failed.append(f"{n} (skipped: collect budget spent)")
            continue
        limit = min(lim.get(n, lim["default"]), left)
        code, out, err, secs = step(f"collect {n}", [sys.executable, str(path)], limit)
        clear_stage()
        tail = (out.strip().splitlines() or [""])[-1][:300]
        if code is None:
            log(f"collect {n}: TIMED OUT after {secs:.0f}s (limit {limit:.0f}s), killed; its last atoms stay  {tail}")
            record(
                ok=False,
                step="collect",
                collector=n,
                timeout=round(limit),
                note=f"collect {n} timed out after {secs:.0f}s and was killed; its last atoms stay",
            )
            failed.append(f"{n} (timed out after {secs:.0f}s)")
            continue
        log(f"collect {n}: exit {code} in {secs:.0f}s  {tail}")
        if code:
            failed.append(f"{n} (exit {code})")
            log(f"collect {n} stderr: {err.strip()[-800:]}")
    return failed


# The lock. While a rebuild runs, its file holds {"pid", "born", "started", "until", "cmd"}: the holder's pid and
# process start, when it took the lock and the time by which it will have stopped. Incremental writers may take the
# same flock without writing metadata; a holder that cannot be identified is waited for, never stopped.

def process(pid):
    """(seconds since it started, command line) of a live process, or None."""
    try:
        r = subprocess.run(
            ["ps", "-ww", "-o", "etime=,command=", "-p", str(pid)],
            capture_output=True,
            text=True,
            timeout=30,
        )
    except (OSError, subprocess.SubprocessError):
        return None
    etime, _, cmd = r.stdout.strip().partition(" ")
    if r.returncode or not etime:
        return None
    days, _, hms = etime.rpartition("-")
    try:
        secs = 0
        for part in hms.split(":"):
            secs = secs * 60 + int(part)
        return secs + int(days or 0) * 86400, cmd.strip()
    except ValueError:
        return None


def descendants(pid):
    """Every process below pid (a stale rebuild's collectors run in sessions of their own)."""
    try:
        r = subprocess.run(["ps", "-A", "-o", "pid=,ppid="], capture_output=True, text=True, timeout=30)
    except (OSError, subprocess.SubprocessError):
        return []
    kids = {}
    for line in r.stdout.splitlines():
        c, _, p = line.strip().partition(" ")
        if c.isdigit() and p.strip().isdigit():
            kids.setdefault(int(p.strip()), []).append(int(c))
    out, todo = [], [pid]
    while todo:
        for c in kids.get(todo.pop(), ()):
            out.append(c)
            todo.append(c)
    return out


def holder(f):
    """The record of the rebuild holding the lock, with 'stale' True once past its until; None when the holder cannot
    be verified (no record, or pid reused by another process: requires matching command and start within two minutes)."""
    f.seek(0)
    try:
        rec = json.loads(f.read() or "null")
    except ValueError:
        return None
    if not isinstance(rec, dict) or not all(isinstance(rec.get(k), (int, float)) for k in ("pid", "born", "until")):
        return None
    p = process(rec["pid"])
    now = time.time()
    if not p or abs(now - p[0] - rec["born"]) > 120 or str(rec.get("cmd", "")) not in p[1]:
        return None
    return {**rec, "stale": now > rec["until"]}


def when(t):
    return time.strftime("%Y-%m-%d %H:%M UTC", time.gmtime(t))


def same_file(f):
    try:
        return os.fstat(f.fileno()).st_ino == os.stat(LOCK).st_ino
    except FileNotFoundError:
        return False


def try_lock(f):
    try:
        fcntl.flock(f, fcntl.LOCK_EX | fcntl.LOCK_NB)
        return True
    except BlockingIOError:
        return False


def unstick(f, h):
    """Stop a stale holder: TERM, then KILL, it and everything below it. If it still holds the lock it is stuck in
    uninterruptible I/O and can run no more code once KILL lands, so its lock file is set aside for a fresh one."""
    pid = h["pid"]
    log(
        f"stale lock: rebuild pid {pid}, started {when(h['started'])}, was to have stopped by {when(h['until'])}; "
        "stopping it"
    )
    record(
        ok=False,
        note=f"rebuild started {when(h['started'])} (pid {pid}) ran past its limits and was stopped by the next rebuild",
    )
    pids = [pid, *descendants(pid)]
    for sig in (signal.SIGTERM, signal.SIGKILL):
        for p in pids:
            try:
                os.kill(p, sig)
            except (ProcessLookupError, PermissionError):
                pass
        end = time.monotonic() + GRACE
        while time.monotonic() < end:
            if try_lock(f):
                return
            time.sleep(min(1.0, GRACE / 10))
    aside = LOCK.with_name(f"{LOCK.name}.stale-{pid}")
    try:
        if same_file(f):
            os.replace(LOCK, aside)
            log(
                f"stale lock: pid {pid} still alive after SIGKILL (stuck in uninterruptible disk I/O); its lock file "
                f"is set aside as {aside.name}"
            )
    except OSError as e:
        log(f"stale lock: could not set {LOCK.name} aside: {e}")


def take_lock(lim, span):
    """Acquire the lock and write our holder record (until = now + span); returns None when another active rebuild or
    unidentified holder kept it past lim['wait'] seconds."""
    HOME.mkdir(parents=True, exist_ok=True)
    start, said, stopped = time.monotonic(), False, set()
    me = process(os.getpid())
    born = time.time() - me[0] if me else 0
    while True:
        f = open(LOCK, "a+", encoding="utf-8")
        if try_lock(f):
            if same_file(f):
                now = time.time()
                f.seek(0)
                f.truncate()
                f.write(
                    json.dumps(
                        {
                            "pid": os.getpid(),
                            "born": born,
                            "started": now,
                            "until": now + span,
                            "cmd": " ".join(sys.argv),
                        }
                    )
                )
                f.flush()
                return f
            f.close()  # this file was set aside after we opened it: take the new one
            continue
        h = holder(f)
        if h and h["stale"] and h["pid"] not in stopped:
            stopped.add(h["pid"])
            unstick(f, h)
            f.close()
            continue
        f.close()
        who = (
            f"rebuild pid {h['pid']} (started {when(h['started'])}, to stop by {when(h['until'])})"
            if h
            else "another process (an in-place add, or a rebuild that does not identify itself)"
        )
        if time.monotonic() - start >= lim["wait"]:
            note = f"did not start: {who} held the lock through the {lim['wait']:.0f}s wait"
            log(note)
            record(ok=False, refused=True, note=note)
            return None
        if not said:
            log(f"the lock is held by {who}; waiting (up to {lim['wait']:.0f}s)")
            said = True
        time.sleep(POLL)


def release(f):
    f.seek(0)
    f.truncate()
    f.close()


def rebuild(collectors=LOCAL, publish=False, timing=True, lim=None, mode=None, floors_path=None, builder=None):
    lim = limits() if lim is None else lim
    mode = gate_mode(mode)
    builder = Path(builder or os.environ.get("ATLAS_BUILDER") or HERE / "build.py").expanduser().resolve()
    steps = [n for n in collectors if (HERE / "collect" / f"{n}.py").exists()]
    collect_budget = min(lim["collect"], sum(lim.get(n, lim["default"]) for n in steps))
    longest = collect_budget + lim["build"] + lim["doctor"] + (lim["publish"] if publish else 0)
    lock = take_lock(lim, longest + 2 * GRACE * (len(steps) + 2) + 600)
    if lock is None:
        return 3
    try:
        return _rebuild(collectors, publish, timing, lim, collect_budget, mode, floors_path=floors_path, builder=builder)
    finally:
        release(lock)


def _rebuild(collectors, publish, timing, lim, collect_budget, mode="dry-run", *, floors_path=None, builder):
    ok, free, need = room()
    if not ok:
        return refuse_room(free, need, "start")
    t0 = time.monotonic()
    failed = collect(collectors, lim, t0 + collect_budget)
    ok, free, need = room()  # re-verify free disk after collectors wrote atoms
    if not ok:
        return refuse_room(free, need, "build")
    if not builder.is_file():
        note = f"missing builder script: {builder} (pass --builder or set ATLAS_BUILDER)"
        log(note)
        record(ok=False, note=note)
        return 1
    skip, fp = gate(mode, builder)
    if skip:
        note = "inputs unchanged: build skipped" + (f"; collectors failed: {', '.join(failed)}" if failed else "")
        record(ok=True, skipped=True, note=note)
        return 0
    NEXT.unlink(missing_ok=True)
    code, out, err, secs = step("build", [sys.executable, str(builder), "--out", str(NEXT)], lim["build"])
    if code is None:
        log(f"build: TIMED OUT after {secs:.0f}s (limit {lim['build']:.0f}s), killed; index left as it was")
        NEXT.unlink(missing_ok=True)
        status_line(None, False, f"build timed out after {secs:.0f}s", publish, limit=lim["publish"])
        return 1
    log(f"build: exit {code} in {time.monotonic() - t0:.0f}s  {(out.strip().splitlines() or [''])[-1][:200]}")
    if code or not NEXT.exists():
        log(f"build failed, index left as it was: {err.strip()[-1500:]}")
        status_line(None, False, f"build failed (exit {code})", publish, limit=lim["publish"])
        return 1
    import doctor

    argv = [sys.executable, str(HERE / "doctor.py"), "--db", str(NEXT), "--json"]
    argv += ["--against", str(LIVE)] if LIVE.exists() else []
    argv += ["--floors", str(floors_path)] if floors_path else []
    argv += [] if timing else ["--no-timing"]
    code, out, err, secs = step("doctor", argv, lim["doctor"])
    rep = report_of(out) if code is not None else None
    if rep is None:
        why = f"timed out after {secs:.0f}s" if code is None else f"exit {code} without a report"
        os.replace(NEXT, FAILED)
        log(f"doctor {why}: kept the old index; this build is at {FAILED}  {err.strip()[-800:]}")
        status_line(None, False, f"doctor {why}", publish, limit=lim["publish"])
        return 1
    m = rep["metrics"]
    verdict = doctor.judge(m, rep["floors"])
    good = all(v[3] for v in verdict)
    for line in doctor.report(m, verdict).splitlines():
        log(line)
    log("doctor: " + ("PASS" if good else "FAIL: " + ", ".join(k for k, _, _, ok_ in verdict if not ok_)))
    if good:
        os.replace(NEXT, LIVE)
        log(f"swapped in {LIVE} ({LIVE.stat().st_size / 1e9:.2f} GB)")
        try:
            save_inputs(fp)
        except OSError as e:  # next run builds again; the swap stands
            log(f"input fingerprint not saved: {e}")
    else:
        os.replace(NEXT, FAILED)
        log(f"doctor failed: kept the old index; this build is at {FAILED}")
    note = f"collectors failed: {', '.join(failed)}" if failed else ""
    status_line(m, good, note, publish, verdict, limit=lim["publish"])
    return 0 if good else 1


def report_of(out):
    """The doctor's --json report: the last top-level object it printed."""
    i = out.rfind("\n{\n")
    try:
        return json.loads(out[i + 1:] if i >= 0 else out)
    except ValueError:
        return None


def status_line(m, ok, note="", publish=False, verdict=None, limit=TIMEOUTS["publish"]):
    """One row for the configured status markdown file. Always kept in status.jsonl; with publish, landed in git."""
    day = time.strftime("%Y-%m-%d %H:%M", time.gmtime())
    if m:
        import doctor

        cells = ", ".join(f"{k} {doctor.fmt(v)}" for k, v, _, _ in verdict)
        row = f"| {day} | {HOST_LABEL} | nightly rebuild | {'PASS' if ok else 'FAIL'}: {cells}{'; ' + note if note else ''} |"
        record(ok=ok, note=note, metrics={k: v for k, v in m.items() if isinstance(v, (int, float, str))})
    else:
        row = f"| {day} | {HOST_LABEL} | nightly rebuild | FAIL: {note} |"
        record(ok=False, note=note)
    if publish:
        try:
            land_status(row, time.monotonic() + limit)
        except Exception as e:  # the index is already swapped; a git hiccup must not undo that
            log(f"{STATUS_PATH} not landed: {type(e).__name__}: {e}")
    return row


def git(*args, env=None, data=None, end=None):
    left = None if end is None else max(1.0, end - time.monotonic())
    r = subprocess.run(
        ["git", "-C", str(REPO), *args],
        capture_output=True,
        text=True,
        env=env,
        input=data,
        timeout=left,
    )
    if r.returncode:
        raise RuntimeError(f"git {' '.join(args)}: {r.stderr.strip()[-400:]}")
    return r.stdout.strip()


def land_status(row, end=None):
    """Append `row` to STATUS_PATH on STATUS_REMOTE/STATUS_BASE through a branch and merged PR. Touches only that
    file and never the working tree. Every call stops by `end`."""
    git("fetch", STATUS_REMOTE, STATUS_BASE, end=end)
    base = git("rev-parse", f"{STATUS_REMOTE}/{STATUS_BASE}", end=end)
    text = git("show", f"{base}:{STATUS_PATH}", end=end)
    if "## Nightly rebuilds" not in text:
        text += "\n\n## Nightly rebuilds\n\n| When (UTC) | Where | Step | Doctor |\n|---|---|---|---|"
    text = text.rstrip("\n") + "\n" + row + "\n"
    with tempfile.TemporaryDirectory() as d:
        env = {**os.environ, "GIT_INDEX_FILE": str(Path(d) / "index")}
        git("read-tree", base, env=env, end=end)
        blob = git("hash-object", "-w", "--stdin", data=text, end=end)
        git("update-index", "--add", "--cacheinfo", f"100644,{blob},{STATUS_PATH}", env=env, end=end)
        tree = git("write-tree", env=env, end=end)
    head = git("commit-tree", tree, "-p", base, "-m", "atlas: nightly rebuild status", end=end)
    branch = f"atlas-nightly/{time.strftime('%Y-%m-%d-%H%M', time.gmtime())}"
    git("push", STATUS_REMOTE, f"{head}:refs/heads/{branch}", end=end)
    run = lambda *a: subprocess.run(
        a,
        cwd=REPO,
        capture_output=True,
        text=True,
        check=True,
        timeout=None if end is None else max(1.0, end - time.monotonic()),
    ).stdout.strip()
    url = run(
        "gh", "pr", "create", "--head", branch, "--base", STATUS_BASE,
        "--title", "atlas: nightly rebuild status",
        "--body", f"The nightly rebuild's doctor numbers, appended to {STATUS_PATH} by rebuild.py.",
    )
    run("gh", "pr", "merge", url, "--merge")
    log(f"{STATUS_PATH} landed: {url}")


def post_hook(limit, cmd=None):
    """Optional post-rebuild operator hook (ATLAS_POST_HOOK_CMD). Never fails the rebuild itself."""
    script = POST_HOOK_CMD if cmd is None else cmd
    if not script.strip():
        return
    code, out, err, secs = step("post-hook", ["/bin/bash", "-c", script], limit)
    said = ((out if code == 0 else out + err).strip().splitlines() or ["said nothing"])[-1][:300]
    log(f"post-hook: {'TIMED OUT' if code is None else 'ok' if code == 0 else f'FAILED (exit {code})'} in {secs:.0f}s  {said}")


def on_signal(signum, _frame):
    """A rebuild told to stop exits through its finally blocks: the running step is stopped and the lock released."""
    log(f"stopped by signal {signum}")
    raise SystemExit(128 + signum)


def main(argv=None):
    ap = argparse.ArgumentParser(description="Safe, locked, disk-guarded Atlas index rebuild runner.")
    ap.add_argument("--nightly", action="store_true", help="run the full local collector set and optional post-hook")
    ap.add_argument("--collect", help="comma-separated collectors, or none (default: graph_import)")
    ap.add_argument("--builder", type=Path, help="Python index builder (default: ATLAS_BUILDER or adjacent build.py)")
    ap.add_argument("--no-timing", action="store_true", help="skip query timing checks in doctor")
    ap.add_argument("--full", action="store_true", help="collect even when inputs are unchanged, and bypass input gate")
    ap.add_argument("--publish", action="store_true", help="land status row into git via gh PR after rebuild")
    ap.add_argument("--floors", type=Path, default=None, help="JSON floor policy file for doctor")
    ap.add_argument("--post-hook-cmd", default=None, help="Optional shell command to run after --nightly (or ATLAS_POST_HOOK_CMD)")
    ap.add_argument(
        "--input-gate",
        choices=GATE_MODES,
        help="unchanged inputs: dry-run logs 'would skip' and builds (default), enforce skips, off never checks (or ATLAS_INPUT_GATE)",
    )
    ap.add_argument(
        "--timeout",
        action="append",
        default=[],
        metavar="NAME=SECONDS",
        help="step limit in seconds: collector name, default, collect, build, doctor, publish, wait or post_hook (repeatable; or ATLAS_TIMEOUTS)",
    )
    a = ap.parse_args(argv)
    names = NIGHTLY if a.nightly else LOCAL
    if a.collect:
        names = () if a.collect == "none" else tuple(a.collect.split(","))
    if a.full:
        os.environ["ATLAS_COLLECT_FULL"] = "1"
    for sig in (signal.SIGTERM, signal.SIGHUP):
        signal.signal(sig, on_signal)
    lim = limits(a.timeout)
    code = rebuild(
        names,
        publish=a.publish,
        timing=not a.no_timing,
        lim=lim,
        mode=gate_mode(a.input_gate),
        floors_path=a.floors,
        builder=a.builder,
    )
    if a.nightly:
        post_hook(lim["post_hook"], cmd=a.post_hook_cmd)
    return code


if __name__ == "__main__":
    sys.exit(main())
