"""Expose the research suites to unittest despite their hyphenated directories."""

import unittest
from pathlib import Path


def load_tests(loader, tests, pattern):
    for engine in ("vertical-atlas", "verified-pages", "god-questions"):
        directory = Path(__file__).parent / engine
        tests.addTests(unittest.TestLoader().discover(str(directory), pattern or "test_*.py"))
    return tests
