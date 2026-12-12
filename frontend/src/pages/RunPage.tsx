import { useEffect, useMemo, useState } from "react";
import { api, CaseResult } from "../api";
import { CaseDrawer } from "../CaseDrawer";
import { HBarChart } from "../charts";
import { useApp } from "../context";
import { fmtMetric, fmtPct, fmtTime, isRatio, metricName, paramsLabel, runTitle } from "../format";
import { useFetch } from "../hooks";
import { ChartCard, ErrorNote, Icon, PassDot, Segmented, StatTile } from "../ui";

const humanize = (s: string) => s.replace(/_/g, " ");

export function RunPage({ id, openCase }: { id: string; openCase?: string }) {
  const { config, refreshKey, bump } = useApp();
  const readOnly = config?.read_only ?? false;
  const run = useFetch(() => api.run(id), [id, refreshKey]);
  const [status, setStatus] = useState<"all" | "failing">("all");
  const [group, setGroup] = useState("all");
  const [query, setQuery] = useState("");
  const [limit, setLimit] = useState(25);
  const [selected, setSelected] = useState<CaseResult | null>(null);
  const [actionError, setActionError] = useState<string | null>(null);

  useEffect(() => {
    if (!openCase || !run.data) return;
    const c = run.data.cases.find((x) => x.case_id === openCase);
    if (c) setSelected(c);
  }, [openCase, run.data]);

  const cases = run.data?.cases ?? [];
  const groups = useMemo(() => [...new Set(cases.map((c) => c.tags[0] ?? "untagged"))], [cases]);
  useEffect(() => setLimit(25), [status, group, query]);
  const filtered = useMemo(
    () =>
      cases.filter((c) => {
        if (status === "failing" && (c.metrics.task_success ?? 1) >= 1) return false;
        if (group !== "all" && (c.tags[0] ?? "untagged") !== group) return false;
        const q = query.trim().toLowerCase();
        return !q || c.case_id.toLowerCase().includes(q) || c.input.toLowerCase().includes(q);
      }),
    [cases, status, group, query],
  );

  if (run.error) return <ErrorNote message={run.error} />;
  const r = run.data;
  if (!r) return <p className="muted">Loading run</p>;

  const m = r.summary.metrics;
  const scorerRows = Object.keys(m)
    .filter((k) => isRatio(k))
    .map((k) => ({ key: k, label: metricName(k), value: m[k], detail: `Mean over ${r.summary.n_cases} cases` }));
  const groupRows = groups.map((g) => {
    const inGroup = cases.filter((c) => (c.tags[0] ?? "untagged") === g);
    const value = inGroup.reduce((s, c) => s + (c.metrics.task_success ?? 0), 0) / (inGroup.length || 1);
    return { key: g, label: humanize(g), value, detail: `${inGroup.length} cases` };
  });
  const failing = cases.filter((c) => (c.metrics.task_success ?? 1) < 1).length;

  const setBaseline = () => api.setBaseline(r.id).then(bump).catch((e: Error) => setActionError(e.message));

  return (
    <div className="stack">
      <div>
        <a className="crumb" href="#/">Runs</a>
        <div className="page-head" style={{ marginTop: 4 }}>
          <div>
            <h1 className="page-title">
              {runTitle(r)} {r.is_baseline ? <span className="chip chip-accent"><Icon name="pin" size={11} />&nbsp;baseline</span> : null}
            </h1>
            <p className="page-sub mono">{r.id}</p>
          </div>
          <div className="spacer" />
          {!r.is_baseline && !readOnly ? <button className="btn" onClick={setBaseline}><Icon name="pin" size={14} /> Set as baseline</button> : null}
          <a className="btn btn-primary" href={`#/compare?head=${encodeURIComponent(r.id)}&base=baseline`}>Compare with baseline <Icon name="arrow" size={14} /></a>
        </div>
        <dl className="kv" style={{ marginTop: 4 }}>
          <dt>Started</dt><dd>{fmtTime(r.created_at)}</dd>
          <dt>Parameters</dt><dd className="mono">{paramsLabel(r.params)}</dd>
          <dt>Dataset</dt><dd className="mono">{r.dataset_hash}</dd>
          {r.git_sha ? <><dt>Commit</dt><dd className="mono">{r.git_sha}</dd></> : null}
        </dl>
      </div>
      {actionError ? <ErrorNote message={actionError} /> : null}
      {r.summary.aborted ? <ErrorNote message={r.summary.abort_reason ?? "Run aborted"} /> : null}

      <div className="grid grid-tiles">
        <StatTile label="Task success" value={fmtPct(m.task_success ?? 0)} sub={`${failing} of ${r.summary.n_cases} cases had a failing attempt`} />
        <StatTile label="Cost per task" value={fmtMetric("cost_per_task_usd", m.cost_per_task_usd ?? 0)} sub={`${Math.round(m.tokens_per_task ?? 0).toLocaleString()} tokens per task`} />
        <StatTile label="p95 latency" value={fmtMetric("p95_latency_s", m.p95_latency_s ?? 0)} sub={`p50 ${fmtMetric("p50_latency_s", m.p50_latency_s ?? 0)}`} />
        <StatTile label="Attempts" value={r.summary.n_attempts.toLocaleString()} sub={`${r.summary.n_cases} cases x ${r.repeats} repeats, ${r.summary.n_errors} errors`} />
      </div>

      <div className="grid grid-2">
        <ChartCard
          title="Score by scorer"
          subtitle="Mean score across cases; 100% means every attempt passed that check"
          chart={<HBarChart rows={scorerRows} format={(v) => fmtPct(v)} ariaLabel="Score by scorer" />}
          table={<SimpleTable rows={scorerRows} col="Scorer" />}
        />
        <ChartCard
          title="Success by case group"
          subtitle="Share of attempts where every scorer passed"
          chart={<HBarChart rows={groupRows} format={(v) => fmtPct(v)} ariaLabel="Task success by case group" />}
          table={<SimpleTable rows={groupRows} col="Group" />}
        />
      </div>

      <section className="card">
        <div className="card-head"><h3 className="card-title">Cases</h3></div>
        <div className="toolbar">
          <Segmented
            label="Status filter"
            value={status}
            onChange={setStatus}
            options={[{ value: "all", label: `All (${cases.length})` }, { value: "failing", label: `Failing (${failing})` }]}
          />
          <select className="select" value={group} onChange={(e) => setGroup(e.target.value)} aria-label="Group filter">
            <option value="all">All groups</option>
            {groups.map((g) => <option key={g} value={g}>{humanize(g)}</option>)}
          </select>
          <input className="input" type="search" placeholder="Search cases" value={query} onChange={(e) => setQuery(e.target.value)} aria-label="Search cases" style={{ minWidth: 200 }} />
        </div>
        <div className="table-scroll">
          <table className="tbl">
            <thead><tr><th>Case</th><th>Attempts</th><th className="r">Success</th><th>Failing checks</th><th className="r">Cost</th><th className="r">Latency</th></tr></thead>
            <tbody>
              {filtered.slice(0, limit).map((c) => {
                const failed = [...new Set(c.attempts.flatMap((a) => a.scores.filter((s) => !s.passed).map((s) => s.scorer)))];
                return (
                  <tr key={c.case_id} className="click" tabIndex={0} onClick={() => setSelected(c)} onKeyDown={(e) => e.key === "Enter" && setSelected(c)}>
                    <td>
                      <span className="mono">{c.case_id}</span>
                      {c.critical ? <> <span className="chip chip-accent">critical</span></> : null}
                      <div className="muted" style={{ maxWidth: 380, overflow: "hidden", textOverflow: "ellipsis", whiteSpace: "nowrap" }}>{c.input}</div>
                    </td>
                    <td style={{ whiteSpace: "nowrap" }}>{c.attempts.map((a) => <PassDot key={a.repeat} passed={a.passed} />)}</td>
                    <td className="r">{fmtPct(c.metrics.task_success ?? 0, 0)}</td>
                    <td>{failed.length ? <span className="chips">{failed.map((f) => <span className="chip" key={f}>{f}</span>)}</span> : <span className="muted">–</span>}</td>
                    <td className="r">{fmtMetric("cost_per_task_usd", c.metrics.cost_per_task_usd ?? 0)}</td>
                    <td className="r">{fmtMetric("latency_s", c.metrics.latency_s ?? 0)}</td>
                  </tr>
                );
              })}
              {filtered.length === 0 ? <tr><td colSpan={6} className="muted">No cases match these filters.</td></tr> : null}
            </tbody>
          </table>
        </div>
        {filtered.length > limit ? (
          <div style={{ display: "flex", justifyContent: "center", alignItems: "center", gap: 12, marginTop: 12 }}>
            <span className="muted">Showing {limit} of {filtered.length}</span>
            <button className="btn btn-sm" onClick={() => setLimit(limit + 25)}>Show 25 more</button>
          </div>
        ) : null}
      </section>
      {selected ? <CaseDrawer c={selected} onClose={() => setSelected(null)} /> : null}
    </div>
  );
}

function SimpleTable({ rows, col }: { rows: { key: string; label: string; value: number; detail?: string }[]; col: string }) {
  return (
    <table className="tbl">
      <thead><tr><th>{col}</th><th className="r">Score</th><th>Note</th></tr></thead>
      <tbody>
        {rows.map((r) => (
          <tr key={r.key}><td>{r.label}</td><td className="r">{fmtPct(r.value)}</td><td className="muted">{r.detail}</td></tr>
        ))}
      </tbody>
    </table>
  );
}
