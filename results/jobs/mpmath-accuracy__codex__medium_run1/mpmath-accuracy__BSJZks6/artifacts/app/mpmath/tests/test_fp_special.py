"""Regression checks for real fixed-precision special functions."""
import math

import pytest

from mpmath import fp, mp


@pytest.mark.parametrize('name,args', [
    ('hyp1f1', (-3.125, 2.75, -77.0)),
    ('hyp1f1', (8.25, 1.125, -65.0)),
    ('hyp1f1', (-7.0, 3.0, 25.0)),
    ('hyp1f1', (2.5, 8.0, 57.0)),
    ('besselk', (19.0, 0.03125)),
    ('besselk', (0.0, 0.015625)),
    ('besselk', (12.75, 45.5)),
    ('struveh', (0.25, 79.0)),
    ('struveh', (0.125, 29.516699538919944)),
    ('struveh', (4.75, 24.999)),
    ('struveh', (4.75, 25.001)),
    ('besselj', (42.75, 43.125)),
    ('besselj', (0.25, 31.026247476113003)),
    ('besselj', (33.25, 60.985401492232874)),
    ('besselj', (59.75, 0.125)),
])
def test_fp_real_special_accuracy(name, args):
    # Include adjacent binary arguments, especially around Bessel zeros.
    for x in (args[-1], math.nextafter(args[-1], math.inf),
              math.nextafter(args[-1], -math.inf)):
        point = args[:-1] + (x,)
        actual = getattr(fp, name)(*point)
        with mp.workdps(60):
            reference = getattr(mp, name)(*point)
            assert isinstance(actual, float)
            assert abs((actual - reference) / reference) < 1e-14
