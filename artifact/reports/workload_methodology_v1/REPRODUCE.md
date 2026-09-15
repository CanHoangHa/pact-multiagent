# Tái lập các kiểm tra nhỏ của methodology review

Chạy từ repository root trong PowerShell. Cần Python, pyarrow và package source hiện có trong artifact. Không chạy pipeline audit/search/optimizer, không hydrate repo, không benchmark, không ghi output chính thức. Lệnh chỉ in kết quả và assert, không tạo file.

```powershell
$methodologyCheck = @'
from pathlib import Path
from collections import Counter, defaultdict
from fractions import Fraction
import hashlib, itertools, json, math, sys

sys.path.insert(0, "artifact")
from src.data.benchmark.concurrent_swe.workload_revision.core import read_rows, metrics
from src.data.benchmark.concurrent_swe.workload_revision.search import check_certificate, infeasibility

review = Path("artifact/reports/workload_methodology_v1")
evidence = json.loads((review / "evidence_checks.json").read_text(encoding="utf-8"))
for item in evidence["input_hashes"]:
    with Path(item["path"]).open("rb") as stream:
        assert hashlib.file_digest(stream, "sha256").hexdigest() == item["sha256"], item["path"]

run = Path("artifact/interaction_graph_v1/workload_revision_v1") / evidence["source_audit_design_id"]
nodes = read_rows("artifact/interaction_graph_v1/benchmark_sampling/task_overlap_nodes.parquet",
                 ["instance_id", "repository_id", "base_commit_full", "target_files"])
frozen = read_rows("artifact/interaction_graph_v1/benchmark_sampling/selected_repositories.parquet")
bases = {r["repository_id"]: r["base_commit_full"] for r in frozen}
assert len(bases) == 64
assert all(len(b) == 40 and all(c in "0123456789abcdef" for c in b) for b in bases.values())
assert all(r["base_commit_full"] == bases[r["repository_id"]] for r in nodes)
targets = {repo: {r["instance_id"]: set(r["target_files"]) for r in nodes if r["repository_id"] == repo}
           for repo in bases}
covers = json.loads((run / "data/clique_cover_certificates.json").read_text())
assert all(check_certificate(targets[repo], covers[repo]) for repo in bases)
for cell in evidence["certificate_recheck"]["cells"]:
    excluded = sum(infeasibility(targets[repo], cell["N"], cell["tier"], covers[repo])["proven"]
                   for repo in bases)
    assert excluded == cell["proven_excluded_repos"]

witnesses = read_rows(run / "data/all_validated_witnesses.parquet",
                     ["N", "m", "repository_id", "base_commit_full"])
assert len(witnesses) == 8769
assert all(e["base_commit_full"] == bases[e["repository_id"]] for e in witnesses)
for probe in evidence["cutoff_probe"]["probes"]:
    t1, t2 = Fraction(probe["t1"]), Fraction(probe["t2"])
    groups = defaultdict(set)
    for e in witnesses:
        delta = Fraction(e["m"], e["N"])
        tier = "LOW" if delta < t1 else "MEDIUM" if delta < t2 else "HIGH"
        groups[e["N"], tier].add(e["repository_id"])
    counts = [[len(groups[n, tier]) for tier in ["LOW", "MEDIUM", "HIGH"]]
              for n in [4, 8, 16, 32, 64]]
    assert counts == probe["support"]
    if "common_repos_all_15_cells" in probe:
        assert len(set.intersection(*groups.values())) == probe["common_repos_all_15_cells"]
    print("CUTS", str(t1), str(t2), counts)

files = {r["instance_id"]: r["target_files"] for r in nodes}
before = read_rows(run / "data/current_episode_metrics.parquet")
after = read_rows(run / "data/candidates/balanced/episode_manifest.parquet")
key = lambda e: (e["repository_id"], e["base_commit_full"], e["N"], e["tier"])
old = {key(e): e for e in before}
fp = lambda e: Counter(tuple(sorted(set(files[t]))) for t in e["task_ids"])
eta = lambda e: max(Counter(f for t in e["task_ids"] for f in set(files[t])).values(), default=0) / e["N"]
assert len(after) == len(before) == 288
assert {key(e) for e in after} == set(old)
assert sum(e["episode_id"] != old[key(e)]["episode_id"] for e in after) == 29
assert all(fp(e) == fp(old[key(e)]) and eta(e) == eta(old[key(e)]) for e in after)
assert len({t for e in before for t in e["task_ids"]}) == 3090
assert len({t for e in after for t in e["task_ids"]}) == 2999

for footprints, expected_eta in [([{ "f" }] * 3, 1), ([{"a","b"}, {"a","c"}, {"b","c"}], 2/3)]:
    mm = metrics([0,1,2], dict(enumerate(footprints)))
    assert all(mm[k] == 1 for k in ["delta", "rho", "lcc_fraction", "max_degree_fraction"])
    assert max(Counter(f for fs in footprints for f in fs).values()) / 3 == expected_eta
edges = {(i,i+1) for i in range(5)}
batch_mean = sum(sum(pair in edges for pair in itertools.combinations(batch, 2))
                 for batch in itertools.combinations(range(6), 3)) / math.comb(6, 3)
assert batch_mean == math.comb(3, 2) * len(edges) / math.comb(6, 2) == 1
assert not Path("docs/protocol/frozen64_shortfall_amendment.md").exists()
print("PASS: hashes, 64 certificates, bases, five cutoff probes, balanced incidence, mathematical examples")
'@
$methodologyCheck | python -X utf8 -
```

Đối chiếu proposal: đọc main.pdf §3.1–3.3, §5.1, §5.3–5.4, §6.2 và supplement Appendix K; đối chiếu PLAN.md §6 về simulation. Việc không tìm thấy amendment/cutoff là kết luận cho đúng checkout/hash này, không tuyên bố về mọi tài liệu ngoài repository.
