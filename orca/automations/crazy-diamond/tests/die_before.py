"""Runs a script of crazy-diamond and kills it right before its n-th write to the state folder.

    die_before.py <n> <script.py> [argument]...

Exits with KILLED then, and with the script's own code when it makes fewer writes.
"""
import os
import runpy
import sys

import test_crazy_diamond

KILLED = 99


def main(n, script, *args):
    sys.path.insert(0, test_crazy_diamond.SCRIPTS)
    import crazy_diamond
    left = int(n)

    def counted(write):
        def write_or_die(*a):
            nonlocal left
            left -= 1
            if left == 0:
                os._exit(KILLED)
            return write(*a)
        return write_or_die

    for name in ("write_json", "remove", "append_jsonl"):
        setattr(crazy_diamond, name, counted(getattr(crazy_diamond, name)))
    sys.argv = [script, *args]
    runpy.run_path(os.path.join(test_crazy_diamond.SCRIPTS, script), run_name="__main__")


if __name__ == "__main__":
    main(*sys.argv[1:])
