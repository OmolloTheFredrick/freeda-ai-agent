"""Run the offline Ihsan persona prototype and print a compact JSON summary."""
from __future__ import annotations

import argparse
import json
from pathlib import Path

from .harness import run_acceptance_harness
from .runner import PrototypeContext, run_all, run_phase


def _compact(result: dict) -> dict:
    return {"phase": result.get("phase"), "status": result.get("status"),
            "checks": result.get("checks") or result.get("acceptance_matrix") or {}}


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--phase", type=int, default=None, help="run one phase (0-9)")
    parser.add_argument("--state-root", default=None, help="prototype state directory")
    parser.add_argument("--acceptance", action="store_true", help="run the acceptance harness")
    args = parser.parse_args()
    context = PrototypeContext.build(args.state_root)
    if args.acceptance:
        payload = run_acceptance_harness(context)
    elif args.phase is None:
        results = run_all(context)
        payload = {"state_root": str(context.state_root),
                   "phases": [_compact(results[phase]) for phase in sorted(results)],
                   "audit": context.audit.verify()}
    else:
        payload = run_phase(context, args.phase)
    print(json.dumps(payload, indent=2, sort_keys=True, default=str))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
