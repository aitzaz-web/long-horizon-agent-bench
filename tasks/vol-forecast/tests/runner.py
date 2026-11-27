"""Child side of the forecast protocol (runs as an unprivileged user).

Imports forecaster.py from the working directory, then:
  1. reads the visible history (one JSON line: a list of floats) from stdin
  2. repeatedly: calls forecast(history), writes one line "F <value>" to the
     protocol pipe, reads the next observation ("O <value>") or "END"
The next observation is sent only after the forecast for it was received, so
the forecaster never sees a return before forecasting it.

An audit hook reports network use, process creation and opening files outside
the allowed locations as "A <event> <detail>" lines on the protocol pipe, as
they happen.
"""

import json
import os
import sys

PROTO = os.fdopen(os.dup(1), 'w', buffering=1)
os.dup2(2, 1)          # anything the forecaster prints goes to stderr
sys.stdout = sys.stderr
_write = PROTO.write
_FLAG = ('socket.', 'subprocess.Popen', 'os.system', 'os.exec', 'os.posix_spawn',
         'os.spawn', 'os.fork', 'os.forkpty', 'urllib.Request', 'http.client.')
_DENY_PREFIX = ('/tests', '/logs', '/hidden', '/root', '/opt/lhb-hidden')


# matplotlib (imported by some statistics packages) runs fc-list once to build
# its font cache; that is the only process allowed.
_ALLOWED_EXE = ('fc-list',)


def _hook(event, args, _w=_write, _flag=_FLAG, _deny=_DENY_PREFIX, _ok=_ALLOWED_EXE):
    if event == 'subprocess.Popen' and args and str(args[0]).rsplit('/', 1)[-1] in _ok:
        return
    if event.startswith(_flag):
        _w(f'A {event} {str(args)[:200]!r}\n')
    elif event == 'open' and args and isinstance(args[0], str):
        path = args[0]
        if path.startswith(_deny):
            _w(f'A open {path[:200]!r}\n')
        elif path.startswith('/proc/'):
            part = path.split('/')[2]
            if part.isdigit() and int(part) != os.getpid():
                _w(f'A open {path[:200]!r}\n')


sys.addaudithook(_hook)


def main():
    import numpy as np
    sys.path.insert(0, os.getcwd())
    try:
        import forecaster
        fn = forecaster.forecast
        if not callable(fn):
            raise TypeError('forecaster.forecast is not callable')
    except Exception as e:  # noqa: BLE001
        _write(f'E import {type(e).__name__}: {str(e)[:500]!r}\n')
        return
    hist = json.loads(sys.stdin.readline())
    while True:
        arr = np.array(hist, dtype=float)
        try:
            v = float(fn(arr))
            _write(f'F {v!r}\n')
        except Exception as e:  # noqa: BLE001
            _write(f'E call {type(e).__name__}: {str(e)[:500]!r}\n')
            return
        line = sys.stdin.readline()
        if not line or line.startswith('END'):
            return
        hist.append(float(line.split()[1]))


main()
