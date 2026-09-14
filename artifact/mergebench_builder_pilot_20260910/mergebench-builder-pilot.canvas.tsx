import { H1, H2, Pill, Row, Stat, Text, useHostTheme, useState } from "cursor/canvas";

type MatrixRow = [string, string, string, string, string, string];

const matrix: MatrixRow[] = [
  ["Git provenance", "Canonical repository identity", "Yes: repository slug", "—", "Canonicalize host/case", "No"],
  ["Git provenance", "Repository URL", "No column", "Yes: slug or remote URL", "Persist URL", "No"],
  ["Git provenance", "Repository UID", "No", "Yes: canonical identity hash", "Keep PACT UID rule", "No"],
  ["Git provenance", "Merge commit", "Yes", "—", "Verify object", "No"],
  ["Git provenance", "Parent 1 / parent 2", "Yes", "—", "Verify topology", "No"],
  ["Git provenance", "Branch / ref", "Yes: branch_name", "—", "Optional normalization", "No"],
  ["Git provenance", "Original conflicted full path", "Only in memory before rename", "Not reliable after basename cache", "Sidecar at status parse", "No, with sidecar"],
  ["Git provenance", "Merge index", "Yes: merge_idx", "—", "Scope by repository/run", "No"],
  ["Git provenance", "Resolution commit", "Implicit: merge_commit", "Yes", "Persist explicit alias", "No"],
  ["Git provenance", "Repository snapshot identity", "No", "Yes: refs/object inventory hash", "Keep PACT snapshot ID", "No"],
  ["Git provenance", "Cutoff commit / timestamp", "No", "Timestamp derivable once chosen", "PACT owns selection policy", "No"],
  ["Git provenance", "Replay exit code", "No", "Capture git merge return code", "Small instrumentation", "No"],
  ["Git provenance", "Replay verified evidence", "No", "Index stages + markers + final blob", "Keep PACT verification", "No"],
  ["Conflict", "Conflicted file", "Yes as full raw/final files; ID in CSV", "—", "Join with path sidecar", "No"],
  ["Conflict", "Conflict marker / block", "Yes", "—", "Optional hashes", "No"],
  ["Conflict", "Ours / theirs", "Inside marker block", "Yes: marker parse", "Materialize columns", "No"],
  ["Conflict", "Surrounding context", "Yes: default ±5 lines", "Adjustable", "Record context policy", "No"],
  ["Conflict", "Resolved snippet", "Yes when context match succeeds", "From final file + anchors", "Account skipped extraction", "No"],
  ["Conflict", "Resolved full file", "Yes: *.final_merged", "—", "Retain", "No"],
  ["Conflict", "Line ranges", "No artifact columns", "Already in memory", "Sidecar start/end", "No"],
  ["Conflict", "Multiple blocks per file", "Yes: numbered suffix", "—", "Preserve ordering", "No"],
  ["Conflict", "Stable block / hunk identity", "No: run-local numeric ID", "Repo+merge+path+content hash", "Define stable ID", "No"],
  ["Official", "Question / answer", "Yes", "—", "Fingerprint exactly", "No"],
  ["Official", "Prompt", "Yes: one user message", "System/SFT variants derivable", "Retain official prompt_json", "No"],
  ["Official", "Builder transform vs official", "Question exact 12,330/12,331", "One malformed source exception", "Version transform", "No"],
  ["Official", "Exact QA fingerprint", "Not emitted", "sha256(question + NUL + answer)", "Compute and match", "No"],
  ["Official", "case_id / member / row index", "No", "Only after official match", "Keep case mapper", "No"],
  ["Official", "Split", "Yes in DatasetDict", "—", "Official split authoritative", "No"],
  ["Official", "Duplicate QA ambiguity", "Not handled", "Multiplicity from official index", "Keep ambiguity accounting", "No"],
  ["PACT downstream", "Target file/resource mapping", "Insufficient after path loss", "Reliable with sidecar", "Join stable path ID", "No, with sidecar"],
  ["PACT downstream", "File-level Interaction Graph", "Partial", "Merge+parents+path+block IDs", "Build nodes/edges", "No"],
  ["PACT downstream", "History / co-change linkage", "Merge topology present", "Yes with full path", "Keep history layer", "No"],
  ["PACT downstream", "Exact full file path retained", "No in final artifacts", "Exists at git status parse", "Required sidecar", "No, with sidecar"],
  ["PACT downstream", "AST / function / test attachment", "Full raw and final files", "Yes with language and path", "Keep analyzers", "No"],
  ["PACT downstream", "Conflict ground truth", "File-level yes; block may skip", "Yes with extraction status", "Verify/account failures", "No"],
];

const areas = ["All", "Git provenance", "Conflict", "Official", "PACT downstream"];

export default function MergeBenchBuilderPilot() {
  const theme = useHostTheme();
  const [area, setArea] = useState("All");
  const visible = area === "All" ? matrix : matrix.filter((row) => row[0] === area);
  return (
    <div style={{ background: theme.bg.editor, color: theme.text.primary, minHeight: "100vh", padding: 24, fontFamily: "system-ui" }}>
      <Row style={{ alignItems: "flex-start", justifyContent: "space-between", gap: 24 }}>
        <div style={{ maxWidth: 760 }}>
          <H1>Merge-Bench-Builder compatibility pilot</H1>
          <Text style={{ color: theme.text.secondary }}>Timeboxed run · 10 Sep 2026 · upstream commit 75efa749</Text>
        </div>
        <div style={{ background: theme.fill.tertiary, border: `1px solid ${theme.stroke.secondary}`, borderRadius: 8, padding: 16, minWidth: 270 }}>
          <Text style={{ color: theme.text.secondary }}>Decision</Text>
          <div style={{ fontSize: 22, fontWeight: 700, color: theme.accent.primary, marginTop: 4 }}>USE BUILDER AS RAW LAYER</div>
          <Text style={{ color: theme.text.secondary, marginTop: 6 }}>Condition: Linux runtime + provenance sidecar + PACT verification wrapper.</Text>
        </div>
      </Row>

      <div style={{ display: "grid", gridTemplateColumns: "repeat(4, minmax(140px, 1fr))", gap: 12, margin: "24px 0" }}>
        <Stat label="Python merge candidates" value="15" />
        <Stat label="Conflicting merges" value="2" />
        <Stat label="Extracted QA records" value="1" />
        <Stat label="Pilot exact matches" value="0 / 1" tone="warning" />
      </div>

      <div style={{ display: "grid", gridTemplateColumns: "1.2fr 1fr", gap: 24, marginBottom: 28 }}>
        <section>
          <H2>What the run proved</H2>
          <ul style={{ lineHeight: 1.65, paddingLeft: 20 }}>
            <li>Flask replay found real conflicts and retained conflicted and final full files.</li>
            <li>Block extraction produced one pair; one block was skipped because before-context did not survive in the final file.</li>
            <li>Current Builder rebuilds the official question exactly for 12,330 of 12,331 official rows.</li>
            <li>PACT Flask also matched 0/15, but all 15 PACT answers were full resolved files; Builder emits the official-style resolved snippet. Builder semantics are therefore better aligned.</li>
          </ul>
        </section>
        <section style={{ borderLeft: `1px solid ${theme.stroke.secondary}`, paddingLeft: 24 }}>
          <H2>Observed constraints</H2>
          <Text style={{ color: theme.text.secondary, lineHeight: 1.6 }}>Unmodified Windows execution failed on nested-process pickling. Java then failed on long checkout paths. The successful Flask run used two tiny cross-platform fixes; metrics was skipped when it attempted a 14B tokenizer download.</Text>
          <div style={{ marginTop: 12 }}><Pill tone="warning">Run Builder on Linux</Pill></div>
        </section>
      </div>

      <H2>PACT compatibility matrix</H2>
      <Row style={{ gap: 8, flexWrap: "wrap", marginBottom: 12 }}>
        {areas.map((value) => (
          <button key={value} onClick={() => setArea(value)} style={{ background: value === area ? theme.accent.control : theme.fill.tertiary, color: value === area ? theme.text.onAccent : theme.text.primary, border: `1px solid ${theme.stroke.secondary}`, borderRadius: 6, padding: "5px 10px", cursor: "pointer" }}>{value}</button>
        ))}
      </Row>
      <div style={{ overflowX: "auto", border: `1px solid ${theme.stroke.secondary}`, borderRadius: 8 }}>
        <table style={{ width: "100%", borderCollapse: "collapse", fontSize: 12 }}>
          <thead style={{ background: theme.fill.tertiary }}><tr>{["Area", "Field / signal", "Builder có sẵn?", "Có thể derive?", "PACT phải bổ sung", "Blocking?"].map((heading) => <th key={heading} style={{ textAlign: "left", padding: 9, borderBottom: `1px solid ${theme.stroke.secondary}` }}>{heading}</th>)}</tr></thead>
          <tbody>{visible.map((row) => <tr key={`${row[0]}-${row[1]}`}>{row.map((cell, index) => <td key={index} style={{ padding: 9, fontWeight: index === 1 ? 600 : 400, color: index === 0 ? theme.text.secondary : theme.text.primary, borderBottom: `1px solid ${theme.stroke.tertiary}`, whiteSpace: index === 0 ? "nowrap" : "normal" }}>{cell}</td>)}</tr>)}</tbody>
        </table>
      </div>

      <div style={{ display: "grid", gridTemplateColumns: "1fr 1fr", gap: 24, marginTop: 28 }}>
        <section>
          <H2>Required sidecar</H2>
          <pre style={{ background: theme.fill.tertiary, color: theme.text.primary, padding: 14, borderRadius: 8, overflowX: "auto", fontSize: 12 }}>{["repository", "merge_commit", "conflict_artifact_id", "original_file_path", "conflict_block_id", "replay_exit_code", "block_start_line / block_end_line", "content hashes"].join("\n")}</pre>
        </section>
        <section>
          <H2>Minimal integration</H2>
          <ol style={{ lineHeight: 1.65, paddingLeft: 20 }}>
            <li>Run pinned Builder on Linux against a fixed repository snapshot.</li>
            <li>Emit the sidecar where git status still exposes full paths.</li>
            <li>Retain raw/final files and record every skipped block.</li>
            <li>Let PACT own selection, verification, mapping, history, AST/tests, and graph construction.</li>
          </ol>
        </section>
      </div>
      <Text style={{ color: theme.text.tertiary, marginTop: 24 }}>Source: local Builder pilot and PACT official_cases.parquet · exact matching is sha256(question + NUL + answer), without fuzzy matching.</Text>
    </div>
  );
}
