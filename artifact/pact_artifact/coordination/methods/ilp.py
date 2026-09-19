"""Exact optimum for small instances, with its status, bound, gap and runtime.

``docs/PLAN.md`` section 6.2 comparator 5 and milestone M8.  Two rules the plan states
and this module enforces in code:

* **a bare float is not a solver output.**  Every run reports a status, and an objective
  value is only ever paired with the status that says what it means.  A timeout's
  incumbent is not an optimum and must never be summarized as one downstream;
* **the objective is the system cost of PLAN 3.2**, including the ``2 gamma`` pair
  convention.  A factor-of-two drift between the ILP and the evaluator would make the
  optimality gap meaningless, so the objective is assembled from the same quantities the
  evaluator recomputes and is checked against exhaustive enumeration in the tests.

The model is a straightforward assignment formulation: one binary per (task, candidate),
one selection constraint per task, congestion linearized per resource by counting
occupancy levels, and conflict linearized per co-placed pair.
"""

from __future__ import annotations

import math
import hashlib
import json
import multiprocessing
import os
import re
import signal
import subprocess
import time
from dataclasses import dataclass
from itertools import combinations
from typing import Any, Mapping
from collections.abc import Sequence
from importlib import metadata as package_metadata
from pathlib import Path

from ...game import AgentId, Allocation, Bundle, system_cost
from ..contracts import (
    CoordinationInstance,
    CoordinationResult,
    RunBudget,
    TerminationReason,
)
from ..runtime import SolverConfig
from ..workload.demand import (
    is_repo_resource,
    is_worker_resource,
    parse_repo_resource,
    parse_worker_resource,
)

#: Solver statuses this artifact recognizes.  Anything else is an error, not a result.
SOLVER_STATUSES = (
    "optimal", "timed_out", "infeasible", "unbounded", "unavailable", "error",
)
CBC_MAX_SEED = 2_147_483_647

# The project pins PuLP in ``pyproject.toml``.  The CBC executable is identified by
# its version and content hash rather than by its installation path, which is
# necessarily machine-specific.  PuLP 3.2.1's published package currently
# reports ``pulp.__version__ == 3.0.2`` from its legacy constants module, so the
# two version fields are intentionally recorded separately and approved as that
# exact pair.  A different pair is rejected rather than silently normalized.
APPROVED_SOLVER_IDENTITY = {
    "pulp_distribution_version": "3.2.1",
    "pulp_module_version": "3.0.2",
    "cbc_executable_version": "2.10.3",
    "cbc_executable_sha256": (
        "fb4642eca630f6263c365975aca7e87917cbe82ed7e6ccb79804e2f1f812419c"
    ),
}
APPROVED_HIGHS_SOLVER_IDENTITY = {
    "highspy_distribution_version": "1.15.1",
    "highs_library_version": "1.15.1",
}
APPROVED_SOLVER_IDENTITIES = {
    "cbc": APPROVED_SOLVER_IDENTITY,
    "highs": APPROVED_HIGHS_SOLVER_IDENTITY,
}
_SOLVER_IDENTITY_KEYS = frozenset(APPROVED_SOLVER_IDENTITY)
def solver_identity_checksum(identity: Mapping[str, Any]) -> str:
    """Hash the complete measured solver identity canonically."""

    if not isinstance(identity, Mapping):
        raise TypeError("solver identity must be a mapping")
    try:
        payload = json.dumps(
            dict(identity), sort_keys=True, separators=(",", ":"),
            ensure_ascii=True,
        ).encode("utf-8")
    except (TypeError, ValueError) as error:
        raise TypeError("solver identity must be JSON-serializable") from error
    return hashlib.sha256(payload).hexdigest()


def _highs_native_candidates(native_root: Path) -> list[Path]:
    return sorted({
        candidate
        for pattern in ("_core*.pyd", "_core*.so")
        for candidate in native_root.glob(pattern)
    })


def highs_identity() -> dict[str, Any]:
    """Measure the installed HiGHS Python/native identity."""

    import highspy

    native_root = Path(highspy.__file__).resolve().parent
    native_candidates = _highs_native_candidates(native_root)
    if len(native_candidates) != 1:
        raise RuntimeError("could not identify exactly one HiGHS native module")
    native = native_candidates[0]
    digest = hashlib.sha256(native.read_bytes()).hexdigest()
    return {
        "highspy_distribution_version": package_metadata.version("highspy"),
        "highs_library_version": highspy.Highs().version(),
        "highspy_native_path": str(native),
        "highspy_native_sha256": digest,
    }


def approved_solver_identity(backend: str) -> Mapping[str, Any]:
    try:
        return APPROVED_SOLVER_IDENTITIES[backend]
    except KeyError as error:
        raise ValueError(f"unsupported solver backend: {backend!r}") from error


def measured_solver_identity(backend: str) -> Mapping[str, Any]:
    if backend == "cbc":
        return cbc_identity()
    if backend == "highs":
        return highs_identity()
    raise ValueError(f"unsupported solver backend: {backend!r}")


def _validate_protocol_solver_controls(protocol: Any) -> None:
    from ..protocol import RuntimeProtocol, approved_solver_profile, require_approved_runtime_protocol

    if not isinstance(protocol, RuntimeProtocol):
        raise TypeError("protocol must be a RuntimeProtocol")
    require_approved_runtime_protocol(protocol)
    controls = approved_solver_profile(protocol)
    for key, expected in controls.items():
        actual = protocol.ilp.get(
            key,
            "full_grid" if key == "cell_policy" else None,
        )
        if actual != expected:
            raise ValueError(
                f"protocol ILP control {key!r} is {actual!r}; expected {expected!r}"
            )


def validate_solver_protocol(
    protocol: Any, solver_identity: Mapping[str, Any]
) -> None:
    """Validate frozen controls and portable solver-version identity.

    Native paths and binary hashes are retained in every trace as provenance,
    but are intentionally not equality gates: official ``highspy`` wheels for
    different supported Python/platform builds contain different native bytes.
    """

    _validate_protocol_solver_controls(protocol)
    if not isinstance(solver_identity, Mapping):
        raise TypeError("solver identity must be a mapping")
    expected_identity = approved_solver_identity(str(protocol.ilp["backend"]))
    missing = sorted(set(expected_identity) - set(solver_identity))
    if missing:
        raise ValueError(f"solver identity is missing required fields: {missing}")
    for key, expected in expected_identity.items():
        actual = solver_identity.get(key)
        if actual != expected:
            raise ValueError(
                f"solver identity mismatch for {key!r}: {actual!r} != {expected!r}"
            )


def _validate_cbc_runtime_config(
    config: Mapping[str, Any], solver_identity: Mapping[str, Any] | None = None,
    *, protocol: Any | None = None, episode_id: str | None = None,
    seed_slot: int | None = None, repetition_index: int | None = None,
) -> Mapping[str, Any]:
    """Bind a CBC invocation to the checked-in protocol and approved identity."""

    from ..protocol import load_runtime_protocol

    protocol = load_runtime_protocol() if protocol is None else protocol
    identity = cbc_identity() if solver_identity is None else solver_identity
    validate_solver_protocol(protocol, identity)
    required_controls = (
        "backend", "solver_time_limit_seconds", "process_time_limit_seconds",
        "threads", "relative_gap", "logical_solver_seed", "clp_seed", "cbc_seed",
    )
    missing = [key for key in required_controls if key not in config]
    if missing:
        raise ValueError(
            "CBC RuntimeProtocol controls are incomplete: " + ", ".join(missing)
        )
    for key in required_controls[:5]:
        if config[key] != protocol.ilp[key]:
            raise ValueError(
                f"CBC config {key!r} does not match the loaded RuntimeProtocol"
            )
    for key in ("clp_seed", "cbc_seed"):
        value = config[key]
        if isinstance(value, bool) or not isinstance(value, int) or not 1 <= value <= CBC_MAX_SEED:
            raise ValueError(f"CBC {key} must be a positive 32-bit solver seed")
    context = (episode_id, seed_slot, repetition_index)
    if any(value is not None for value in context) and not all(
        value is not None for value in context
    ):
        raise ValueError(
            "CBC protocol seed validation requires episode_id, seed_slot, and "
            "repetition_index together"
        )
    if all(value is not None for value in context):
        expected_logical = protocol.seed_for(
            episode_id, seed_slot, "solver", repetition_index=repetition_index
        )
        if config["logical_solver_seed"] != expected_logical:
            raise ValueError("logical_solver_seed is not protocol-derived")
        expected_clp, expected_cbc = cbc_seed_pair(
            expected_logical, episode_id, seed_slot
        )
        if config["clp_seed"] != expected_clp or config["cbc_seed"] != expected_cbc:
            raise ValueError("CBC seed streams are not protocol-derived")
    return identity


def _solver_identity_report_fields(identity: Mapping[str, Any]) -> dict[str, Any]:
    return {
        "backend_version": str(identity.get("cbc_executable_version", "")),
        "pulp_version": str(identity.get("pulp_module_version", "")),
        "cbc_path": str(identity.get("cbc_executable_path", "")),
        "cbc_sha256": str(identity.get("cbc_executable_sha256", "")),
        "solver_identity_checksum": solver_identity_checksum(identity),
    }


def solver_config_from_protocol(
    protocol: Any, *, episode_id: str, seed_slot: int, repetition_index: int
) -> dict[str, Any]:
    """Materialize the complete CBC config for one registered protocol cell."""

    _validate_protocol_solver_controls(protocol)
    logical_seed = protocol.seed_for(
        episode_id, seed_slot, "solver", repetition_index=repetition_index
    )
    clp_seed, cbc_seed = cbc_seed_pair(logical_seed, episode_id, seed_slot)
    config = {
        key: protocol.ilp[key]
        for key in (
            "backend", "solver_time_limit_seconds", "process_time_limit_seconds",
            "threads", "relative_gap",
        )
    }
    config["logical_solver_seed"] = logical_seed
    # Validate the complete runtime controls before adding the two CBC-specific
    # derived streams.  This keeps the protocol boundary and SolverConfig's
    # numerical invariants as a single contract.
    validated = SolverConfig.from_json(config).to_json()
    validated.update({
        "logical_solver_seed": logical_seed,
    })
    if protocol.ilp["backend"] == "cbc":
        validated.update({"clp_seed": clp_seed, "cbc_seed": cbc_seed})
    return validated


@dataclass(frozen=True)
class ProcessResult:
    hard_timeout: bool
    process_gone: bool
    returncode: int | None
    elapsed_seconds: float


def supervise_process(
    start_process: Any,
    *,
    deadline_seconds: float,
    terminate_process: Any | None = None,
    identity_probe: Any | None = None,
    group_probe: Any | None = None,
) -> ProcessResult:
    """Wait for a child and terminate it when the project deadline fires."""

    started = time.perf_counter()
    process = start_process()
    process_identity = _capture_posix_process_identity(
        process, identity_probe=identity_probe
    )
    parent_reaped = False
    try:
        process.wait(timeout=deadline_seconds)
        parent_reaped = True
    except (TimeoutError, subprocess.TimeoutExpired):
        try:
            if terminate_process is not None:
                if terminate_process is _terminate_process_tree:
                    terminate_process(process, process_identity=process_identity)
                else:
                    terminate_process(process)
            elif os.name == "nt":
                process.terminate()
            else:
                _terminate_process_tree(process, process_identity=process_identity)
        except Exception:
            # A failed tree-kill must not make supervision forget to reap the
            # process.  The fallback below is intentionally best-effort and the
            # process_gone bit remains the authoritative safety signal.
            try:
                process.kill()
            except Exception:
                pass
        try:
            process.wait(timeout=0.5)
            parent_reaped = True
        except (TimeoutError, subprocess.TimeoutExpired):
            try:
                if terminate_process is not None:
                    if terminate_process is _terminate_process_tree:
                        _force_terminate_process_tree(
                            process, process_identity=process_identity
                        )
                    else:
                        _force_terminate_process_tree(
                            process, process_identity=process_identity
                        )
                elif os.name == "nt":
                    process.kill()
                else:
                    _force_terminate_process_tree(
                        process, process_identity=process_identity
                    )
            except Exception:
                pass
            try:
                process.wait(timeout=1.0)
                parent_reaped = True
            except (TimeoutError, subprocess.TimeoutExpired):
                pass
        if (
            os.name != "nt"
            and process_identity is not None
            and not _process_group_gone(process_identity, group_probe=group_probe)
        ):
            try:
                _force_terminate_process_tree(
                    process, process_identity=process_identity
                )
            except Exception:
                pass
            if not parent_reaped:
                try:
                    process.wait(timeout=1.0)
                    parent_reaped = True
                except (TimeoutError, subprocess.TimeoutExpired):
                    pass
        if os.name != "nt" and process_identity is not None:
            _wait_for_process_group_gone(
                process_identity, 1.0, group_probe=group_probe
            )
        gone = _process_tree_gone(
            process,
            process_identity=process_identity,
            parent_reaped=parent_reaped,
            group_probe=group_probe,
        )
        return ProcessResult(True, gone, process.poll(), time.perf_counter() - started)
    return ProcessResult(
        False,
        _process_tree_gone(
            process,
            process_identity=process_identity,
            parent_reaped=parent_reaped,
            group_probe=group_probe,
        ),
        process.returncode,
        time.perf_counter() - started,
    )


def _terminate_process_tree(
    process: Any,
    *,
    process_identity: tuple[int, int, int] | None = None,
) -> None:
    if os.name == "nt":
        try:
            completed = subprocess.run(
                ["taskkill", "/PID", str(process.pid), "/T", "/F"],
                stdout=subprocess.DEVNULL,
                stderr=subprocess.DEVNULL,
                check=False,
                timeout=2.0,
            )
            if completed.returncode != 0:
                process.kill()
        except (OSError, subprocess.SubprocessError):
            process.kill()
    else:
        if process_identity is None:
            raise RuntimeError("cannot terminate POSIX process tree without captured identity")
        try:
            pgid = process_identity[1]
            os.killpg(pgid, signal.SIGTERM)
        except ProcessLookupError:
            return
        except (OSError, AttributeError):
            process.terminate()


def _force_terminate_process_tree(
    process: Any,
    *,
    process_identity: tuple[int, int, int] | None = None,
) -> None:
    if os.name == "nt":
        try:
            subprocess.run(
                ["taskkill", "/PID", str(process.pid), "/T", "/F"],
                stdout=subprocess.DEVNULL,
                stderr=subprocess.DEVNULL,
                check=False,
                timeout=2.0,
            )
        except (OSError, subprocess.SubprocessError):
            process.kill()
        return
    try:
        if process_identity is None:
            raise RuntimeError("cannot force-terminate POSIX process tree without captured identity")
        pgid = process_identity[1]
        os.killpg(pgid, signal.SIGKILL)
    except ProcessLookupError:
        return
    except (OSError, AttributeError):
        process.kill()


def _capture_posix_process_identity(
    process: Any,
    *,
    identity_probe: Any | None = None,
) -> tuple[int, int, int] | None:
    """Capture PID, process group and session before the parent can exit."""

    if os.name == "nt":
        return None
    pid = int(process.pid)
    try:
        if identity_probe is not None:
            probed = identity_probe(pid)
            if len(probed) == 2:
                process_group_id, session_id = probed
            elif len(probed) == 3:
                probed_pid, process_group_id, session_id = probed
                if int(probed_pid) != pid:
                    return None
            else:
                return None
        else:
            process_group_id = os.getpgid(pid)
            get_session_id = getattr(os, "getsid", None)
            if get_session_id is None:
                return None
            session_id = get_session_id(pid)
    except (ProcessLookupError, OSError, AttributeError, TypeError, ValueError):
        return None
    if int(process_group_id) <= 0 or int(session_id) <= 0:
        return None
    return pid, int(process_group_id), int(session_id)


def _process_group_gone(
    process_identity: tuple[int, int, int] | None,
    *,
    group_probe: Any | None = None,
) -> bool:
    """Return true only when a captured POSIX process group is absent."""

    if process_identity is None:
        return False
    _pid, pgid, _session_id = process_identity
    probe = group_probe or (lambda group_id: os.killpg(group_id, 0))
    try:
        probe(pgid)
    except ProcessLookupError:
        return True
    except (PermissionError, OSError):
        return False
    return False


def _wait_for_process_group_gone(
    process_identity: tuple[int, int, int] | None,
    timeout_seconds: float,
    *,
    group_probe: Any | None = None,
) -> bool:
    """Poll a captured group until ESRCH or a bounded fail-closed deadline."""

    if process_identity is None:
        return False
    deadline = time.monotonic() + max(0.0, float(timeout_seconds))
    while True:
        if _process_group_gone(process_identity, group_probe=group_probe):
            return True
        remaining = deadline - time.monotonic()
        if remaining <= 0:
            return False
        time.sleep(min(0.01, remaining))


def _process_tree_gone(
    process: Any,
    *,
    process_identity: tuple[int, int, int] | None = None,
    parent_reaped: bool | None = None,
    group_probe: Any | None = None,
) -> bool:
    if parent_reaped is None:
        parent_reaped = process.poll() is not None
    if not parent_reaped or process.poll() is None:
        return False
    if os.name == "nt":
        return _windows_process_tree_gone(process)
    if process_identity is None:
        # A post-wait getpgid(ProcessLookupError) is not evidence that the full
        # process group disappeared.  Without a pre-wait identity, fail closed.
        return False
    probe = group_probe or (lambda group_id: os.killpg(group_id, 0))
    _pid, pgid, _session_id = process_identity
    try:
        probe(pgid)
    except ProcessLookupError:
        return True
    except PermissionError:
        return False
    except OSError:
        return False
    return False


def _windows_process_tree_gone(process: Any) -> bool:
    """Check the parent and descendants using a read-only process snapshot.

    ``taskkill /T`` is best effort; a successful parent exit is not proof that a
    child CBC process also exited.  If the platform query cannot be completed we
    fail closed and report a supervisor error.
    """

    command = (
        "$root = [int]'{pid}'; "
        "$rows = Get-CimInstance Win32_Process | "
        "Select-Object ProcessId,ParentProcessId; "
        "$rows | ConvertTo-Json -Compress"
    ).format(pid=process.pid)
    try:
        completed = subprocess.run(
            ["powershell.exe", "-NoProfile", "-NonInteractive", "-Command", command],
            capture_output=True, text=True, timeout=2.0, check=False,
        )
    except (OSError, subprocess.SubprocessError):
        return False
    if completed.returncode != 0:
        return False
    output = completed.stdout.strip()
    if not output:
        return True
    try:
        rows = json.loads(output)
    except (TypeError, ValueError):
        return False
    if isinstance(rows, Mapping):
        rows = [rows]
    if not isinstance(rows, list):
        return False
    live = {
        int(row["ProcessId"]): int(row["ParentProcessId"])
        for row in rows
        if isinstance(row, Mapping)
        and row.get("ProcessId") is not None
        and row.get("ParentProcessId") is not None
    }
    root = int(process.pid)
    descendants = {root}
    changed = True
    while changed:
        changed = False
        for pid, parent in live.items():
            if parent in descendants and pid not in descendants:
                descendants.add(pid)
                changed = True
    return not (descendants & set(live))


def cbc_seed_pair(logical_seed: int, episode_id: str, seed_slot: int) -> tuple[int, int]:
    """Derive independent positive CBC-compatible CLP and CBC seeds."""

    def derive(purpose: str) -> int:
        material = json.dumps(
            {"logical_seed": logical_seed, "episode_id": episode_id,
             "seed_slot": seed_slot, "purpose": purpose},
            sort_keys=True, separators=(",", ":"), ensure_ascii=True,
        ).encode("utf-8")
        raw = int.from_bytes(hashlib.sha256(b"pact-cbc-seed/v1\0" + material).digest()[:8], "big")
        return (raw % CBC_MAX_SEED) + 1

    return derive("solver/clp"), derive("solver/cbc")


def cbc_identity() -> dict[str, str]:
    """Return independently measured Python-package and CBC identities."""

    import pulp

    distribution_version = package_metadata.version("PuLP")
    path = Path(pulp.PULP_CBC_CMD(msg=False).path).resolve()
    digest = hashlib.sha256(path.read_bytes()).hexdigest()
    try:
        completed = subprocess.run(
            [str(path), "-?"], capture_output=True, text=True,
            timeout=5.0, check=False,
        )
        output = completed.stdout + completed.stderr
    except (OSError, subprocess.SubprocessError) as error:
        raise RuntimeError("CBC executable identity probe failed") from error
    match = re.search(r"Version:\s*([^\s]+)", output)
    if match is None:
        raise RuntimeError("CBC executable identity probe did not report a version")
    return {
        "pulp_distribution_version": distribution_version,
        "pulp_module_version": str(getattr(pulp, "__version__", "unknown")),
        "cbc_executable_version": match.group(1) if match else "unknown",
        "cbc_executable_path": str(path),
        "cbc_executable_sha256": digest,
    }


def map_canonical_solver_status(
    raw_status: str,
    *,
    has_incumbent: bool,
    solution_verified: bool | None = None,
    optimality_proven: bool = False,
    timed_out: bool = False,
    interrupted: bool = False,
    process_gone: bool | None = None,
    require_process_gone: bool = False,
) -> str:
    """Map termination evidence without inventing an optimality claim.

    A raw ``Optimal`` token is insufficient when another evidence channel says
    that the run timed out, was interrupted, lacks a verified incumbent or proof,
    or left a backend process alive.

    The added keyword arguments have defaults for source compatibility. Missing
    evidence deliberately fails closed: it can never establish ``OPTIMAL``.
    """

    normalized = raw_status.strip().split(maxsplit=1)[0].lower() if raw_status.strip() else ""
    verified_incumbent = has_incumbent and solution_verified is True
    timeout_tokens = {
        "stopped", "timed_out", "processhardtimeout", "timelimit",
        "iterationlimit", "objectivetarget", "objectivebound",
    }
    interruption_tokens = {
        "interrupt", "interrupted", "userinterrupt", "processinterrupted",
        "cancelled", "canceled",
    }
    timed_out = timed_out or normalized in timeout_tokens
    interrupted = interrupted or normalized in interruption_tokens

    if process_gone is False:
        return "ERROR"
    if timed_out or interrupted:
        return (
            "FEASIBLE_TIMEOUT" if verified_incumbent else "TIMEOUT_NO_SOLUTION"
        )
    if normalized == "optimal":
        process_terminated = not require_process_gone or process_gone is True
        if verified_incumbent and optimality_proven is True and process_terminated:
            return "OPTIMAL"
        return "ERROR"
    if normalized == "infeasible":
        return "INFEASIBLE"
    if normalized == "unbounded":
        return "UNBOUNDED"
    if normalized in {"unavailable", "not"}:
        return "UNAVAILABLE"
    return "ERROR"


@dataclass(frozen=True)
class SolverResult:
    """Conservative, raw-CBC-derived result independent of PuLP's reinterpretation."""

    status: str
    objective: float | None
    best_bound: float | None
    solution_verified: bool
    optimality_proven: bool = False
    solution_status: int | str | None = None


def _solution_status_code(solution_status: int | str | None) -> int | None:
    if solution_status is None:
        return None
    if isinstance(solution_status, bool):
        return None
    if isinstance(solution_status, int):
        return solution_status
    normalized = str(solution_status).strip().lower()
    return {
        "optimal": 1,
        "integer feasible": 2,
        "feasible": 2,
        "infeasible": -1,
        "unbounded": -2,
        "no solution found": 0,
    }.get(normalized)


def map_cbc_result(
    *, raw_status: str, timed_out: bool, incumbent_objective: float | None,
    bound: float | None, solution_verified: bool, optimality_proven: bool = False,
    solution_status: int | str | None = None,
) -> SolverResult:
    """Map CBC termination and solution evidence without inventing optimality.

    In particular, PuLP 3.0.x maps ``Stopped ... objective`` to ``LpStatusOptimal``.
    The raw first line and the independently verified incumbent are authoritative here;
    a timeout can carry an objective but can never carry an optimality bound.
    """

    token = raw_status.strip().split(maxsplit=1)[0].lower() if raw_status.strip() else ""
    solution_code = _solution_status_code(solution_status)
    solution_has_incumbent = solution_status is None or solution_code in {1, 2}
    solution_proves_optimality = solution_status is None or solution_code == 1
    incumbent = (
        incumbent_objective
        if solution_verified and solution_has_incumbent and incumbent_objective is not None
        else None
    )
    if timed_out or token in {"stopped", "timed_out", "processhardtimeout"}:
        return SolverResult(
            "FEASIBLE_TIMEOUT" if incumbent is not None else "TIMEOUT_NO_SOLUTION",
            incumbent, None, incumbent is not None, False, solution_status,
        )
    if token == "optimal" and optimality_proven and solution_proves_optimality and incumbent is not None:
        return SolverResult(
            "OPTIMAL", incumbent, bound if bound is not None else incumbent,
            True, True, solution_status,
        )
    if token == "optimal":
        return SolverResult("ERROR", None, None, False, False, solution_status)
    if token == "infeasible":
        return SolverResult("INFEASIBLE", None, None, False, False, solution_status)
    if token == "unbounded":
        return SolverResult("UNBOUNDED", None, None, False, False, solution_status)
    if token in {"unavailable", "not"}:
        return SolverResult("UNAVAILABLE", None, None, False, False, solution_status)
    return SolverResult("ERROR", None, None, False, False, solution_status)


def map_cbc_execution(
    execution: CbcExecution, *, incumbent_objective: float | None = None,
    bound: float | None = None,
) -> SolverResult:
    """Map one supervised CBC execution, retaining both status channels."""

    classification, _ = classify_cbc_execution(execution)
    if classification == "error":
        return SolverResult(
            "ERROR", None, None, False, False, execution.solution_status
        )
    raw_token = execution.raw_status.strip().split(maxsplit=1)[0].lower()
    return map_cbc_result(
        raw_status=execution.raw_status,
        timed_out=execution.hard_timeout or raw_token in {"stopped", "timed_out"},
        incumbent_objective=incumbent_objective,
        bound=bound,
        solution_verified=execution.solution_verified,
        optimality_proven=execution.optimality_proven,
        solution_status=execution.solution_status,
    )


def map_highs_execution(
    execution: CbcExecution, *, incumbent_objective: float | None = None
) -> SolverResult:
    """Map HiGHS model status without inheriting PuLP's timeout-as-optimal mapping."""

    token = execution.raw_status.strip().split(maxsplit=1)[0].lower()
    incumbent = (
        incumbent_objective
        if execution.solution_verified and incumbent_objective is not None
        else None
    )
    best_bound = _valid_minimization_bound(execution.best_bound, incumbent)
    if token in {"timelimit", "iterationlimit", "interrupt", "objectivetarget", "objectivebound"}:
        return SolverResult(
            "FEASIBLE_TIMEOUT" if incumbent is not None else "TIMEOUT_NO_SOLUTION",
            incumbent,
            best_bound,
            incumbent is not None,
            False,
            execution.solution_status,
        )
    if token == "optimal" and execution.optimality_proven and incumbent is not None:
        return SolverResult(
            "OPTIMAL",
            incumbent,
            best_bound if best_bound is not None else incumbent,
            True,
            True,
            execution.solution_status,
        )
    if token == "infeasible":
        return SolverResult("INFEASIBLE", None, None, False, False, execution.solution_status)
    if token == "unbounded":
        return SolverResult("UNBOUNDED", None, None, False, False, execution.solution_status)
    if token == "unavailable":
        return SolverResult("UNAVAILABLE", None, None, False, False, execution.solution_status)
    return SolverResult("ERROR", None, None, False, False, execution.solution_status)


def _valid_minimization_bound(
    bound: float | None, incumbent: float | None
) -> float | None:
    """Return a finite dual bound that is consistent with a minimization incumbent."""

    if bound is None:
        return None
    try:
        value = float(bound)
    except (TypeError, ValueError):
        return None
    if not math.isfinite(value):
        return None
    if incumbent is not None:
        tolerance = 1e-9 * max(1.0, abs(float(incumbent)))
        if value > float(incumbent) + tolerance:
            return None
    return value


def pulp_solver_options(config: dict[str, Any]) -> dict[str, Any]:
    """Translate explicit runtime controls to PuLP/CBC constructor options."""

    return {
        "timeLimit": float(config["solver_time_limit_seconds"]),
        "threads": int(config["threads"]),
        "gapRel": float(config["relative_gap"]),
        "timeMode": "elapsed",
        "options": [
            "randomSeed", str(int(config["clp_seed"])),
            "randomCbcSeed", str(int(config["cbc_seed"])),
        ],
    }


def build_cbc_argv(
    solver_path: str,
    mps_path: str,
    solution_path: str,
    *,
    time_limit: float | None,
    options: list[str] | tuple[str, ...],
    generated_options: list[str] | tuple[str, ...],
    maximize: bool = False,
) -> list[str]:
    """Build CBC argv while keeping option values separate from option names."""

    args = [solver_path, mps_path]
    if maximize:
        args.append("-max")
    if time_limit is not None:
        args.extend(["-sec", str(time_limit)])
    if len(options) % 2:
        raise ValueError("CBC options must contain name/value pairs")
    for index in range(0, len(options), 2):
        args.extend([f"-{options[index]}", options[index + 1]])
    for option in generated_options:
        parts = option.split()
        if not parts:
            continue
        name = parts[0] if parts[0].startswith("-") else f"-{parts[0]}"
        args.extend([name, *parts[1:]])
    args.extend(["-branch", "-printingOptions", "all", "-solution", solution_path])
    return args


@dataclass(frozen=True)
class CbcExecution:
    lp_status: str
    raw_status: str
    hard_timeout: bool
    process_wall_clock_seconds: float
    process_gone: bool | None
    solution_verified: bool = False
    optimality_proven: bool = False
    solution_status: int | str | None = None
    best_bound: float | None = None
    backend: str = "cbc"


def classify_cbc_execution(execution: CbcExecution) -> tuple[str, str]:
    """Classify process outcomes, failing closed when the process tree remains."""

    if execution.hard_timeout:
        if not execution.process_gone:
            return "error", "process_supervisor"
        return "timed_out", "process_hard"
    if execution.process_gone is False:
        return "error", "process_supervisor"
    return "", ""


def solve_cbc_supervised(problem: Any, config: dict[str, Any]) -> CbcExecution:
    """Run PuLP's MPS/solution protocol with a project-owned process deadline."""

    import pulp

    clp_seed = int(config["clp_seed"])
    cbc_seed = int(config["cbc_seed"])
    options = pulp_solver_options(config)
    solver = pulp.PULP_CBC_CMD(msg=False, **options)
    tmp_mps = tmp_lp = tmp_sol = tmp_mst = None
    try:
        tmp_mps, tmp_lp, tmp_sol, tmp_mst = solver.create_tmp_files(
            problem.name, "mps", "lp", "sol", "mst"
        )
        variables, variable_names, constraint_names, _ = problem.writeMPS(
            tmp_mps, rename=1
        )
        args = build_cbc_argv(
            solver.path,
            tmp_mps,
            tmp_sol,
            time_limit=solver.timeLimit,
            options=solver.options,
            generated_options=solver.getOptions(),
            maximize=problem.sense == pulp.LpMaximize,
        )

        creationflags = getattr(subprocess, "CREATE_NEW_PROCESS_GROUP", 0)
        process_result = supervise_process(
            lambda: subprocess.Popen(
                args,
                stdout=subprocess.DEVNULL,
                stderr=subprocess.DEVNULL,
                stdin=subprocess.DEVNULL,
                creationflags=creationflags,
                start_new_session=(os.name != "nt"),
            ),
            deadline_seconds=float(config["process_time_limit_seconds"]),
            terminate_process=_terminate_process_tree,
        )
        if process_result.hard_timeout:
            return CbcExecution(
                lp_status="Not Solved",
                raw_status=("ProcessHardTimeout" if process_result.process_gone
                            else "ProcessSupervisorError"),
                hard_timeout=True,
                process_wall_clock_seconds=process_result.elapsed_seconds,
                process_gone=process_result.process_gone,
            )
        if process_result.returncode not in (0, None):
            return CbcExecution(
                lp_status="Undefined", raw_status="ProcessError",
                hard_timeout=False,
                process_wall_clock_seconds=process_result.elapsed_seconds,
                process_gone=process_result.process_gone,
            )
        if not os.path.exists(tmp_sol):
            return CbcExecution(
                lp_status="Undefined", raw_status="MissingSolution",
                hard_timeout=False,
                process_wall_clock_seconds=process_result.elapsed_seconds,
                process_gone=process_result.process_gone,
            )
        with open(tmp_sol, encoding="utf-8") as solution_file:
            raw_status = solution_file.readline().strip()
        status, values, reduced, shadows, slacks, solution_status = solver.readsol_MPS(
            tmp_sol, problem, variables, variable_names, constraint_names
        )
        problem.assignVarsVals(values)
        problem.assignVarsDj(reduced)
        problem.assignConsPi(shadows)
        problem.assignConsSlack(slacks, activity=True)
        problem.assignStatus(status, solution_status)
        return CbcExecution(
            lp_status=pulp.LpStatus.get(status, "Undefined"),
            raw_status=raw_status,
            hard_timeout=False,
            process_wall_clock_seconds=process_result.elapsed_seconds,
            process_gone=process_result.process_gone,
            solution_status=solution_status,
            solution_verified=(solution_status in {1, 2}),
            optimality_proven=(
                raw_status.split(maxsplit=1)[0].lower() == "optimal"
                and _solution_status_code(solution_status) == 1
                if raw_status else False
            ),
        )
    finally:
        for path in (tmp_mps, tmp_lp, tmp_sol, tmp_mst):
            if path:
                solver.silent_remove(path)


def _solve_highs_in_worker(problem: Any, config: dict[str, Any]) -> dict[str, Any]:
    """Run the native binding in a child and return only pickle-safe data."""

    import highspy  # noqa: F401 - fail explicitly when the pinned binding is absent
    import pulp

    logical_seed = int(config.get("logical_solver_seed", 0))
    highs_seed = logical_seed % 2_147_483_647 or 1
    solver = pulp.HiGHS(
        msg=False,
        mip=True,
        gapRel=float(config["relative_gap"]),
        threads=int(config["threads"]),
        timeLimit=float(config["solver_time_limit_seconds"]),
        random_seed=highs_seed,
    )
    problem.solve(solver)
    model_status = problem.solverModel.getModelStatus()
    status_name = getattr(model_status, "name", str(model_status)).removeprefix("k")
    try:
        objective_value = float(problem.solverModel.getObjectiveValue())
    except (AttributeError, TypeError, ValueError):
        objective_value = float("nan")
    has_incumbent = math.isfinite(objective_value)
    optimal = status_name == "Optimal"
    timeout = status_name in {
        "TimeLimit", "IterationLimit", "Interrupt", "ObjectiveBound", "ObjectiveTarget"
    }
    raw_status = {
        "Optimal": "Optimal",
        "Infeasible": "Infeasible",
        "Unbounded": "Unbounded",
        "UnboundedOrInfeasible": "Infeasible",
    }.get(status_name, "TimeLimit" if timeout else status_name)
    try:
        dual_bound = float(problem.solverModel.getInfo().mip_dual_bound)
        bound = dual_bound if math.isfinite(dual_bound) else None
    except (AttributeError, TypeError, ValueError):
        bound = None
    values = {
        variable.name: None if variable.value() is None else float(variable.value())
        for variable in problem.variables()
    }
    return {
        "lp_status": (
            "Optimal" if optimal else
            "Infeasible" if raw_status == "Infeasible" else
            "Unbounded" if raw_status == "Unbounded" else
            "Not Solved"
        ),
        "raw_status": raw_status,
        "solution_verified": has_incumbent,
        "optimality_proven": optimal,
        "solution_status": 1 if optimal else 2 if has_incumbent else 0,
        "best_bound": bound,
        "values": values,
    }


def _highs_process_worker(problem: Any, config: dict[str, Any], connection: Any) -> None:
    if os.name != "nt":
        try:
            os.setsid()
        except OSError:
            connection.send({"ok": False, "error": "ProcessSessionSetupError"})
            connection.close()
            return
    try:
        connection.send({"ready": True})
        connection.send({"ok": True, "result": _solve_highs_in_worker(problem, config)})
    except Exception as error:
        try:
            connection.send({"ok": False, "error": type(error).__name__})
        except (BrokenPipeError, EOFError, OSError):
            pass
    finally:
        connection.close()


def solve_highs_supervised(problem: Any, config: dict[str, Any]) -> CbcExecution:
    """Solve through the pinned HiGHS Python API with conservative status mapping."""

    started = time.perf_counter()
    return _solve_highs_supervised_in_child(problem, config, started)


def _highs_process_start_method() -> str:
    """Avoid serializing multi-gigabyte PuLP models in Linux containers."""

    return (
        "fork"
        if "fork" in multiprocessing.get_all_start_methods()
        else "spawn"
    )


def _solve_highs_supervised_in_child(
    problem: Any, config: dict[str, Any], started: float
) -> CbcExecution:
    context = multiprocessing.get_context(_highs_process_start_method())
    parent_connection, child_connection = context.Pipe(duplex=False)
    process = context.Process(
        target=_highs_process_worker,
        args=(problem, dict(config), child_connection),
        name="pact-highs-worker",
    )
    process_identity = None
    pending_payload = None
    try:
        process.start()
        child_connection.close()
        ready_wait = 0.5
        if os.name != "nt" and parent_connection.poll(ready_wait):
            pending_payload = parent_connection.recv()
            if pending_payload.get("ready"):
                process_identity = _capture_posix_process_identity(process)
        elif os.name == "nt":
            process_identity = _capture_posix_process_identity(process)
        if os.name != "nt" and process_identity is not None:
            try:
                if process_identity[2] == os.getsid(os.getpid()):
                    process_identity = None
            except OSError:
                process_identity = None
        process.join(timeout=float(config["process_time_limit_seconds"]))
        if process.is_alive():
            try:
                if os.name != "nt" and process_identity is not None:
                    _terminate_process_tree(process, process_identity=process_identity)
                else:
                    process.terminate()
            except (OSError, AttributeError):
                pass
            process.join(timeout=0.5)
            group_remaining = (
                os.name != "nt"
                and process_identity is not None
                and not _process_group_gone(process_identity)
            )
            if process.is_alive() or group_remaining:
                try:
                    if os.name != "nt" and process_identity is not None:
                        _force_terminate_process_tree(process, process_identity=process_identity)
                    else:
                        process.kill()
                except (OSError, AttributeError):
                    pass
                process.join(timeout=1.0)
            group_gone = (
                os.name == "nt"
                or _wait_for_process_group_gone(process_identity, 1.0)
            )
            process_gone = not process.is_alive() and group_gone
            return CbcExecution(
                lp_status="Not Solved",
                raw_status=("ProcessHardTimeout" if process_gone else "ProcessSupervisorError"),
                hard_timeout=True,
                process_wall_clock_seconds=time.perf_counter() - started,
                process_gone=process_gone,
                backend="highs",
            )
        process_gone = (
            not process.is_alive()
            and (os.name == "nt" or _process_group_gone(process_identity))
        )
        if pending_payload is None and not parent_connection.poll(0.5):
            return CbcExecution(
                lp_status="Undefined",
                raw_status="ProcessSupervisorError" if not process_gone else "MissingResult",
                hard_timeout=False,
                process_wall_clock_seconds=time.perf_counter() - started,
                process_gone=process_gone,
                backend="highs",
            )
        payload = pending_payload if pending_payload is not None else parent_connection.recv()
        if payload.get("ready"):
            if not parent_connection.poll(0.5):
                return CbcExecution(
                    lp_status="Undefined",
                    raw_status="MissingResult",
                    hard_timeout=False,
                    process_wall_clock_seconds=time.perf_counter() - started,
                    process_gone=process_gone,
                    backend="highs",
                )
            payload = parent_connection.recv()
        if not payload.get("ok"):
            return CbcExecution(
                lp_status="Undefined",
                raw_status="ExecutionError",
                hard_timeout=False,
                process_wall_clock_seconds=time.perf_counter() - started,
                process_gone=process_gone,
                backend="highs",
            )
        result = payload["result"]
        for variable in problem.variables():
            variable.varValue = result["values"].get(variable.name)
        return CbcExecution(
            lp_status=result["lp_status"],
            raw_status=result["raw_status"],
            hard_timeout=False,
            process_wall_clock_seconds=time.perf_counter() - started,
            process_gone=process_gone,
            solution_verified=result["solution_verified"],
            optimality_proven=result["optimality_proven"],
            solution_status=result["solution_status"],
            best_bound=result["best_bound"],
            backend="highs",
        )
    except Exception:
        return CbcExecution(
            lp_status="Undefined",
            raw_status="ExecutionError",
            hard_timeout=False,
            process_wall_clock_seconds=time.perf_counter() - started,
            process_gone=(
                not process.is_alive()
                and (os.name == "nt" or _process_group_gone(process_identity))
            ),
            backend="highs",
        )
    finally:
        try:
            parent_connection.close()
        except OSError:
            pass

class SolverUnavailable(RuntimeError):
    """Raised when no MILP backend is installed and no fallback is permitted."""


@dataclass(frozen=True)
class SolverReport:
    """What a solver run is allowed to claim."""

    status: str
    objective: float | None
    best_bound: float | None
    runtime_seconds: float
    backend: str
    backend_version: str = ""
    pulp_version: str = ""
    cbc_path: str = ""
    cbc_sha256: str = ""
    solver_identity_checksum: str = ""
    solver_time_limit_seconds: float | None = None
    process_time_limit_seconds: float | None = None
    termination_source: str = ""
    logical_solver_seed: int | None = None
    clp_seed: int | None = None
    cbc_seed: int | None = None
    threads: int | None = None
    relative_gap: float | None = None
    raw_status: str = ""
    process_wall_clock_seconds: float | None = None
    solution_verified: bool = False
    optimality_proven: bool = False
    process_gone: bool | None = None
    solution_status: int | str | None = None
    model_build_seconds: float | None = None
    solver_seconds: float | None = None
    total_wall_seconds: float | None = None
    variable_count: int | None = None
    constraint_count: int | None = None
    formulation: str = ""

    def __post_init__(self) -> None:
        if self.status not in SOLVER_STATUSES:
            raise ValueError(
                f"{self.status!r} is not a recognized solver status {SOLVER_STATUSES}"
            )
        if self.status == "optimal" and self.objective is None:
            raise ValueError("an optimal status must carry its objective value")
        if self.status == "optimal" and not self.solution_verified:
            raise ValueError("an optimal status requires a verified solution")
        if self.status == "optimal" and not self.optimality_proven:
            raise ValueError("an optimal status requires an optimality proof")
        if self.optimality_proven and self.status != "optimal":
            raise ValueError("optimality proof is only valid for an optimal status")
        if self.optimality_proven and not self.solution_verified:
            raise ValueError("an optimality proof requires a verified solution")
        if self.solution_verified and self.objective is None:
            raise ValueError("a verified solution must carry its objective value")

    @property
    def gap(self) -> float | None:
        """Relative gap, or ``None`` when one of the two sides does not exist."""

        if (
            not self.solution_verified
            or self.objective is None
            or self.best_bound is None
        ):
            return None
        if self.objective == 0:
            return 0.0 if self.best_bound == 0 else None
        return abs(self.objective - self.best_bound) / abs(self.objective)

    def diagnostics(self) -> dict[str, Any]:
        if self.backend == "cbc":
            reconciled = _reconcile_cbc_report(self)
            canonical_status = reconciled.status
            effective_objective = reconciled.objective
            effective_best_bound = reconciled.best_bound
            effective_solution_verified = reconciled.solution_verified
            effective_optimality_proven = reconciled.optimality_proven
            effective_reportable = _solver_result_is_reportable(
                self, reconciled
            )
        else:
            canonical_status = map_canonical_solver_status(
                self.raw_status or self.status,
                has_incumbent=self.objective is not None,
                solution_verified=self.solution_verified,
                optimality_proven=self.optimality_proven,
                timed_out=self.status == "timed_out",
                interrupted=(
                    "interrupt" in (self.raw_status or self.termination_source).lower()
                ),
                process_gone=self.process_gone,
                require_process_gone=self.backend == "highs",
            )
            effective_objective = self.objective if self.solution_verified else None
            effective_best_bound = _valid_minimization_bound(
                self.best_bound, effective_objective
            )
            effective_solution_verified = self.solution_verified
            effective_optimality_proven = self.optimality_proven
            effective_reportable = solver_allocation_is_reportable(self)
        payload: dict[str, Any] = {
            "solver_status": self.status,
            "solver_status_canonical": canonical_status,
            "solver_backend": self.backend,
            "solver_backend_version": self.backend_version,
            "solver_pulp_version": self.pulp_version,
            "solver_cbc_path": self.cbc_path,
            "solver_cbc_sha256": self.cbc_sha256,
            "solver_identity_checksum": self.solver_identity_checksum,
            "solver_runtime_seconds": self.runtime_seconds,
            "model_build_seconds": (
                self.model_build_seconds if self.model_build_seconds is not None else ""
            ),
            "solver_seconds": (
                self.solver_seconds if self.solver_seconds is not None else ""
            ),
            "total_wall_seconds": (
                self.total_wall_seconds
                if self.total_wall_seconds is not None else self.runtime_seconds
            ),
            "variable_count": self.variable_count if self.variable_count is not None else "",
            "constraint_count": self.constraint_count if self.constraint_count is not None else "",
            "ilp_formulation": self.formulation,
            "solver_process_wall_clock_seconds": (
                self.process_wall_clock_seconds
                if self.process_wall_clock_seconds is not None else ""
            ),
            "solver_process_gone": (
                self.process_gone if self.process_gone is not None else ""
            ),
            "solver_termination_source": self.termination_source,
            "solver_raw_status": self.raw_status,
            "solver_solution_status": (
                self.solution_status if self.solution_status is not None else ""
            ),
            # Present only when meaningful: a missing key is an honest absence, an
            # imputed zero is a false claim.
            "solver_is_exact": (
                canonical_status == "OPTIMAL"
                and effective_solution_verified
                and effective_optimality_proven
            ),
            # When the status is not `optimal`, the allocation carried alongside it is
            # NOT an optimum, and this flag is what stops a downstream table saying it
            # is.  The episode row copies it verbatim.
            "solver_allocation_is_reportable": effective_reportable,
            "solver_solution_verified": effective_solution_verified,
            "solver_optimality_proven": effective_optimality_proven,
            "solver_logical_seed": self.logical_solver_seed if self.logical_solver_seed is not None else "",
            "solver_clp_seed": self.clp_seed if self.clp_seed is not None else "",
            "solver_cbc_seed": self.cbc_seed if self.cbc_seed is not None else "",
            "solver_threads": self.threads if self.threads is not None else "",
            "solver_time_limit_seconds": self.solver_time_limit_seconds if self.solver_time_limit_seconds is not None else "",
            "solver_process_time_limit_seconds": self.process_time_limit_seconds if self.process_time_limit_seconds is not None else "",
            "solver_relative_gap": self.relative_gap if self.relative_gap is not None else "",
        }
        if self.backend == "cbc":
            try:
                identity = cbc_identity()
                payload.update({f"solver_{key}": value for key, value in identity.items()})
                payload["solver_identity_checksum"] = (
                    self.solver_identity_checksum or solver_identity_checksum(identity)
                )
                payload["solver_identity_status"] = "measured"
            except Exception as error:
                payload.update({
                    "solver_pulp_distribution_version": "unknown",
                    "solver_pulp_module_version": "unknown",
                    "solver_cbc_executable_version": "unknown",
                    "solver_cbc_executable_path": "unknown",
                    "solver_cbc_executable_sha256": "unknown",
                    "solver_identity_status": "error",
                    "solver_identity_error": f"{type(error).__name__}: {error}",
                    "solver_identity_checksum": self.solver_identity_checksum or "ERROR",
                })
            payload["solver_backend_version"] = payload["solver_cbc_executable_version"]
        elif self.backend == "highs":
            try:
                identity = highs_identity()
                payload.update({f"solver_{key}": value for key, value in identity.items()})
                payload["solver_identity_checksum"] = (
                    self.solver_identity_checksum or solver_identity_checksum(identity)
                )
                payload["solver_identity_status"] = "measured"
                payload["solver_backend_version"] = identity["highs_library_version"]
            except Exception as error:
                payload.update({
                    "solver_highspy_distribution_version": "unknown",
                    "solver_highs_library_version": "unknown",
                    "solver_highspy_native_path": "unknown",
                    "solver_highspy_native_sha256": "unknown",
                    "solver_identity_status": "error",
                    "solver_identity_error": f"{type(error).__name__}: {error}",
                    "solver_identity_checksum": "ERROR",
                })
        if effective_solution_verified and effective_objective is not None:
            payload["solver_objective"] = effective_objective
        if effective_best_bound is not None:
            payload["solver_best_bound"] = effective_best_bound
        gap = None
        if (
            effective_solution_verified
            and effective_objective is not None
            and effective_best_bound is not None
        ):
            if effective_objective == 0:
                gap = 0.0 if effective_best_bound == 0 else None
            else:
                gap = abs(effective_objective - effective_best_bound) / abs(
                    effective_objective
                )
        if gap is not None:
            payload["solver_gap"] = gap
        return payload


def _reconcile_cbc_report(report: SolverReport) -> SolverResult:
    """Recompute the public CBC claim from both status channels and evidence."""

    raw_status = report.raw_status or report.status
    raw_token = raw_status.strip().split(maxsplit=1)[0].lower() if raw_status.strip() else ""
    result = map_cbc_result(
        raw_status=raw_status,
        timed_out=report.status == "timed_out"
        or raw_token in {"stopped", "timed_out", "processhardtimeout"},
        incumbent_objective=report.objective,
        bound=report.best_bound,
        solution_verified=report.solution_verified,
        optimality_proven=report.optimality_proven,
        solution_status=report.solution_status,
    )
    if report.process_gone is False:
        return SolverResult(
            "ERROR", None, None, False, False, report.solution_status
        )
    return result


def _solver_result_is_reportable(
    report: SolverReport, result: SolverResult
) -> bool:
    if report.backend in {"cbc", "highs"} and report.process_gone is not True:
        return False
    if result.status == "OPTIMAL":
        return result.solution_verified and result.optimality_proven
    return (
        result.status == "FEASIBLE_TIMEOUT"
        and result.objective is not None
        and result.solution_verified
    )


def solver_allocation_is_reportable(report: SolverReport) -> bool:
    """Return whether an allocation has a verified objective worth reporting."""

    if report.backend in {"cbc", "highs"} and report.process_gone is not True:
        return False
    if report.backend == "cbc":
        return _solver_result_is_reportable(report, _reconcile_cbc_report(report))
    if report.status == "optimal":
        return report.solution_verified and report.optimality_proven
    return report.status == "timed_out" and report.objective is not None and report.solution_verified


def enumerate_optimum(
    instance: CoordinationInstance, limit: int = 20_000
) -> tuple[Allocation, float] | None:
    """Exhaustive optimum over the joint action space, or ``None`` when too large.

    This is the reference the MILP is tested against, and the fallback backend for tiny
    instances when no solver is installed.  It evaluates ``system_cost`` directly, so it
    cannot disagree with the evaluator about the cost model.
    """

    agents = instance.initial_allocation.agents
    sizes = [len(instance.candidates[agent]) for agent in agents]
    total = math.prod(sizes) if sizes else 0
    if total == 0 or total > limit:
        return None

    best: tuple[Allocation, float] | None = None
    choice = [0] * len(agents)
    while True:
        bundles = {
            agent: instance.candidates[agent].bundles[choice[position]]
            for position, agent in enumerate(agents)
        }
        allocation = Allocation(bundles)
        cost = system_cost(
            allocation,
            instance.graph,
            instance.delays,
            instance.game_config.gamma,
        )
        if best is None or cost < best[1] - 1e-12:
            best = (allocation, cost)

        position = len(agents) - 1
        while position >= 0:
            choice[position] += 1
            if choice[position] < sizes[position]:
                break
            choice[position] = 0
            position -= 1
        if position < 0:
            break
    return best


class IlpMethod:
    """Exact reference allocator.  Not a competing scheduler: the PoA denominator."""

    def __init__(
        self,
        *,
        backend: str = "enumeration",
        solver_time_limit_seconds: float = 300.0,
        process_time_limit_seconds: float = 600.0,
        threads: int = 1,
        logical_solver_seed: int = 0,
        relative_gap: float = 0.0,
        enumeration_limit: int = 20_000,
        allow_enumeration_fallback: bool = True,
        runtime_protocol: Any | None = None,
        episode_id: str | None = None,
        seed_slot: int | None = None,
        repetition_index: int | None = None,
        formulation: str = "compact",
    ) -> None:
        self.backend = backend
        self.solver_time_limit_seconds = float(solver_time_limit_seconds)
        self.process_time_limit_seconds = float(process_time_limit_seconds)
        self.threads = int(threads)
        self.logical_solver_seed = int(logical_solver_seed)
        self.relative_gap = float(relative_gap)
        self.enumeration_limit = int(enumeration_limit)
        self.allow_enumeration_fallback = bool(allow_enumeration_fallback)
        self.runtime_protocol = runtime_protocol
        self.episode_id = episode_id
        self.seed_slot = seed_slot
        self.repetition_index = repetition_index
        if formulation not in {"compact", "full"}:
            raise ValueError("formulation must be 'compact' or 'full'")
        self.formulation = formulation

    @property
    def name(self) -> str:
        return "ilp"

    def run(
        self, instance: CoordinationInstance, budget: RunBudget
    ) -> CoordinationResult:
        started = time.perf_counter()
        config = dict(budget.solver_config)
        backend = str(config.get("backend", self.backend))
        if backend == "enumeration":
            solved = self._solve_by_enumeration(instance, started, config)
        elif backend in {"cbc", "highs"}:
            if self.episode_id is None or self.seed_slot is None or self.repetition_index is None:
                raise ValueError(
                    f"{backend.upper()} production execution requires explicit loaded protocol "
                    "cell context"
                )
            if backend == "cbc":
                _validate_cbc_runtime_config(
                    config,
                    protocol=self.runtime_protocol,
                    episode_id=self.episode_id,
                    seed_slot=self.seed_slot,
                    repetition_index=self.repetition_index,
                )
            else:
                validate_solver_protocol(self.runtime_protocol, highs_identity())
            solved = self._solve_with_pulp(
                instance, config, compact_mode=self.formulation == "compact"
            )
            if solved is None:
                solved = (
                    instance.initial_allocation,
                    SolverReport(
                        status="unavailable", objective=None, best_bound=None,
                        runtime_seconds=time.perf_counter() - started, backend=backend,
                        backend_version="unavailable",
                        logical_solver_seed=int(config.get("logical_solver_seed", self.logical_solver_seed)),
                        threads=int(config.get("threads", self.threads)),
                        solver_time_limit_seconds=float(config.get("solver_time_limit_seconds", self.solver_time_limit_seconds)),
                        process_time_limit_seconds=float(config.get("process_time_limit_seconds", self.process_time_limit_seconds)),
                        relative_gap=float(config.get("relative_gap", self.relative_gap)),
                    ),
                )
        else:
            raise SolverUnavailable(f"unsupported ILP backend {backend!r}")

        allocation, report = solved
        termination = {
            "optimal": TerminationReason.COMPLETED,
            "timed_out": TerminationReason.TIMED_OUT,
            "infeasible": TerminationReason.UNAVAILABLE,
            "unbounded": TerminationReason.UNAVAILABLE,
            "unavailable": TerminationReason.UNAVAILABLE,
            "error": TerminationReason.UNAVAILABLE,
        }[report.status]
        return CoordinationResult(
            final_allocation=allocation,
            decisions=len(instance.initial_allocation.agents),
            termination=termination,
            diagnostics=report.diagnostics(),
        )

    # -- backends --------------------------------------------------------------

    def _solve_by_enumeration(
        self, instance: CoordinationInstance, started: float, config: dict[str, Any]
    ) -> tuple[Allocation, SolverReport]:
        if not self.allow_enumeration_fallback:
            raise SolverUnavailable(
                "no MILP backend is installed and the enumeration fallback is disabled; "
                "install the `solver` extra before running the ILP arm"
            )
        found = enumerate_optimum(instance, self.enumeration_limit)
        runtime = time.perf_counter() - started
        if found is None:
            # Too large to enumerate and no solver present.  Report the frozen starting
            # allocation with an explicit `unavailable` status: no objective claim, no
            # bound, nothing a downstream table could mistake for an optimum.
            return (
                instance.initial_allocation,
                SolverReport(
                    status="unavailable",
                    objective=None,
                    best_bound=None,
                    runtime_seconds=runtime,
                    backend="none",
                    backend_version="builtin",
                    logical_solver_seed=int(config.get("logical_solver_seed", self.logical_solver_seed)),
                    threads=int(config.get("threads", self.threads)),
                    solver_time_limit_seconds=float(config.get("solver_time_limit_seconds", self.solver_time_limit_seconds)),
                    process_time_limit_seconds=float(config.get("process_time_limit_seconds", self.process_time_limit_seconds)),
                    relative_gap=float(config.get("relative_gap", self.relative_gap)),
                ),
            )
        allocation, cost = found
        return (
            allocation,
                SolverReport(
                    status="optimal",
                    objective=cost,
                    best_bound=cost,
                runtime_seconds=runtime,
                backend="enumeration",
                backend_version="builtin",
                logical_solver_seed=int(config.get("logical_solver_seed", self.logical_solver_seed)),
                threads=int(config.get("threads", self.threads)),
                solver_time_limit_seconds=float(config.get("solver_time_limit_seconds", self.solver_time_limit_seconds)),
                    process_time_limit_seconds=float(config.get("process_time_limit_seconds", self.process_time_limit_seconds)),
                    relative_gap=float(config.get("relative_gap", self.relative_gap)),
                    solution_verified=True,
                    optimality_proven=True,
                ),
        )

    def _solve_with_pulp(
        self,
        instance: CoordinationInstance,
        config: dict[str, Any],
        *,
        compact_mode: bool | None = None,
    ) -> tuple[Allocation, SolverReport] | None:
        try:
            import pulp
        except ImportError:
            return None

        started = time.perf_counter()
        model_started = started
        agents = instance.initial_allocation.agents
        problem = pulp.LpProblem("pact_allocation", pulp.LpMinimize)

        # Under the frozen workload lift, worker assignment is separable from
        # workspace assignment.  Fix one deterministic balanced worker per task to
        # remove the worker symmetry while preserving the exact optimum.
        if compact_mode is None:
            # Private callers from the pre-runtime test harness explicitly exercise
            # the unrestricted formulation. Production `run()` always passes the
            # configured formulation, whose default is compact.
            compact_mode = False
        if compact_mode:
            selectable_positions = _balanced_worker_positions(instance)
        else:
            # Full formulation is retained only as an explicit validation/debug path.
            selectable_positions = {
                agent: tuple(range(len(instance.candidates[agent])))
                for agent in agents
            }
        formulation_label = "compact" if compact_mode else "full"
        select = {
            (agent, position): pulp.LpVariable(
                f"x_{agent.value}_{position}", cat="Binary"
            )
            for agent in agents
            for position in selectable_positions[agent]
        }
        for agent in agents:
            problem += (
                pulp.lpSum(
                    select[(agent, position)]
                    for position in selectable_positions[agent]
                )
                == 1
            )

        objective = []

        # Congestion: one indicator per (resource, level), with d_hat the marginal
        # per-use cost of the level.  Sum over levels reproduces n_r * d_r(n_r).
        resources = sorted(
            {
                resource.value
                for agent in agents
                for position in selectable_positions[agent]
                for resource in instance.candidates[agent].bundles[position]
            }
        )
        holders = {
            value: [
                (agent, position)
                for agent in agents
                for position in selectable_positions[agent]
                if any(
                    resource.value == value
                    for resource in instance.candidates[agent].bundles[position]
                )
            ]
            for value in resources
        }
        for value, keys in holders.items():
            from ...game import ResourceId

            resource = ResourceId(value)
            levels = len(keys)
            level_vars = [
                pulp.LpVariable(f"y_{value}_{level}", cat="Binary")
                for level in range(1, levels + 1)
            ]
            problem += pulp.lpSum(level_vars) == pulp.lpSum(
                select[key] for key in keys
            )
            for earlier, later in zip(level_vars, level_vars[1:]):
                problem += later <= earlier
            for level, variable in enumerate(level_vars, start=1):
                marginal = level * instance.delays.delay(resource, level) - (
                    level - 1
                ) * instance.delays.delay(resource, level - 1)
                objective.append(marginal * variable)

        # Conflict: one indicator per co-selected task pair and workspace, at the
        # 2*gamma system rate. Worker choices are fixed above, so indexing by worker
        # pairs would only duplicate this exact objective.
        gamma = instance.game_config.gamma
        if compact_mode:
            workspace_positions = {
                agent: _positions_by_workspace(
                    instance.candidates[agent].bundles,
                    selectable_positions[agent],
                )
                for agent in agents
            }
            for left, right in combinations(agents, 2):
                weight = instance.task_interaction(left, right)
                if weight <= 0:
                    continue
                for workspace in sorted(
                    set(workspace_positions[left]) & set(workspace_positions[right])
                ):
                    left_selected = pulp.lpSum(
                        select[(left, position)]
                        for position in workspace_positions[left][workspace]
                    )
                    right_selected = pulp.lpSum(
                        select[(right, position)]
                        for position in workspace_positions[right][workspace]
                    )
                    together = pulp.LpVariable(
                        f"z_{left.value}_{right.value}_w{workspace}", cat="Binary"
                    )
                    problem += together >= left_selected + right_selected - 1
                    objective.append(2.0 * gamma * weight * together)
        else:
            for left, right in combinations(agents, 2):
                for left_position in selectable_positions[left]:
                    for right_position in selectable_positions[right]:
                        weight = _pair_conflict(
                            instance,
                            instance.candidates[left].bundles[left_position],
                            instance.candidates[right].bundles[right_position],
                        )
                        if weight <= 0:
                            continue
                        together = pulp.LpVariable(
                            f"z_{left.value}_{left_position}_{right.value}_{right_position}",
                            cat="Binary",
                        )
                        problem += together >= (
                            select[(left, left_position)]
                            + select[(right, right_position)]
                            - 1
                        )
                        objective.append(2.0 * gamma * weight * together)

        problem += pulp.lpSum(objective)
        model_build_seconds = time.perf_counter() - model_started
        variable_count = len(problem.variables())
        constraint_count = len(problem.constraints)
        backend = str(config.get("backend", self.backend))
        configured_solver_time = float(config["solver_time_limit_seconds"])
        configured_process_time = float(config["process_time_limit_seconds"])
        remaining_deadline = configured_process_time - model_build_seconds
        if remaining_deadline <= 0:
            return (
                instance.initial_allocation,
                SolverReport(
                    status="timed_out", objective=None, best_bound=None,
                    runtime_seconds=time.perf_counter() - started, backend=backend,
                    raw_status="ModelBuildDeadline",
                    solver_time_limit_seconds=0.0,
                    process_time_limit_seconds=configured_process_time,
                    termination_source="model_build",
                    model_build_seconds=model_build_seconds,
                    solver_seconds=0.0,
                    total_wall_seconds=time.perf_counter() - started,
                    variable_count=variable_count,
                    constraint_count=constraint_count,
                    formulation=formulation_label,
                ),
            )
        solver_time = min(configured_solver_time, remaining_deadline)
        process_time = min(configured_process_time, remaining_deadline)
        threads = int(config["threads"])
        logical_seed = int(config["logical_solver_seed"])
        clp_seed = int(config["clp_seed"]) if "clp_seed" in config else None
        cbc_seed = int(config["cbc_seed"]) if "cbc_seed" in config else None
        relative_gap = float(config["relative_gap"])
        solver_started = time.perf_counter()
        try:
            solver_config = {
                "solver_time_limit_seconds": solver_time,
                "process_time_limit_seconds": process_time,
                "threads": threads,
                "relative_gap": relative_gap,
                "logical_solver_seed": logical_seed,
            }
            if backend == "cbc":
                solver_config.update({"clp_seed": clp_seed, "cbc_seed": cbc_seed})
                execution = solve_cbc_supervised(problem, solver_config)
            elif backend == "highs":
                execution = solve_highs_supervised(problem, solver_config)
            else:
                raise SolverUnavailable(f"unsupported ILP backend {backend!r}")
        except Exception:
            return (
                instance.initial_allocation,
                SolverReport(
                    status="error", objective=None, best_bound=None,
                    runtime_seconds=time.perf_counter() - started, backend=backend,
                    raw_status="ExecutionError", logical_solver_seed=logical_seed,
                    clp_seed=clp_seed, cbc_seed=cbc_seed, threads=threads,
                    solver_time_limit_seconds=solver_time,
                    process_time_limit_seconds=process_time,
                    relative_gap=relative_gap,
                    model_build_seconds=model_build_seconds,
                    solver_seconds=time.perf_counter() - solver_started,
                    total_wall_seconds=time.perf_counter() - started,
                    variable_count=variable_count,
                    constraint_count=constraint_count,
                ),
            )
        solver_seconds = time.perf_counter() - solver_started
        runtime = time.perf_counter() - started
        classification, classification_source = (
            classify_cbc_execution(execution)
            if backend == "cbc" else ("", "")
        )
        if classification == "error":
            return (
                instance.initial_allocation,
                SolverReport(
                    status="error", objective=None, best_bound=None,
                    runtime_seconds=runtime, backend=backend,
                    raw_status=execution.raw_status,
                    logical_solver_seed=logical_seed, clp_seed=clp_seed,
                    cbc_seed=cbc_seed, threads=threads,
                    solver_time_limit_seconds=solver_time,
                    process_time_limit_seconds=process_time,
                    termination_source=classification_source,
                    process_wall_clock_seconds=execution.process_wall_clock_seconds,
                    process_gone=execution.process_gone,
                    relative_gap=relative_gap,
                    solution_verified=False,
                    optimality_proven=False,
                    solution_status=execution.solution_status,
                    model_build_seconds=model_build_seconds,
                    solver_seconds=solver_seconds,
                    total_wall_seconds=runtime,
                    variable_count=variable_count,
                    constraint_count=constraint_count,
                ),
            )
        status = execution.lp_status

        if status == "Infeasible":
            return (
                instance.initial_allocation,
                SolverReport(
                    status="infeasible",
                    objective=None,
                    best_bound=None,
                    runtime_seconds=runtime,
                    backend=backend,
                    raw_status=execution.raw_status, logical_solver_seed=logical_seed,
                    clp_seed=clp_seed, cbc_seed=cbc_seed, threads=threads,
                    solver_time_limit_seconds=solver_time,
                    process_time_limit_seconds=process_time,
                    termination_source="solver_internal" if not execution.hard_timeout else "process_hard",
                    process_wall_clock_seconds=execution.process_wall_clock_seconds,
                    process_gone=execution.process_gone,
                    relative_gap=relative_gap,
                    solution_status=execution.solution_status,
                    model_build_seconds=model_build_seconds,
                    solver_seconds=solver_seconds,
                    total_wall_seconds=runtime,
                    variable_count=variable_count,
                    constraint_count=constraint_count,
                ),
            )

        if status in {"Unbounded", "Undefined"} or execution.hard_timeout:
            report_status = "unbounded" if status == "Unbounded" else (
                "timed_out" if execution.hard_timeout else "error"
            )
            return (
                instance.initial_allocation,
                SolverReport(
                    status=report_status, objective=None, best_bound=None,
                    runtime_seconds=runtime, backend=backend,
                    raw_status=execution.raw_status, logical_solver_seed=logical_seed,
                    clp_seed=clp_seed, cbc_seed=cbc_seed, threads=threads,
                    solver_time_limit_seconds=solver_time,
                    process_time_limit_seconds=process_time,
                    termination_source=("process_hard" if execution.hard_timeout else "solver"),
                    process_wall_clock_seconds=execution.process_wall_clock_seconds,
                    process_gone=execution.process_gone,
                    relative_gap=relative_gap,
                    solution_status=execution.solution_status,
                    model_build_seconds=model_build_seconds,
                    solver_seconds=solver_seconds,
                    total_wall_seconds=runtime,
                    variable_count=variable_count,
                    constraint_count=constraint_count,
                ),
            )

        chosen = {}
        for agent in agents:
            selected_positions = []
            for index in selectable_positions[agent]:
                value = select[(agent, index)].value()
                if value is None:
                    selected_positions = []
                    break
                try:
                    numeric_value = float(value)
                except (TypeError, ValueError):
                    selected_positions = []
                    break
                if not math.isfinite(numeric_value) or abs(numeric_value - round(numeric_value)) > 1e-6:
                    selected_positions = []
                    break
                if round(numeric_value) not in (0, 1):
                    selected_positions = []
                    break
                if round(numeric_value) == 1:
                    selected_positions.append(index)
            if len(selected_positions) != 1:
                return (
                    instance.initial_allocation,
                    SolverReport(
                        status="timed_out",
                        objective=None,
                        best_bound=None,
                        runtime_seconds=runtime,
                        backend=backend,
                        raw_status=execution.raw_status or "Stopped",
                        logical_solver_seed=logical_seed, clp_seed=clp_seed,
                        cbc_seed=cbc_seed, threads=threads,
                        solver_time_limit_seconds=solver_time,
                        process_time_limit_seconds=process_time,
                        termination_source="solver_internal",
                        process_wall_clock_seconds=execution.process_wall_clock_seconds,
                        relative_gap=relative_gap,
                        process_gone=execution.process_gone,
                        solution_status=execution.solution_status,
                        model_build_seconds=model_build_seconds,
                        solver_seconds=solver_seconds,
                        total_wall_seconds=runtime,
                        variable_count=variable_count,
                        constraint_count=constraint_count,
                    ),
                )
            chosen[agent] = instance.candidates[agent].bundles[selected_positions[0]]

        allocation = Allocation(chosen)
        # Score the incumbent with the common cost function rather than trusting the
        # solver's own objective readout.
        cost = system_cost(
            allocation, instance.graph, instance.delays, instance.game_config.gamma
        )
        runtime = time.perf_counter() - started
        mapped = (
            map_cbc_execution(execution, incumbent_objective=cost, bound=None)
            if backend == "cbc"
            else map_highs_execution(execution, incumbent_objective=cost)
        )
        # Construction, supervised solve, and incumbent extraction share one wall
        # deadline. A solver-reported OPTIMAL result is downgraded if the enclosing
        # lifecycle crossed that deadline before extraction completed.
        if runtime > configured_process_time:
            mapped = SolverResult(
                "FEASIBLE_TIMEOUT",
                cost,
                mapped.best_bound,
                True,
                False,
                mapped.solution_status,
            )
        if mapped.status == "OPTIMAL":
            report_status = "optimal"
            termination_source = "solver"
        elif mapped.status == "FEASIBLE_TIMEOUT":
            report_status = "timed_out"
            termination_source = "solver_internal"
        else:
            report_status = "error"
            termination_source = "solver"
        return (
            allocation,
            SolverReport(
                status=report_status,
                objective=cost,
                best_bound=mapped.best_bound,
                runtime_seconds=runtime,
                backend=backend,
                raw_status=execution.raw_status, logical_solver_seed=logical_seed,
                clp_seed=clp_seed, cbc_seed=cbc_seed, threads=threads,
                solver_time_limit_seconds=solver_time,
                process_time_limit_seconds=process_time,
                termination_source=termination_source,
                process_wall_clock_seconds=execution.process_wall_clock_seconds,
                relative_gap=relative_gap,
                solution_verified=mapped.solution_verified,
                optimality_proven=mapped.optimality_proven,
                process_gone=execution.process_gone,
                solution_status=mapped.solution_status,
                model_build_seconds=model_build_seconds,
                solver_seconds=solver_seconds,
                total_wall_seconds=runtime,
                variable_count=variable_count,
                constraint_count=constraint_count,
                formulation=formulation_label,
            ),
        )


def _positions_by_workspace(
    bundles: Sequence[Bundle], positions: Sequence[int] | None = None
) -> dict[int, list[int]]:
    """Group candidate indices by their single repository workspace."""

    grouped: dict[int, list[int]] = {}
    selected = range(len(bundles)) if positions is None else positions
    for position in selected:
        bundle = bundles[position]
        workspaces = {
            parse_repo_resource(resource.value)[1]
            for resource in bundle
            if is_repo_resource(resource.value)
        }
        if len(workspaces) != 1:
            raise ValueError(
                "every ILP candidate must place all repository resources in exactly "
                "one workspace"
            )
        workspace = next(iter(workspaces))
        grouped.setdefault(workspace, []).append(position)
    return grouped


def _worker_of(bundle: Bundle) -> int:
    workers = {
        parse_worker_resource(resource.value)
        for resource in bundle
        if is_worker_resource(resource.value)
    }
    if len(workers) != 1:
        raise ValueError(
            "every ILP candidate must contain exactly one validation worker"
        )
    return next(iter(workers))


def _balanced_worker_positions(
    instance: CoordinationInstance,
) -> dict[AgentId, tuple[int, ...]]:
    """Fix a deterministic balanced worker assignment when compact mode is exact.

    Compact mode is deliberately rejected unless every task exposes the complete
    workspace-by-worker product, all tasks have the same worker set, workers have no
    interaction edges, and workers share one delay class.  Those guards are what make
    the worker objective separable from workspace placement.
    """

    from ...game import ResourceId

    agents = tuple(sorted(instance.initial_allocation.agents, key=lambda item: item.value))
    if not agents:
        raise ValueError("ILP candidates expose no tasks")

    worker_sets: list[set[int]] = []
    workspace_sets: list[set[int]] = []
    product_positions: dict[AgentId, dict[tuple[int, int], int]] = {}
    worker_resources: dict[int, ResourceId] = {}
    for agent in agents:
        pairs: dict[tuple[int, int], int] = {}
        for position, bundle in enumerate(instance.candidates[agent].bundles):
            worker = _worker_of(bundle)
            workers = {
                parse_worker_resource(resource.value)
                for resource in bundle
                if is_worker_resource(resource.value)
            }
            worker_resources.setdefault(
                worker,
                next(resource for resource in bundle if is_worker_resource(resource.value)),
            )
            workspaces = {
                parse_repo_resource(resource.value)[1]
                for resource in bundle
                if is_repo_resource(resource.value)
            }
            if len(workspaces) != 1:
                raise ValueError(
                    "every ILP candidate must place all repository resources in exactly "
                    "one workspace"
                )
            workspace = next(iter(workspaces))
            key = (workspace, worker)
            if key in pairs:
                raise ValueError("candidate topology must contain one placement per workspace/worker pair")
            pairs[key] = position
        if not pairs:
            raise ValueError("ILP candidates expose no validation workers")
        workers = {worker for _workspace, worker in pairs}
        workspaces = {workspace for workspace, _worker in pairs}
        worker_sets.append(workers)
        workspace_sets.append(workspaces)
        product_positions[agent] = pairs

    expected_workers = worker_sets[0]
    expected_workspaces = workspace_sets[0]
    if any(workers != expected_workers for workers in worker_sets[1:]):
        raise ValueError("every task must expose the same validation-worker set")
    if any(workspaces != expected_workspaces for workspaces in workspace_sets[1:]):
        raise ValueError("every task must expose the same workspace set")
    expected_pairs = {
        (workspace, worker)
        for workspace in expected_workspaces
        for worker in expected_workers
    }
    if any(set(pairs) != expected_pairs for pairs in product_positions.values()):
        raise ValueError("candidate topology must contain the complete workspace-by-worker product")
    for agent, pairs in product_positions.items():
        for worker in expected_workers:
            eligible_workspaces = {
                workspace for workspace, candidate_worker in pairs
                if candidate_worker == worker
            }
            if eligible_workspaces != expected_workspaces:
                raise ValueError(
                    "compact ILP requires task-independent worker eligibility"
                )
    # Worker interaction edges must be absent in both the graph and direct collisions.
    for worker, resource in worker_resources.items():
        if instance.graph.collision_weight(resource) != 0:
            raise ValueError("compact ILP requires zero worker-interaction edges")
        if any(instance.graph.weight(resource, neighbor) != 0 for neighbor in instance.graph.neighbors(resource)):
            raise ValueError("compact ILP requires zero worker-interaction edges")

    # The compact decomposition requires one common worker delay class.  The frozen
    # provider exposes classify(); retain a value-based fallback for test doubles.
    classes = getattr(instance.delays, "classify", None)
    if callable(classes):
        worker_classes = {classes(resource) for resource in worker_resources.values()}
        if len(worker_classes) != 1:
            raise ValueError("compact ILP requires one worker delay class")
    else:
        signatures = {
            tuple(instance.delays.delay(resource, occupancy) for occupancy in (0, 1, 2))
            for resource in worker_resources.values()
        }
        if len(signatures) != 1:
            raise ValueError("compact ILP requires one worker delay class")

    worker_ids = sorted(expected_workers)
    selected: dict[AgentId, tuple[int, ...]] = {}
    for agent_index, agent in enumerate(agents):
        assigned_worker = worker_ids[agent_index % len(worker_ids)]
        selected[agent] = tuple(
            product_positions[agent][(workspace, assigned_worker)]
            for workspace in sorted(expected_workspaces)
        )
    return selected


def _pair_conflict(
    instance: CoordinationInstance, left: Bundle, right: Bundle
) -> float:
    graph = instance.graph
    total = 0.0
    for first in left:
        for second in right:
            if first == second:
                total += graph.collision_weight(first)
            else:
                total += graph.weight(first, second)
    return total
