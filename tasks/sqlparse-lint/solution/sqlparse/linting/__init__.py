"""SQL linting for sqlparse. Use :func:`sqlparse.lint`."""

from sqlparse.linting.diagnostic import Diagnostic
from sqlparse.linting.engine import active_rules, lint
from sqlparse.linting.rules import RULES

__all__ = ['Diagnostic', 'RULES', 'active_rules', 'lint']
