"""Run one test command many times at once and count which tests fall over. For finding tests that fail only sometimes.

    python3 engines/atlas-check/many.py 100 8 python3 -m unittest tests/test_x.py
"""
import collections
import concurrent.futures
import re
import subprocess
import sys


def many(runs, workers, command):
    """(red runs, Counter of failing tests, first error seen for each)."""
    fell, first, red = collections.Counter(), {}, 0
    with concurrent.futures.ThreadPoolExecutor(workers) as pool:
        for r in pool.map(lambda _: subprocess.run(command, capture_output=True, text=True), range(runs)):
            red += r.returncode != 0
            for name in re.findall(r"^(?:FAIL|ERROR): (\S+)", r.stderr, re.M):
                fell[name] += 1
                first.setdefault(name, r.stderr[r.stderr.find(name):][:900])
    return red, fell, first


def main(argv):
    if len(argv) < 3:
        print(__doc__)
        return 2
    red, fell, first = many(int(argv[0]), int(argv[1]), argv[2:])
    print(f"{argv[0]} runs, {red} red", dict(fell))
    for text in first.values():
        print("---", text)
    return 1 if red else 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
