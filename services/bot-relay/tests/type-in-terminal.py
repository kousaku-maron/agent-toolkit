"""Runs a command in a terminal and types one line of stdin at each prompt that ends in ": ".

Prints everything the terminal showed, with the echo of what was typed if there was one.
"""
import os
import pty
import sys

lines = sys.stdin.read().splitlines()
pid, terminal = pty.fork()
if pid == 0:
    os.execvp(sys.argv[1], sys.argv[1:])
shown = b""
while True:
    try:
        data = os.read(terminal, 4096)
    except OSError:  # Linux raises EIO when the command ends.
        break
    if not data:
        break
    shown += data
    if lines and shown.endswith(b": "):
        os.write(terminal, lines.pop(0).encode() + b"\r")
sys.stdout.buffer.write(shown)
sys.exit(os.waitstatus_to_exitcode(os.waitpid(pid, 0)[1]))
