"""pytest plugin: make every compiled extension module of arch unavailable.

Importing one raises ImportError, as when arch is installed without its
binaries, so arch (and the code under test) must use its pure Python fallback.
The names of the blocked modules are appended to $LHB_BLOCKED_LOG.
"""

import importlib.machinery
import os
import sys


class _BlockArchExtensions:
    def find_spec(self, name, path=None, target=None):
        if name != 'arch' and not name.startswith('arch.'):
            return None
        for finder in sys.meta_path:
            if finder is self or not hasattr(finder, 'find_spec'):
                continue
            spec = finder.find_spec(name, path, target)
            if spec is None:
                continue
            origin = spec.origin or ''
            if (isinstance(spec.loader, importlib.machinery.ExtensionFileLoader)
                    or origin.endswith(('.so', '.pyd'))):
                log = os.environ.get('LHB_BLOCKED_LOG')
                if log:
                    with open(log, 'a') as f:
                        f.write(name + '\n')
                raise ImportError(f'{name}: compiled extensions are disabled')
            return spec
        return None


sys.meta_path.insert(0, _BlockArchExtensions())
