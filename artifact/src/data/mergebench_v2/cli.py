from __future__ import annotations

import argparse, json
from .supervisor import SupervisorConfig

def main(argv=None) -> int:
    parser = argparse.ArgumentParser(description="Merge-Bench v2 bounded control plane")
    sub = parser.add_subparsers(dest="command", required=True)
    smoke = sub.add_parser("smoke", help="validate a bounded smoke plan; no production run")
    smoke.add_argument("--repo", action="append", required=True)
    smoke.add_argument("--max-repositories", type=int, default=5)
    sub.add_parser("production", help="intentionally disabled in implementation phase")
    args = parser.parse_args(argv)
    if args.command == "production":
        parser.error("production execution is disabled; use the bounded smoke plan")
    if len(args.repo) > args.max_repositories:
        parser.error("smoke plan exceeds configured repository bound")
    if len(set(args.repo)) != len(args.repo):
        parser.error("duplicate repository in smoke plan")
    print(json.dumps({"mode":"smoke-plan","repositories":args.repo,
                      "config":SupervisorConfig().__dict__,"executed":False}, default=str, indent=2))
    return 0

if __name__ == "__main__":
    raise SystemExit(main())

