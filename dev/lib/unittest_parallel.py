"""Runs a folder's unittest tests in parallel processes, as `python3 -m unittest discover -s <folder>` would.

    python3 dev/lib/unittest_parallel.py <folder> [--first <module>]...

Each process runs a few tests from a shared queue, with its own HOME and TMPDIR under the caller's TMPDIR, so
tests that write there never meet. As many processes run at once as there are CPUs. The tests of each --first
module go into the queue first and one at a time, so the slow ones start at once instead of last.
TEST_PART=<k>/<n> runs every n-th test, starting at the k-th, so CI can split one folder across jobs.
Prints the output of every process that failed, then one summary line, and exits 1 if any test failed.
"""
import argparse
import os
import queue
import shutil
import subprocess
import sys
import tempfile
import threading
import time
import unittest

CHUNK = 4


def test_ids(suite):
    for t in suite:
        if isinstance(t, unittest.TestSuite):
            yield from test_ids(t)
        else:
            yield t.id()


def part(ids):
    k, n = (int(x) for x in os.environ.get("TEST_PART", "1/1").split("/"))
    return ids[k - 1::n]


def main():
    p = argparse.ArgumentParser()
    p.add_argument("folder")
    p.add_argument("--first", action="append", default=[])
    args = p.parse_args()
    folder = os.path.abspath(args.folder)
    sys.path.insert(0, folder)
    suite = unittest.defaultTestLoader.discover(folder, top_level_dir=folder)
    ids = list(test_ids(suite))
    broken = [i for i in ids if i.startswith("unittest.loader._FailedTest")]
    if broken:
        # an import error: let unittest itself report it
        return subprocess.call([sys.executable, "-m", "unittest", "discover", "-s", folder])
    first = [i for i in ids if i.split(".")[0] in args.first]
    ids = part(first + [i for i in ids if i not in first])

    work = queue.Queue()
    for i in ids:
        if i.split(".")[0] in args.first:
            work.put([i])
    rest = [i for i in ids if i.split(".")[0] not in args.first]
    for n in range(0, len(rest), CHUNK):
        work.put(rest[n:n + CHUNK])

    failed, lock = [], threading.Lock()
    base = tempfile.mkdtemp(prefix="unittest-parallel.")

    def worker():
        while True:
            try:
                chunk = work.get_nowait()
            except queue.Empty:
                return
            sandbox = tempfile.mkdtemp(dir=base)
            home = os.path.join(sandbox, "home")
            os.makedirs(home)
            env = dict(os.environ, HOME=home, TMPDIR=sandbox)
            r = subprocess.run([sys.executable, "-m", "unittest", *chunk], cwd=folder, env=env,
                               stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True)
            if r.returncode != 0:
                with lock:
                    failed.append(r.stdout)

    start = time.time()
    threads = [threading.Thread(target=worker) for _ in range(os.cpu_count() or 2)]
    for t in threads:
        t.start()
    for t in threads:
        t.join()
    shutil.rmtree(base, ignore_errors=True)
    for out in failed:
        print(out, end="")
    took = time.time() - start
    print(f"Ran {len(ids)} tests in {took:.1f}s in parallel: {'FAILED' if failed else 'OK'}")
    return 1 if failed else 0


if __name__ == "__main__":
    sys.exit(main())
