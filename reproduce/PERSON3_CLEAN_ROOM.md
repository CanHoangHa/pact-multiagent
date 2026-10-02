# Person 3 clean-room reproduction guide

Person 3 validates an immutable replication-package release candidate from a
fresh checkout. Do not read files from an operator workspace and do not edit
the package after receipt. A correction creates a new RC.

## Inputs received out of band

- Replication archive and its SHA-256.
- Git repository URL, submission commit and package version.
- Required CPU/RAM/disk estimate.
- Optional full-rerun instructions. Full benchmark execution is not a
  prerequisite for analysis reproduction.

## 1. Prepare a clean checkout

```bash
git clone <repository-url> pact-multiagent-clean
cd pact-multiagent-clean
git checkout --detach <submission-commit>
git status --porcelain
```

The last command must print nothing. Extract the replication archive to a new
directory outside this checkout. Do not reuse Docker/uv outputs from the
operator workspace.

## 2. Verify package integrity

Linux/macOS:

```bash
./reproduce/verify_package.sh <package-root> final <report-directory>/verify.json
```

Windows PowerShell:

```powershell
./reproduce/verify_package.ps1 `
  -PackageRoot '<package-root>' `
  -Phase final `
  -Report '<report-directory>\verify.json'
```

Interpretation:

| Exit | Meaning | Action |
|---:|---|---|
| 0 | `PASS` | Continue. |
| 2 | Invalid, tampered, identity/count mismatch | Stop and report the JSON errors. |
| 3 | Incomplete package | Stop and request the named missing payloads. |
| 4 | Usage/environment failure | Fix only the environment; do not edit package data. |

## 3. Inspect the analysis plan

Run the dry-run first. It validates the package and source identity but writes
no analysis output.

```bash
uv run python reproduce/reproduce_analysis.py \
  --package-root <package-root> \
  --source-root . \
  --output-root <new-output-root> \
  --dry-run
```

The printed command plan must reference only package payloads and the clean
checkout. Unexpected absolute operator paths are a failure.

## 4. Reproduce tables/statistics

```bash
uv run python reproduce/reproduce_analysis.py \
  --package-root <package-root> \
  --source-root . \
  --output-root <new-output-root>
```

Success requires exit `0` and
`<new-output-root>/reproduction-report.json` with `status: PASS`.

The standalone comparison can be rerun without regenerating analyses:

```bash
uv run python reproduce/compare_reproduction_output.py \
  --package-root <package-root> \
  --actual-root <new-output-root> \
  --report <report-directory>/comparison.json
```

## 5. Smoke rerun

Inspect the checksum-bound smoke contract first (dry-run), then execute it:

```bash
uv run python reproduce/rerun_smoke.py \
  --package-root <package-root> \
  --source-root . \
  --output-root <new-smoke-output-root> \
  --report <report-directory>/smoke.json

uv run python reproduce/rerun_smoke.py \
  --package-root <package-root> \
  --source-root . \
  --output-root <new-smoke-output-root> \
  --report <report-directory>/smoke.json \
  --execute
```

The runner loads only commands declared in the verified package, enforces the
locked submission commit and writes outside the package. The smoke gate checks
execution viability and identity; it does not replace the released full
benchmark.

Required smoke evidence:

- package SHA and submission commit;
- exact Docker image ID;
- command and exit code;
- expected/completed/failed cell counts;
- elapsed time and CPU/RAM/disk information;
- validator report.

If a `smoke_contract` is absent from the final package, classify clean-room
testing as `BLOCKED_PACKAGE_MISSING_SMOKE_CONTRACT`; do not invent a command.

The complete benchmark plan can be inspected with `rerun_full.py` using the
same arguments. It is dry-run by default. Full execution is optional before
submission and requires `--execute` plus the resources stated in its contract.

## Acceptance

Clean-room reproduction passes only when package verification, analysis
reproduction, expected-output comparison and the supplied smoke contract all
pass without editing package files or using extra undocumented commands.
