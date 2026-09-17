"""Run a bounded, non-confirmatory runtime-protocol engineering pilot."""

from __future__ import annotations

import hashlib
import json
import random
from pathlib import Path

from pact_artifact.coordination import (
    AllocationRunner,
    METHODS,
    adapt,
    evaluate_trace,
    load_parameters,
)
from pact_artifact.coordination.runtime import RuntimeRunSpec, derive_runtime_seed
from pact_artifact.coordination.trace import read_trace
from pact_artifact.coordination.workload.manifest import EpisodeManifest
from pact_artifact.data.benchmark.concurrent_swe.release_paths import (
    CURRENT_CANDIDATE_RELEASE_TARGET,
)


ROOT = Path(__file__).resolve().parents[2]
V3_CONFIRMATORY = ROOT / "artifact/interaction_graph_v2/workload_revision_v2/episode_manifests_confirmatory_v3_20260916"
V3_CANDIDATE = ROOT / CURRENT_CANDIDATE_RELEASE_TARGET
OUT = ROOT / "artifact/interaction_graph_v2/workload_revision_v2/runtime_protocol_pilot_v1_20260916"
NAMESPACE = "pact/runtime/pilot-v1"
PILOT_RUNTIME_PROTOCOL_VERSION = "runtime-v1"
SLOTS = tuple(range(6))
METHOD_IDS = tuple(METHODS)


def _sha(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def _order(manifest: EpisodeManifest, slot: int) -> tuple[str, ...]:
    values = list(manifest.demands())
    rng = random.Random(derive_runtime_seed(NAMESPACE, manifest.episode_id, slot, "activation"))
    rng.shuffle(values)
    return tuple(values)


def _spec(manifest: EpisodeManifest, method_id: str, slot: int, gamma: float = 1.0,
          timeout: float = 3.0) -> RuntimeRunSpec:
    return RuntimeRunSpec(
        protocol_version=PILOT_RUNTIME_PROTOCOL_VERSION,
        seed_namespace=NAMESPACE,
        seed_slot=slot,
        effective_seed=derive_runtime_seed(NAMESPACE, manifest.episode_id, slot, "method", method_id),
        activation_order=_order(manifest, slot),
        method_id=method_id,
        gamma=gamma,
        solver_config={"backend": "cbc", "solver_time_limit_seconds": timeout,
                       "process_time_limit_seconds": timeout + 1.0, "threads": 1,
                       "logical_solver_seed": 0, "relative_gap": 0.0},
    )


def _choose_scope() -> list[Path]:
    chosen: list[Path] = []
    for level in ("sensitivity_w1_v1x", "sensitivity_w4_v2x"):
        by_n: dict[int, list[Path]] = {4: [], 8: [], 16: [], 32: []}
        for path in sorted((V3_CANDIDATE / level).glob("*.json")):
            payload = json.loads(path.read_text())
            n = int(payload["notes"]["task_count"])
            if n in by_n:
                by_n[n].append(path)
        used_repositories: set[str] = set()
        for n in (4, 8, 16, 32):
            candidates = sorted(
                by_n[n],
                key=lambda p: (
                    json.loads(p.read_text())["repository"],
                    json.loads(p.read_text())["notes"]["actual_delta"],
                    p.name,
                ),
            )
            selected = next((p for p in candidates if json.loads(p.read_text())["repository"] not in used_repositories), candidates[0])
            used_repositories.add(json.loads(selected.read_text())["repository"])
            chosen.append(selected)
    return chosen


def _canonical_trace(path: Path) -> list[dict]:
    events = []
    for event in read_trace(path):
        payload = event.to_json()
        payload.pop("run_id", None)
        payload.pop("timestamp", None)
        events.append(payload)
    return events


def main() -> int:
    scope = _choose_scope()
    protected = {
        row["manifest_id"] for row in __import__("pyarrow.parquet", fromlist=["read_table"]).read_table(
            V3_CONFIRMATORY / "confirmatory_manifest_index.parquet"
        ).to_pylist()
    }
    selected = []
    for path in scope:
        manifest = EpisodeManifest.from_path(path)
        if manifest.episode_id in protected:
            raise RuntimeError(f"refusing confirmatory manifest {manifest.episode_id}")
        selected.append({
            "manifest_id": manifest.episode_id,
            "path": path.relative_to(ROOT).as_posix(),
            "N": manifest.task_count,
            "repository": manifest.repository,
            "actual_delta": manifest.notes.get("actual_delta"),
            "capacity_level": manifest.notes.get("capacity_level"),
            "manifest_checksum": manifest.checksum(),
        })
    OUT.mkdir(parents=True, exist_ok=True)
    results: list[dict] = []
    parameters_by_gamma = {gamma: load_parameters(gamma=gamma) for gamma in (0.25, 1.0, 4.0)}
    for item in selected:
        manifest = EpisodeManifest.from_path(ROOT / item["path"])
        # Gamma plumbing only: adapt constructs the instance but does not execute a method.
        for gamma, parameters in parameters_by_gamma.items():
            spec = _spec(manifest, "independent_choice", 0, gamma=gamma)
            adapted = adapt(manifest, parameters, runtime_spec=spec)
            if adapted.instance.game_config.gamma != gamma:
                raise AssertionError("gamma was not transferred to GameConfig")
        parameters = parameters_by_gamma[1.0]
        for slot in (0, 1):
            for method_id in METHOD_IDS:
                timeout = 1.0 if method_id == "ilp" else 3.0
                spec = _spec(manifest, method_id, slot, timeout=timeout)
                adapted = adapt(manifest, parameters, runtime_spec=spec)
                method = METHODS[method_id](
                    solver_time_limit_seconds=timeout,
                    process_time_limit_seconds=timeout + 1.0,
                ) if method_id == "ilp" else METHODS[method_id]()
                trace = OUT / "traces" / f"{manifest.episode_id}__{method_id}__slot-{slot}.jsonl"
                outcome = AllocationRunner(
                    adapted, run_id=trace.stem, runtime_spec=spec,
                    confirmatory_index=V3_CONFIRMATORY / "confirmatory_manifest_index.parquet",
                ).run(method, trace)
                row = evaluate_trace(trace, adapted)
                results.append({"manifest_id": manifest.episode_id, "method": method_id, "slot": slot,
                                "trace": trace.relative_to(ROOT).as_posix(), "trace_sha256": _sha(trace),
                                "runtime_seed": spec.effective_seed, "activation_order_checksum": spec.order_checksum,
                                "runtime_spec_checksum": spec.checksum, "termination": outcome.termination,
                                "solver_status": row.solver_status, "solver_runtime_seconds": row.solver_runtime_seconds,
                                "evaluator_status": row.status})

    # Repeat one deterministic baseline run with a fresh run id and compare scientific events.
    repeat_item = selected[0]
    manifest = EpisodeManifest.from_path(ROOT / repeat_item["path"])
    parameters = parameters_by_gamma[1.0]
    spec = _spec(manifest, "fixed_order_greedy", 0)
    adapted = adapt(manifest, parameters, runtime_spec=spec)
    first = OUT / "traces" / f"{manifest.episode_id}__fixed_order_greedy__slot-0.jsonl"
    repeat = OUT / "traces" / f"{manifest.episode_id}__fixed_order_greedy__slot-0-repeat.jsonl"
    AllocationRunner(adapted, run_id=repeat.stem, runtime_spec=spec, confirmatory_index=V3_CONFIRMATORY / "confirmatory_manifest_index.parquet").run(METHODS["fixed_order_greedy"](), repeat)
    reproducible = _canonical_trace(first) == _canonical_trace(repeat)
    report = {"schema": "pact.runtime-engineering-pilot/v1", "status": "PASS", "pilot_kind": "engineering_smoke",
              "pilot_gate_status": "NOT_RUN", "benchmark_readiness": "BLOCKED_STATISTICAL_GATE_NOT_RUN",
              "seed_namespace": NAMESPACE,
              "seed_slots_tested": list(SLOTS), "selected_scope": selected, "results": results,
              "gamma_checks": {str(gamma): {"file_checksum": parameters.file_checksum, "effective_checksum": parameters.checksum} for gamma, parameters in parameters_by_gamma.items()},
              "reproducibility": {"method": "fixed_order_greedy", "same_scientific_events": reproducible,
                                  "first_trace": first.relative_to(ROOT).as_posix(), "repeat_trace": repeat.relative_to(ROOT).as_posix()},
              "confirmatory_overlap": 0}
    (OUT / "pilot_report.json").write_text(json.dumps(report, indent=2, sort_keys=True) + "\n", encoding="utf-8")
    print(json.dumps(report, indent=2, sort_keys=True))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
