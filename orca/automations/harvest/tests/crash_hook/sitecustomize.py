"""Loaded by the precheck in a test that puts this folder on PYTHONPATH: with HARVEST_DIE_AFTER set to
comma-separated file names, the process kills itself right after it replaces the first of them, as a crash
between two state writes would."""
import os
import signal

_names = [n for n in os.environ.get("HARVEST_DIE_AFTER", "").split(",") if n]
if _names:
    _replace = os.replace

    def _replace_then_die(src, dst, *args, **kwargs):
        _replace(src, dst, *args, **kwargs)
        if os.path.basename(str(dst)) in _names:
            os.kill(os.getpid(), signal.SIGKILL)

    os.replace = _replace_then_die
