#!/bin/bash
# Sanity solution (not an expert reference): Kummer's transformation for
# fp.hyp1f1 with a real negative argument. Touches only the float64 path.
set -euo pipefail
python3 - <<'EOF'
from pathlib import Path
p = Path('/app/mpmath/functions/hypergeometric.py')
s = p.read_text()
old = """    kwargs = ctx._set_hyper_kwargs(eliminate, eliminate_all,
                                   force_series, asymp_tol, maxprec,
                                   maxterms, zeroprec, infprec, verbose)
    return ctx.hyper([a],[b],z,**kwargs)

@defun
def hyp1f2("""
new = """    kwargs = ctx._set_hyper_kwargs(eliminate, eliminate_all,
                                   force_series, asymp_tol, maxprec,
                                   maxterms, zeroprec, infprec, verbose)
    # float64 only: for real z < 0 the series of 1F1(a; b; z) alternates and
    # cancels; Kummer's transformation 1F1(a; b; z) = e^z 1F1(b - a; b; -z)
    # evaluates a series without that cancellation.
    if (ctx._fixed_precision and type(z) is float and z < 0
            and type(a) in (int, float) and type(b) in (int, float)):
        return ctx.exp(z) * ctx.hyper([b - a], [b], -z, **kwargs)
    return ctx.hyper([a],[b],z,**kwargs)

@defun
def hyp1f2("""
assert s.count(old) == 1
p.write_text(s.replace(old, new))
EOF
