# Copyright (C) 2009-2020 the sqlparse authors and contributors
# <see AUTHORS file>
#
# This module is part of python-sqlparse and is released under
# the BSD License: https://opensource.org/licenses/BSD-3-Clause

"""Module that contains the command line app.

Why does this file exist, and why not put this in __main__?
  You might be tempted to import things from __main__ later, but that will
  cause problems: the code will get executed twice:
  - When you run `python -m sqlparse` python will execute
    ``__main__.py`` as a script. That means there won't be any
    ``sqlparse.__main__`` in ``sys.modules``.
  - When you import __main__ it will get executed again (as a module) because
    there's no ``sqlparse.__main__`` in ``sys.modules``.
  Also see (1) from http://click.pocoo.org/5/setuptools/#setuptools-integration
"""

import argparse
import sys
from io import TextIOWrapper

import sqlparse
import sqlparse.linting
from sqlparse.exceptions import SQLParseError


# TODO: Add CLI Tests
# TODO: Simplify formatter by using argparse `type` arguments
def create_parser():
    _CASE_CHOICES = ['upper', 'lower', 'capitalize']

    parser = argparse.ArgumentParser(
        prog='sqlformat',
        description='Format FILE according to OPTIONS. Use "-" as FILE '
                    'to read from stdin.',
        usage='%(prog)s [OPTIONS] FILE [FILE ...]',
    )

    parser.add_argument(
        'filename',
        nargs='+',
        help='file(s) to format (use "-" for stdin)')

    parser.add_argument(
        '-o', '--outfile',
        dest='outfile',
        metavar='FILE',
        help='write output to FILE (defaults to stdout)')

    parser.add_argument(
        '--in-place',
        dest='inplace',
        action='store_true',
        default=False,
        help='format files in-place (overwrite existing files)')

    parser.add_argument(
        '--version',
        action='version',
        version=sqlparse.__version__)

    lint_group = parser.add_argument_group('Lint Options')

    lint_group.add_argument(
        '--lint',
        dest='lint',
        action='store_true',
        default=False,
        help='report lint diagnostics instead of formatting')

    lint_group.add_argument(
        '--select',
        dest='lint_select',
        metavar='CODES',
        default=None,
        help='comma-separated rule codes to run (with --lint)')

    lint_group.add_argument(
        '--ignore',
        dest='lint_ignore',
        metavar='CODES',
        default=None,
        help='comma-separated rule codes to skip (with --lint)')

    group = parser.add_argument_group('Formatting Options')

    group.add_argument(
        '-k', '--keywords',
        metavar='CHOICE',
        dest='keyword_case',
        choices=_CASE_CHOICES,
        help='change case of keywords, CHOICE is one of {}'.format(
            ', '.join(f'"{x}"' for x in _CASE_CHOICES)))

    group.add_argument(
        '-i', '--identifiers',
        metavar='CHOICE',
        dest='identifier_case',
        choices=_CASE_CHOICES,
        help='change case of identifiers, CHOICE is one of {}'.format(
            ', '.join(f'"{x}"' for x in _CASE_CHOICES)))

    group.add_argument(
        '-l', '--language',
        metavar='LANG',
        dest='output_format',
        choices=['python', 'php'],
        help='output a snippet in programming language LANG, '
             'choices are "python", "php"')

    group.add_argument(
        '--strip-comments',
        dest='strip_comments',
        action='store_true',
        default=False,
        help='remove comments')

    group.add_argument(
        '-r', '--reindent',
        dest='reindent',
        action='store_true',
        default=False,
        help='reindent statements')

    group.add_argument(
        '--indent_width',
        dest='indent_width',
        default=2,
        type=int,
        help='indentation width (defaults to 2 spaces)')

    group.add_argument(
        '--indent_after_first',
        dest='indent_after_first',
        action='store_true',
        default=False,
        help='indent after first line of statement (e.g. SELECT)')

    group.add_argument(
        '--indent_columns',
        dest='indent_columns',
        action='store_true',
        default=False,
        help='indent all columns by indent_width instead of keyword length')

    group.add_argument(
        '-a', '--reindent_aligned',
        action='store_true',
        default=False,
        help='reindent statements to aligned format')

    group.add_argument(
        '-s', '--use_space_around_operators',
        action='store_true',
        default=False,
        help='place spaces around mathematical operators')

    group.add_argument(
        '--wrap_after',
        dest='wrap_after',
        default=0,
        type=int,
        help='Column after which lists should be wrapped')

    group.add_argument(
        '--comma_first',
        dest='comma_first',
        default=False,
        type=bool,
        help='Insert linebreak before comma (default False)')

    group.add_argument(
        '--compact',
        dest='compact',
        default=False,
        type=bool,
        help='Try to produce more compact output (default False)')

    group.add_argument(
        '--encoding',
        dest='encoding',
        default='utf-8',
        help='Specify the input encoding (default utf-8)')

    return parser


def _error(msg):
    """Print msg and optionally exit with return code exit_."""
    sys.stderr.write(f'[ERROR] {msg}\n')
    return 1


def _process_file(filename, args):
    """Process a single file with the given formatting options.

    Returns 0 on success, 1 on error.
    """
    # Check for incompatible option combinations first
    if filename == '-' and args.inplace:
        return _error('Cannot use --in-place with stdin')

    # Read input
    if filename == '-':  # read from stdin
        wrapper = TextIOWrapper(sys.stdin.buffer, encoding=args.encoding)
        try:
            data = wrapper.read()
        finally:
            wrapper.detach()
    else:
        try:
            with open(filename, encoding=args.encoding) as f:
                data = ''.join(f.readlines())
        except OSError as e:
            return _error(f'Failed to read {filename}: {e}')

    # Format the SQL before opening the destination. Opening it truncates
    # the file, so a formatting error would otherwise leave it empty.
    formatter_opts = vars(args)
    try:
        formatter_opts = sqlparse.formatter.validate_options(formatter_opts)
    except SQLParseError as e:
        return _error(f'Invalid options: {e}')

    try:
        s = sqlparse.format(data, **formatter_opts)
    except SQLParseError as e:
        return _error(f'Failed to format {filename}: {e}')

    # Write output
    if args.inplace:
        outfile = filename
    elif args.outfile:
        outfile = args.outfile
    else:
        sys.stdout.write(s)
        sys.stdout.flush()
        return 0

    try:
        with open(outfile, 'w', encoding=args.encoding) as stream:
            stream.write(s)
    except OSError as e:
        return _error(f'Failed to open {outfile}: {e}')
    return 0


def _split_codes(value):
    if value is None:
        return None
    return [c.strip() for c in value.split(',') if c.strip()]


def _read_input(filename, encoding):
    """Return file contents; raises OSError on read failure."""
    if filename == '-':
        wrapper = TextIOWrapper(sys.stdin.buffer, encoding=encoding)
        try:
            return wrapper.read()
        finally:
            wrapper.detach()
    with open(filename, encoding=encoding) as f:
        return f.read()


def _lint_main(args):
    """Run lint mode. Exit status: 2 on error, 1 if findings, else 0."""
    if args.inplace or args.outfile:
        _error('--lint cannot be combined with --in-place or -o/--outfile')
        return 2

    select = _split_codes(args.lint_select)
    ignore = _split_codes(args.lint_ignore)
    try:
        sqlparse.linting.active_rules(select, ignore)
    except ValueError as e:
        _error(str(e))
        return 2

    had_error = False
    found = False
    for filename in args.filename:
        name = '<stdin>' if filename == '-' else filename
        try:
            data = _read_input(filename, args.encoding)
        except (OSError, UnicodeDecodeError) as e:
            _error(f'Failed to read {filename}: {e}')
            had_error = True
            continue
        for diag in sqlparse.lint(data, select=select, ignore=ignore):
            sys.stdout.write(f'{name}:{diag}\n')
            found = True
    sys.stdout.flush()
    if had_error:
        return 2
    return 1 if found else 0


def main(args=None):
    parser = create_parser()
    args = parser.parse_args(args)

    if args.lint:
        return _lint_main(args)

    # Validate argument combinations
    if len(args.filename) > 1:
        if args.outfile:
            return _error('Cannot use -o/--outfile with multiple files')
        if not args.inplace:
            return _error('Multiple files require --in-place flag')

    # Process all files
    exit_code = 0
    for filename in args.filename:
        result = _process_file(filename, args)
        if result != 0:
            exit_code = result
            # Continue processing remaining files even if one fails

    return exit_code
