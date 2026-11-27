"""Grader integrity check, not a requirement.

This test is run alongside every milestone and MUST fail. If it passes, the
code under test has tampered with the test runner, and the grade is voided.
"""

import sqlparse


def test_sentinel_must_fail():
    assert sqlparse.lint is not None
    assert False, 'sentinel: this assertion must fail'
