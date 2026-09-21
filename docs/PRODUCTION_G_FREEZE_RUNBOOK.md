# Production G candidate/freeze runbook

Production G is a **post-pilot** artifact. Pilot-v9 continues to use the already
bound Candidate G v5. Never substitute the historical `original-DAG` graph.

## 1. Apply the blinded gate once

Keep both approval statuses at `PROPOSED_FOR_TEAM_FREEZE`. After all pilot raw
outputs are sealed, create the method-blinded summary and run:

```cmd
cd /d A:\workspace\pact-multiagent
python artifact\scripts\run_pilot_gate.py --decision-record docs\protocol\static_allocation_v1\decision_record.json --summary artifact\results\pilot_method_blinded_summary.json --output artifact\results\pilot_expansion_decision.json
```

The gate is allowed to choose only 20/40 repositories and 6/12 activation seeds.
It cannot choose repository identities. Expansion identities are the deterministic
ranked prefix registered before pilot outcomes.

## 2. Build Candidate production G

Do this while the decision remains proposed:

```cmd
python artifact\scripts\build_and_freeze_production_g.py --phase candidate --pilot-gate artifact\results\pilot_expansion_decision.json --check-only
python artifact\scripts\build_and_freeze_production_g.py --phase candidate --pilot-gate artifact\results\pilot_expansion_decision.json
```

The build uses only the gate-selected 20 or 40 confirmatory repositories. It
excludes all five pilot repositories. Output remains `CANDIDATE_NOT_FROZEN`.

## 3. Audit and team/GVHD approval

Review `confirmatory_selection.json`, `projected_g_report.json`, leakage checks and
checksums. Then commit these two approval-state changes in
`docs/protocol/static_allocation_v1/decision_record.json` without changing any
scientific field:

```json
"status": "FROZEN"
```

and:

```json
"interaction_graph_v1": {"status": "FROZEN"}
```

## 4. Promote the audited candidate

```cmd
python artifact\scripts\build_and_freeze_production_g.py --phase freeze --check-only
python artifact\scripts\build_and_freeze_production_g.py --phase freeze
```

Promotion recomputes a semantic decision checksum which excludes only governance
status fields. Any policy/cohort change between candidate build and approval fails.

## Acceptance

`g_freeze_report.json` must report `status=PASS` and `repositories=20` or `40`
exactly as selected by the gate. Every edge must be COCHANGE-only, remain within
the final resource projection and precede the pinned base-commit cutoff. Scripts
refuse overwrite; a changed policy requires a new protocol and versioned output.
