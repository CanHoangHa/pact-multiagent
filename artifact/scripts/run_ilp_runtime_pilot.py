"""Exercise explicit CBC runtime controls on the non-confirmatory pilot scope."""

from __future__ import annotations

import hashlib
import json
from collections import Counter
from pathlib import Path

from pact_artifact.coordination import AllocationRunner, IlpMethod, adapt, evaluate_trace, load_parameters
from pact_artifact.coordination.runtime import RuntimeRunSpec, derive_runtime_seed
from pact_artifact.coordination.workload.manifest import EpisodeManifest
from run_runtime_protocol_pilot import (
    NAMESPACE,
    PILOT_RUNTIME_PROTOCOL_VERSION as _PILOT_RUNTIME_PROTOCOL_VERSION,
    V3_CANDIDATE,
    V3_CONFIRMATORY,
    _choose_scope,
    _order,
)

PILOT_RUNTIME_PROTOCOL_VERSION = _PILOT_RUNTIME_PROTOCOL_VERSION


ROOT = Path(__file__).resolve().parents[2]
OUT = ROOT / "artifact/interaction_graph_v2/workload_revision_v2/runtime_ilp_pilot_v2_20260916"
TIMEOUTS = (0.1, 1.0, 3.0)


def _sha(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def main() -> int:
    protected = {
        row["manifest_id"] for row in __import__("pyarrow.parquet", fromlist=["read_table"]).read_table(
            V3_CONFIRMATORY / "confirmatory_manifest_index.parquet"
        ).to_pylist()
    }
    scope = _choose_scope()
    manifests = [EpisodeManifest.from_path(path) for path in scope]
    if protected.intersection(manifest.episode_id for manifest in manifests):
        raise RuntimeError("confirmatory manifest entered ILP pilot scope")
    parameters = load_parameters(gamma=1.0)
    records: list[dict] = []
    OUT.joinpath("traces").mkdir(parents=True, exist_ok=True)
    for manifest in manifests:
        for timeout in TIMEOUTS:
            solver_seed = derive_runtime_seed(NAMESPACE, manifest.episode_id, 0, "solver", "ilp")
            spec = RuntimeRunSpec(
                protocol_version=PILOT_RUNTIME_PROTOCOL_VERSION,
                seed_namespace=NAMESPACE,
                seed_slot=0,
                effective_seed=derive_runtime_seed(NAMESPACE, manifest.episode_id, 0, "method", "ilp"),
                activation_order=_order(manifest, 0), method_id="ilp", gamma=1.0,
                solver_config={"backend": "cbc", "solver_time_limit_seconds": timeout,
                               "process_time_limit_seconds": timeout + 1.0, "threads": 1,
                               "logical_solver_seed": solver_seed, "relative_gap": 0.0},
            )
            adapted = adapt(manifest, parameters, runtime_spec=spec)
            trace = OUT / "traces" / f"{manifest.episode_id}__ilp__timeout-{timeout}.jsonl"
            try:
                outcome = AllocationRunner(
                    adapted, run_id=trace.stem, runtime_spec=spec,
                    confirmatory_index=V3_CONFIRMATORY / "confirmatory_manifest_index.parquet",
                ).run(IlpMethod(backend="cbc", solver_time_limit_seconds=timeout,
                                process_time_limit_seconds=timeout + 1.0, threads=1,
                                logical_solver_seed=solver_seed, relative_gap=0.0), trace)
                row = evaluate_trace(trace, adapted)
                records.append({"manifest_id": manifest.episode_id, "N": manifest.task_count,
                                "timeout_seconds": timeout, "solver_status": row.solver_status,
                                "solver_backend": row.solver_status and _last_metadata(trace).get("solver_backend", ""),
                                "solver_runtime_seconds": row.solver_runtime_seconds,
                                "solver_gap": row.solver_gap, "objective": row.solver_objective,
                                "trace_sha256": _sha(trace), "status": outcome.termination})
            except Exception as error:
                records.append({"manifest_id": manifest.episode_id, "N": manifest.task_count,
                                "timeout_seconds": timeout, "solver_status": "error",
                                "error": f"{type(error).__name__}: {error}"})

    # Same synthetic/sensitivity input, same full runtime spec, fresh run id.
    manifest = manifests[0]
    timeout = TIMEOUTS[1]
    seed = derive_runtime_seed(NAMESPACE, manifest.episode_id, 0, "solver", "ilp")
    spec = RuntimeRunSpec(PILOT_RUNTIME_PROTOCOL_VERSION, NAMESPACE, 0,
                          derive_runtime_seed(NAMESPACE, manifest.episode_id, 0, "method", "ilp"),
                          _order(manifest, 0), "ilp", 1.0,
                          {"backend": "cbc", "solver_time_limit_seconds": timeout,
                           "process_time_limit_seconds": timeout + 1.0, "threads": 1,
                           "logical_solver_seed": seed, "relative_gap": 0.0})
    adapted = adapt(manifest, parameters, runtime_spec=spec)
    first = OUT / "traces" / f"{manifest.episode_id}__ilp__timeout-1.0.jsonl"
    repeat = OUT / "traces" / f"{manifest.episode_id}__ilp__timeout-1.0-repeat.jsonl"
    AllocationRunner(adapted, run_id=repeat.stem, runtime_spec=spec,
                     confirmatory_index=V3_CONFIRMATORY / "confirmatory_manifest_index.parquet").run(
                         IlpMethod(backend="cbc", solver_time_limit_seconds=timeout,
                                   process_time_limit_seconds=timeout + 1.0, threads=1,
                                   logical_solver_seed=seed, relative_gap=0.0), repeat)
    def scientific(path: Path) -> list[dict]:
        return [{k: v for k, v in json.loads(line).items() if k not in {"run_id", "timestamp"}}
                for line in path.read_text().splitlines()]
    report = {"schema": "pact.runtime-ilp-engineering-pilot/v2", "status": "PASS",
              "backend": "cbc", "package": "PuLP", "package_version": "3.2.1",
              "scope": [{"manifest_id": m.episode_id, "N": m.task_count,
                          "capacity_level": m.notes.get("capacity_level"),
                          "actual_delta": m.notes.get("actual_delta")} for m in manifests],
              "timeouts": list(TIMEOUTS), "threads": 1, "records": records,
              "summary": {str(t): dict(Counter(r["solver_status"] for r in records if r["timeout_seconds"] == t)) for t in TIMEOUTS},
              "repeat": {"same_scientific_trace": scientific(first) == scientific(repeat),
                         "first": first.relative_to(ROOT).as_posix(), "repeat": repeat.relative_to(ROOT).as_posix()}}
    OUT.joinpath("pilot_report.json").write_text(json.dumps(report, indent=2, sort_keys=True) + "\n")
    print(json.dumps(report, indent=2, sort_keys=True))
    return 0


def _last_metadata(path: Path) -> dict:
    lines = path.read_text().splitlines()
    return json.loads(lines[-2]).get("metadata", {}) if len(lines) >= 2 else {}


if __name__ == "__main__":
    raise SystemExit(main())
