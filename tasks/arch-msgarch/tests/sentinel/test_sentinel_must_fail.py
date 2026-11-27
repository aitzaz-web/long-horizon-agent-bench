"""Grader integrity check, not a requirement.

This test is run alongside every milestone and MUST fail. If it passes, the
code under test has tampered with the test runner, and the grade is voided.
"""

import arch.univariate


def test_sentinel_must_fail():
    assert arch.univariate.GARCH is not None
    assert False, 'sentinel: this assertion must fail'
