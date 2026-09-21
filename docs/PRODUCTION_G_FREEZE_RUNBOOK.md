# Production G freeze runbook

## Gate bắt buộc

Không chạy production build cho tới khi nhóm/GVHD đã review và commit hai trạng thái
trong `docs/protocol/static_allocation_v1/decision_record.json`:

```json
"status": "FROZEN"
```

và:

```json
"interaction_graph_v1": {"status": "FROZEN"}
```

Commit phê duyệt phải được tạo trước khi xem outcome PACT/baseline. Không sửa record
sau pilot; mọi thay đổi khi đó cần protocol version mới.

## Phạm vi được khóa

- Frozen64-derived eligible set: 60 repository.
- Maximum cohort được materialize trước outcome: 5 pilot + 20 initial + 20 expansion.
- 15 reserve còn lại không thuộc protocol v1.
- Primary G: COCHANGE Jaccard, 365 ngày, base commit exclusive, không merge, loại
  commit trên 100 file, rename similarity 50%.
- Sensitivity: 730 ngày và 365 ngày include-large.
- H không được nhập lại vào G.

## Chạy từ CMD tại repository root

Kiểm tra input, trạng thái freeze và output path mới:

```cmd
cd /d A:\workspace\pact-multiagent
python artifact\scripts\build_and_freeze_production_g.py --check-only
```

Chỉ khi kết quả là `"status": "READY"`, chạy build Git-history:

```cmd
python artifact\scripts\build_and_freeze_production_g.py
```

Lệnh thứ hai có thể chạy lâu và cần bare Git cache. Nó không chạy PACT/baseline và
không đọc method outcome.

## Acceptance

Hai thư mục mới phải tồn tại:

```text
artifact/data/confirmatory_inputs_v6_candidate/
artifact/data/confirmatory_g_v6_candidate/
```

Trong G root phải có:

```text
interaction_weights_candidate.json
interaction_weights_frozen.json
projected_g_report.json
g_freeze_report.json
projected_cochange_edges.parquet
projected_cochange_edges_sensitivity_24m.parquet
projected_cochange_edges_sensitivity_include_large.parquet
```

Chấp nhận chỉ khi `g_freeze_report.json` có `status=PASS`, `repositories=45`, mọi
checksum khớp và không có overwrite. Không đổi tên candidate cũ thành frozen.
