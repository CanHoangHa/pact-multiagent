"""Run one bounded candidate-only ILP/HiGHS protocol pilot.

The pilot uses the checked-in runtime protocol and one N=4 sensitivity manifest. Its
trace is engineering evidence only; it is never a confirmatory benchmark result.
"""

from __future__ import annotations

import hashlib
import json
from pathlib import Path

from pact_artifact.coordination import (
    AllocationRunner,
    IlpMethod,
    adapt,
    evaluate_trace,
    load_parameters,
)
from pact_artifact.coordination.protocol import load_runtime_protocol
from pact_artifact.coordination.runtime import RuntimeRunSpec
from pact_artifact.coordination.workload.manifest import EpisodeManifest


ROOT = Path(__file__).resolve().parents[2]
V3_CANDIDATE = ROOT / (
    "artifact/interaction_graph_v3/workload_revision_v3/"
    "episode_manifests_candidate_v3_20260916"
)
V3_CONFIRMATORY = ROOT / (
    "artifact/interaction_graph_v2/workload_revision_v2/"
    "episode_manifests_confirmatory_v3_20260916"
)
OUT = ROOT / (
    "artifact/interaction_graph_v3/workload_revision_v3/"
    "runtime_ilp_pilot_highs_v3_20260917"
)
PROTOCOL = ROOT / "artifact/configs/runtime_protocol.yaml"
PARAMETERS = ROOT / "artifact/configs/parameters.yaml"
PILOT_LEVEL = "sensitivity_w1_v1x"


def _sha(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as stream:
        for chunk in iter(lambda: stream.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def _choose_scope() -> list[Path]:
    """Return exactly one smallest candidate manifest for the engineering pilot."""

    candidates = []
    for path in sorted((V3_CANDIDATE / PILOT_LEVEL).glob("*.json")):
        payload = json.loads(path.read_text(encoding="utf-8"))
        if int(payload.get("notes", {}).get("task_count", -1)) == 4:
            candidates.append((
                str(payload.get("repository", "")),
                float(payload.get("notes", {}).get("actual_delta", 0.0)),
                path.name,
                path,
            ))
    if not candidates:
        raise RuntimeError(f"no N=4 candidate manifest found under {PILOT_LEVEL}")
    return [min(candidates)[-1]]


def _protected_manifest_ids() -> set[str]:
    import pyarrow.parquet as parquet

    index = V3_CONFIRMATORY / "confirmatory_manifest_index.parquet"
    if not index.is_file():
        raise RuntimeError(f"confirmatory guard index is missing: {index}")
    return {str(row["manifest_id"]) for row in parquet.read_table(index).to_pylist()}


def _build_spec(protocol, manifest: EpisodeManifest) -> RuntimeRunSpec:
    return RuntimeRunSpec.from_protocol(
        protocol,
        episode_id=manifest.episode_id,
        task_ids=tuple(sorted(manifest.demands())),
        method_id="ilp",
        gamma=protocol.primary_gamma,
        seed_slot=0,
        repetition_index=0,
    )


def main() -> int:
    protocol = load_runtime_protocol(PROTOCOL)
    parameters = load_parameters(PARAMETERS, gamma=protocol.primary_gamma)
    scope = _choose_scope()
    protected = _protected_manifest_ids()
    manifest = EpisodeManifest.from_path(scope[0])
    if manifest.evidence_class not in {"candidate", "synthetic"}:
        raise RuntimeError(f"pilot requires candidate or synthetic evidence: {manifest.evidence_class}")
    if manifest.episode_id in protected:
        raise RuntimeError("confirmatory manifest entered ILP pilot scope")

    spec = _build_spec(protocol, manifest)
    episode = adapt(manifest, parameters, runtime_spec=spec)
    method = IlpMethod(
        backend=str(protocol.ilp["backend"]),
        solver_time_limit_seconds=protocol.ilp["solver_time_limit_seconds"],
        process_time_limit_seconds=protocol.ilp["process_time_limit_seconds"],
        threads=protocol.ilp["threads"],
        relative_gap=protocol.ilp["relative_gap"],
        runtime_protocol=protocol,
        episode_id=manifest.episode_id,
        seed_slot=spec.seed_slot,
        repetition_index=spec.repetition_index,
    )

    trace = OUT / "traces" / f"{manifest.episode_id}__ilp__slot-0__rep-0.jsonl"
    OUT.joinpath("traces").mkdir(parents=True, exist_ok=True)
    outcome = AllocationRunner(
        episode,
        run_id=trace.stem,
        runtime_spec=spec,
        confirmatory_index=V3_CONFIRMATORY / "confirmatory_manifest_index.parquet",
    ).run(method, trace)
    evaluated = evaluate_trace(trace, episode).as_dict()

    report = {
        "schema": "pact.runtime-ilp-pilot/v3",
        "status": "PASS" if evaluated.get("solver_status_canonical") == "OPTIMAL" else "BLOCKED",
        "artifact_role": "runtime_ilp_pilot",
        "evidence_class": "audit_only",
        "validation_status": "PASS",
        "freeze_status": "NOT_APPLICABLE",
        "execution_status": "COMPLETE",
        "supersedes": None,
        "pilot_only": True,
        "backend": protocol.ilp["backend"],
        "allocation_runner_invoked": True,
        "confirmatory_overlap": 0,
        "benchmark_readiness": (
            "READY"
            if evaluated.get("solver_status_canonical") == "OPTIMAL"
            and evaluated.get("solver_allocation_is_reportable") is True
            else "BLOCKED"
        ),
        "scope": {
            "manifest_id": manifest.episode_id,
            "path": scope[0].relative_to(ROOT).as_posix(),
            "task_count": manifest.task_count,
            "evidence_class": manifest.evidence_class,
            "manifest_checksum": manifest.checksum(),
        },
        "protocol": {
            "path": PROTOCOL.relative_to(ROOT).as_posix(),
            "checksum": protocol.checksum,
            "seed_slot": spec.seed_slot,
            "repetition_index": spec.repetition_index,
            "runtime_spec_checksum": spec.checksum,
        },
        "trace": {
            "path": trace.relative_to(ROOT).as_posix(),
            "sha256": _sha(trace),
            "termination": outcome.termination,
            "evaluator": evaluated,
        },
    }
    (OUT / "pilot_report.json").write_text(
        json.dumps(report, indent=2, sort_keys=True) + "\n",
        encoding="utf-8",
        newline="\n",
    )
    print(json.dumps(report, indent=2, sort_keys=True))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
