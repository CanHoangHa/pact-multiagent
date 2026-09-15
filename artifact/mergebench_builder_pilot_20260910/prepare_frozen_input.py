import json
from pathlib import Path
import csv

root = Path(__file__).parent.parent
src = root / "mergebench_v2/audits/replay_6repos_v3/repositories/0003_gin-gonic_gin.json"
out = Path(__file__).parent / "inputs/gin_frozen_100.csv"
d = json.loads(src.read_text(encoding="utf-8"))
rows = []
for m in d["merges"]:
    rows.append({
        "repository": m["repository"],
        "merge_commit": m["merge_commit"],
        "parent_1": m["parent_1"],
        "parent_2": m["parent_2"],
        "branch_name": m.get("branch_ref", ""),
        "merge_idx": m["merge_index"],
        "cutoff_commit": m.get("cutoff_commit", ""),
        "cutoff_timestamp": m.get("cutoff_timestamp", ""),
    })
out.parent.mkdir(parents=True, exist_ok=True)
rows.sort(key=lambda r: r["merge_idx"])
with out.open("w", newline="", encoding="utf-8") as f:
    w = csv.DictWriter(f, fieldnames=list(rows[0]))
    w.writeheader()
    w.writerows(rows)
print(out, len(rows), rows[0])
out20 = Path(__file__).parent / "inputs/gin_frozen_20.csv"
selected = set(range(12)) | {17, 21, 24, 41, 59, 64, 69, 70}
rows20 = [r for r in rows if int(r["merge_idx"]) in selected]
with out20.open("w", newline="", encoding="utf-8") as f:
    w = csv.DictWriter(f, fieldnames=list(rows[0]))
    w.writeheader()
    w.writerows(rows20)
print(out20, 20)
