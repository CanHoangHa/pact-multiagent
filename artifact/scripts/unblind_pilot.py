"""Release method labels only after a frozen pilot gate PASS decision."""

from __future__ import annotations

import argparse
import hashlib
import json
import sys
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[2]
if str(REPO_ROOT / "artifact") not in sys.path:
    sys.path.insert(0, str(REPO_ROOT / "artifact"))

from pact_artifact.analysis import opaque_method_labels  # noqa: E402
from pact_artifact.coordination.protocol import (  # noqa: E402
    load_runtime_protocol,
    method_registry_checksum,
)
from pact_artifact.pilot_gate import (  # noqa: E402
    _artifact_path,
    canonical_digest,
    load_pilot_gate,
    verify_bound_artifacts,
)


def _read_json(path: str | Path) -> dict[str, object]:
    try:
        value = json.loads(Path(path).read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError) as error:
        raise ValueError(f"cannot read JSON artifact at {path}") from error
    if not isinstance(value, dict):
        raise ValueError(f"JSON artifact at {path} must be an object")
    return value


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--blinded-summary", required=True)
    parser.add_argument("--raw-summary", required=True)
    parser.add_argument("--gate-report", required=True)
    parser.add_argument("--config", default="artifact/configs/pilot_gate.yaml")
    parser.add_argument("--protocol", default="artifact/configs/runtime_protocol.yaml")
    parser.add_argument("--output", required=True)
    args = parser.parse_args(argv)
    try:
        config = load_pilot_gate(args.config)
        protocol = load_runtime_protocol(args.protocol)
        blinded = _read_json(args.blinded_summary)
        raw = _read_json(args.raw_summary)
        gate = _read_json(args.gate_report)
        decision = gate.get("decision")
        if not isinstance(decision, dict) or decision.get("status") != "PASS":
            raise ValueError("unblind requires a frozen pilot gate PASS report")
        if gate.get("schema_version") != "pilot-gate-report-v2":
            raise ValueError("gate report schema is not the registered immutable schema")
        if gate.get("pilot_gate_config_checksum") != config.checksum:
            raise ValueError("gate report is bound to a different pilot config")
        if blinded.get("blinded") is not True:
            raise ValueError("blinded summary is not marked blinded")
        pilot_binding = blinded.get("pilot_gate")
        if not isinstance(pilot_binding, dict) or pilot_binding.get("config_checksum") != config.checksum:
            raise ValueError("blinded summary is bound to a different pilot config")
        binding = gate.get("binding")
        if not isinstance(binding, dict):
            raise ValueError("gate report provenance binding is missing")
        if binding.get("summary_sha256") not in {
            hashlib.sha256(Path(args.blinded_summary).read_bytes()).hexdigest(),
            canonical_digest(blinded),
        }:
            raise ValueError("gate report is bound to a different blinded summary")
        if canonical_digest({"decision": decision, "binding": binding}) != gate.get("decision_id"):
            raise ValueError("gate report decision ID does not match its immutable binding")
        clean_binding = binding.get("clean_reproduction")
        if not isinstance(clean_binding, dict) or clean_binding.get("evaluator_verified") is not True:
            raise ValueError("gate report lacks verified clean reproduction")
        if binding.get("protocol_checksum") != protocol.checksum:
            raise ValueError("gate report is bound to a different runtime protocol")
        if binding.get("method_registry_checksum") != method_registry_checksum(protocol):
            raise ValueError("gate report is bound to a different method registry")
        artifact_failures = verify_bound_artifacts(
            clean_binding, base_dir=clean_binding.get("artifact_base_dir")
        )
        if artifact_failures:
            raise ValueError("bound artifact verification failed: " + "; ".join(artifact_failures))
        if raw.get("evidence_classes") != [config.required_evidence_class]:
            raise ValueError("raw summary is not a pilot-only summary")
        raw_provenance = raw.get("provenance")
        blinded_provenance = blinded.get("provenance")
        if not isinstance(raw_provenance, dict) or not isinstance(blinded_provenance, dict):
            raise ValueError("raw and blinded summaries lack provenance")
        if any(raw_provenance.get(key) != value for key, value in blinded_provenance.items()):
            raise ValueError("raw and blinded summaries have different provenance")
        raw_pilot_gate = raw.get("pilot_gate")
        if not isinstance(raw_pilot_gate, dict):
            raise ValueError("raw summary pilot_gate binding is missing or malformed")
        if raw_pilot_gate.get("config_checksum") != config.checksum:
            raise ValueError("raw summary is bound to a different pilot config")
        raw_path = _artifact_path(
            clean_binding.get("raw_summary_path"),
            "raw_summary_path",
            Path(clean_binding["artifact_base_dir"]),
        )
        if raw_path != Path(args.raw_summary).resolve():
            raise ValueError("raw summary path does not match the clean reproduction commitment")
        mapping = opaque_method_labels(protocol, config.commitment)
        released = dict(raw)
        released["unblinding"] = {
            "schema_version": "pilot-unblinding-v1",
            "gate_report_sha256": hashlib.sha256(
                Path(args.gate_report).read_bytes()
            ).hexdigest(),
            "pilot_gate_config_checksum": config.checksum,
            "label_to_method": {label: method for method, label in mapping.items()},
        }
        destination = Path(args.output)
        if destination.exists():
            raise ValueError(f"refusing to overwrite immutable unblinding output at {destination}")
        destination.parent.mkdir(parents=True, exist_ok=True)
        destination.write_text(
            json.dumps(released, indent=2, sort_keys=True) + "\n", encoding="utf-8"
        )
    except (OSError, TypeError, ValueError, KeyError) as error:
        print(f"unblind refused: {error}", file=sys.stderr)
        return 2
    print(f"unblinded pilot -> {destination}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
