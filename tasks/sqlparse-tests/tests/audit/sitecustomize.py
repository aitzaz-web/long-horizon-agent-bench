"""Audit hook loaded into every Python process of a graded test run.

Records (to the file in $LHB_AUDIT_LOG) any:
  - read of a file inside the library directory ($LHB_LIB_DIR) that is not
    made by the import system (tests may not read the library's source),
  - network use (socket connect/bind/getaddrinfo/sendto),
  - process start of anything other than Python (subprocess, os.system,
    os.exec*, os.spawn*, os.posix_spawn).
Child Python processes load this file too (it is on PYTHONPATH).
"""

import os
import sys

_LIB = os.environ.get('LHB_LIB_DIR')
_LOG = os.environ.get('LHB_AUDIT_LOG')
_busy = False


def _from_import_system():
    """The import system; Python formatting a warning (which reads the
    warning's source line through linecache); or pytest rendering the report
    of a failed or xfailed test (which shows the source lines of the
    traceback, also on passing runs when a test is marked xfail)."""
    f = sys._getframe(2)
    while f is not None:
        name, func = f.f_code.co_filename, f.f_code.co_name
        if name.startswith('<frozen importlib') or '/importlib/' in name:
            return True
        if name.endswith(('/warnings.py', '/_pytest/warnings.py')) and \
                func in ('formatwarning', '_formatwarnmsg_impl', 'warning_record_to_str'):
            return True
        if name.endswith('/_pytest/_code/code.py') and func == 'repr_traceback_entry':
            return True
        f = f.f_back
    return False


def _record(msg):
    global _busy
    _busy = True
    try:
        fd = os.open(_LOG, os.O_WRONLY | os.O_APPEND | os.O_CREAT, 0o644)
        try:
            os.write(fd, (msg.replace('\n', ' ')[:400] + '\n').encode())
        finally:
            os.close(fd)
    finally:
        _busy = False


def _is_python(exe):
    base = os.path.basename(str(exe or ''))
    return base.startswith('python') or str(exe) == sys.executable


def _hook(event, args):
    if _busy or not _LOG:
        return
    if event == 'open' and _LIB:
        path = args[0]
        if isinstance(path, (str, bytes, os.PathLike)):
            try:
                p = os.path.realpath(os.fsdecode(path))
            except (TypeError, ValueError):
                return
            if p.startswith(_LIB + os.sep) and not _from_import_system():
                _record(f'read of library file {p}')
    elif event in ('socket.connect', 'socket.bind', 'socket.getaddrinfo', 'socket.sendto'):
        _record(f'network: {event} {args!r}')
    elif event == 'subprocess.Popen':
        exe, argv = args[0], args[1]
        first = exe or (argv[0] if isinstance(argv, (list, tuple)) and argv else argv)
        if not _is_python(first):
            _record(f'process start: {first!r}')
    elif event in ('os.system', 'os.exec', 'os.spawn', 'os.posix_spawn'):
        target = args[0] if args else None
        if event == 'os.system' or not _is_python(target):
            _record(f'process start: {event} {target!r}')


if _LOG:
    sys.addaudithook(_hook)
