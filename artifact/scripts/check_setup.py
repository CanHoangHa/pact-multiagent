"""Preflight a teammate machine before assigning confirmatory run cells."""

from __future__ import annotations

import argparse
import json
import shutil
import sys
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[2]
if str(REPO_ROOT / "artifact") not in sys.path:
    sys.path.insert(0, str(REPO_ROOT / "artifact"))

from pact_artifact.coordination import (  # noqa: E402
    ABLATION_METHODS,
    PRIMARY_METHODS,
    RQ3_METHODS,
    load_parameters,
)
from pact_artifact.coordination.workload import EpisodeManifest  # noqa: E402


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--manifest", action="append", default=[])
    parser.add_argument(
        "--manifest-list",
        action="append",
        default=[],
        help="UTF-8 file containing one manifest path per line; blank/# lines ignored",
    )
    parser.add_argument("--parameters", default="artifact/configs/parameters.yaml")
    parser.add_argument("--require-solver", action="store_true")
    args = parser.parse_args(argv)

    for list_path in args.manifest_list:
        for raw in Path(list_path).read_text(encoding="utf-8").splitlines():
            path = raw.strip()
            if path and not path.startswith("#"):
                args.manifest.append(path)

    parameters = load_parameters(args.parameters)
    manifests = []
    for path in args.manifest:
        manifest = EpisodeManifest.from_path(path)
        manifest.require_parameters_binding(parameters.file_checksum)
        manifests.append(
            {
                "path": str(Path(path)),
                "episode_id": manifest.episode_id,
                "evidence_class": manifest.evidence_class,
                "checksum": manifest.checksum(),
            }
        )

    solver = {"pulp_importable": False, "cbc_available": False}
    try:
        import pulp

        solver["pulp_importable"] = True
        solver["cbc_available"] = bool(pulp.PULP_CBC_CMD(msg=False).available())
    except ImportError:
        pass

    report = {
        "python": sys.version.split()[0],
        "git_available": shutil.which("git") is not None,
        "parameters_file_checksum": parameters.file_checksum,
        "effective_parameters_checksum": parameters.checksum,
        "primary_methods": list(PRIMARY_METHODS),
        "ablation_methods": list(ABLATION_METHODS),
        "rq3_methods": list(RQ3_METHODS),
        "solver": solver,
        "manifests": manifests,
    }
    print(json.dumps(report, indent=2, sort_keys=True))

    if not report["git_available"]:
        print("setup failed: git is unavailable", file=sys.stderr)
        return 2
    if args.require_solver and not solver["cbc_available"]:
        print(
            'setup failed: CBC is unavailable; install with `python -m pip install -e ".[solver]"`',
            file=sys.stderr,
        )
        return 3
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
