"""`python -m freeda_core.ihsan_demo` runs the walkthrough; `--send <id>` raises
a real approval card for a held draft."""
import sys

from . import run_send, walkthrough

if __name__ == "__main__":
    argv = sys.argv[1:]
    if argv and argv[0] == "--send":
        print(run_send(argv[1] if len(argv) > 1 else "mail-1"))
    else:
        walkthrough()