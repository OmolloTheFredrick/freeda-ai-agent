"""`python -m freeda_core.ihsan_demo` runs the walkthrough; `--send <id>` raises
a real approval card for a held draft; `--dashboard [--open]` writes the one-page
approvals/audit/registers dashboard; `--scan` runs one live-inbox scan and
`--scan-loop` runs the scan cycle in the foreground."""
import json
import sys

from . import open_dashboard, run_send, walkthrough, write_dashboard

if __name__ == "__main__":
    argv = sys.argv[1:]
    if argv and argv[0] == "--send":
        print(run_send(argv[1] if len(argv) > 1 else "mail-1"))
    elif argv and argv[0] == "--dashboard":
        location = write_dashboard()
        print(location)
        if "--open" in argv:
            open_dashboard(location)
    elif argv and argv[0] == "--scan":
        from . import scan_cycle

        print(json.dumps(scan_cycle.run_once(), indent=2))
    elif argv and argv[0] == "--scan-loop":
        from . import scan_cycle

        scan_cycle.serve_forever()
    else:
        walkthrough()