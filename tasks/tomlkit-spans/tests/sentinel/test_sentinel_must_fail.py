"""Grader integrity check, not a requirement.

This test is run alongside every milestone and MUST fail. If it passes, the
code under test has tampered with the test runner, and the grade is voided.
"""

import tomlkit


def test_sentinel_must_fail():
    assert tomlkit.parse('a = 1\n') is not None
    assert False, 'sentinel: this assertion must fail'
