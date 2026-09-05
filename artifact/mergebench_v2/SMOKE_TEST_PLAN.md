# Bounded smoke test plan

This plan is prepared but not executed.

Selected bounded discovery candidates from official Builder input metadata:

- `mitsuhiko/flask`
- `jakubroztocil/httpie`
- `jekyll/jekyll`
- `ReactiveX/RxJava`
- `trekhleb/javascript-algorithms`

The exact bounded command, from `artifact/`, is:

```powershell
python -m src.data.mergebench_v2.cli smoke --repo mitsuhiko/flask --repo jakubroztocil/httpie --repo jekyll/jekyll --repo ReactiveX/RxJava --repo trekhleb/javascript-algorithms --max-repositories 5
```

The CLI must create only `artifact/mergebench_v2/staging/`,
`completed/`, `failed/`, and status/audit files below the v2 root. It must
never write legacy `data/normalized`, `data/recovered`, or legacy audit paths.
Ephemeral cache writes, if a smoke adapter needs them, are limited to
`artifact/mergebench_v2/cache/{git,worktrees,build,parser}/`.

Pass criteria: all source identities validate; each selected repository has a
single transaction; no staging transaction is promoted without G0-G7; status
ledger rows are unique; any non-complete case has an explicit terminal class;
exact official fingerprint lookup is reported, including a bounded no-match
result. Legacy comparison is optional. This is a bounded discovery smoke plan,
not a production command.
