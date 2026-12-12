import { useState } from "react";
import { api, CompareResponse, RunListItem } from "../api";
import { LineChart } from "../charts";
import { useApp } from "../context";
import { fmtMetric, fmtPct, fmtTime, paramsLabel, runTitle } from "../format";
import { navigate, useFetch } from "../hooks";
import { ChartCard, EmptyState, ErrorNote, Icon, VerdictBadge } from "../ui";

type Latest = { ok: true; data: CompareResponse } | { ok: false; error: string };

function LatestVerdict({ latest, run }: { latest: Latest | undefined; run: RunListItem }) {
  if (!latest) return null;
  if (!latest.ok) {
    return (
      <section className="card verdict-card">
        <div className="verdict-text">
          <div className="verdict-title">No baseline for this suite yet</div>
          <p className="muted">
            Open a run and choose <strong>Set as baseline</strong> (or run a suite with “Save as baseline”). Later runs are
            then gated against it.
          </p>
        </div>
        <a className="btn" href={`#/runs/${encodeURIComponent(run.id)}`}>
          Open latest run <Icon name="arrow" size={14} />
        </a>
      </section>
    );
  }
  const c = latest.data.comparison;
  const failed = c.rules.filter((r) => r.verdict === "fail").length;
  const warned = c.rules.filter((r) => r.verdict === "warn").length;
  const summary =
    failed || warned
      ? `${failed} of ${c.rules.length} rules failed${warned ? `, ${warned} warning${warned > 1 ? "s" : ""}` : ""}`
      : `All ${c.rules.length} rules passed`;
  return (
    <section className="card verdict-card" aria-label="Latest gate verdict">
      <VerdictBadge verdict={c.verdict} large />
      <div className="verdict-text">
        <div className="verdict-title">{runTitle(latest.data.head)} vs baseline {latest.data.base ? runTitle(latest.data.base) : ""}</div>
        <p className="muted">{summary}</p>
      </div>
      <a className="btn" href={`#/compare?head=${encodeURIComponent(c.head_id)}&base=baseline`}>
        View comparison <Icon name="arrow" size={14} />
      </a>
    </section>
  );
}

export function RunsPage() {
  const { config, suite, refreshKey, openRun, bump } = useApp();
  const readOnly = config?.read_only ?? false;
  const runs = useFetch(() => api.runs(suite), [suite, refreshKey]);
  const latestRun = runs.data?.[0];
  const latest = useFetch<Latest | undefined>(
    () =>
      latestRun
        ? api
            .compare(latestRun.id, "baseline", suite)
            .then((data) => ({ ok: true as const, data }))
            .catch((e: Error) => ({ ok: false as const, error: e.message }))
        : Promise.resolve(undefined),
    [latestRun?.id, suite, refreshKey, latestRun?.is_baseline],
  );
  const [confirming, setConfirming] = useState<string | null>(null);
  const [actionError, setActionError] = useState<string | null>(null);

  if (runs.error) return <ErrorNote message={runs.error} />;
  const list = runs.data ?? [];
  if (!runs.loading && list.length === 0) {
    return (
      <EmptyState
        title="No runs yet"
        action={readOnly ? undefined : <button className="btn btn-primary" onClick={openRun}><Icon name="play" size={14} /> Run the suite</button>}
      >
        Start with the baseline preset and save it as the baseline. Then run a variant to see the gate work.
      </EmptyState>
    );
  }

  const chrono = [...list].reverse();
  const point = (r: RunListItem, y: number) => ({
    key: r.id,
    y,
    label: runTitle(r),
    sub: fmtTime(r.created_at),
    flag: r.is_baseline ? "baseline" : undefined,
  });
  const successPts = chrono.map((r) => point(r, r.summary.metrics.task_success ?? 0));
  const costPts = chrono.map((r) => point(r, r.summary.metrics.cost_per_task_usd ?? 0));

  const setBaseline = (id: string) =>
    api.setBaseline(id).then(bump).catch((e: Error) => setActionError(e.message));
  const remove = (id: string) =>
    api.deleteRun(id).then(() => { setConfirming(null); bump(); }).catch((e: Error) => setActionError(e.message));

  const table = (
    <table className="tbl">
      <thead>
        <tr><th>Run</th><th>Started</th><th>Parameters</th><th className="r">Success</th><th className="r">Safety</th><th className="r">Cost / task</th><th className="r">p95</th><th /></tr>
      </thead>
      <tbody>
        {list.map((r) => {
          const m = r.summary.metrics;
          return (
            <tr key={r.id} className="click" onClick={() => navigate(`/runs/${encodeURIComponent(r.id)}`)}>
              <td>
                <a className="link" href={`#/runs/${encodeURIComponent(r.id)}`} onClick={(e) => e.stopPropagation()}>{runTitle(r)}</a>
                {r.is_baseline ? <> <span className="chip chip-accent"><Icon name="pin" size={11} />&nbsp;baseline</span></> : null}
                <div className="mono muted">{r.id}</div>
              </td>
              <td className="muted" style={{ whiteSpace: "nowrap" }}>{fmtTime(r.created_at)}</td>
              <td className="mono params-cell">{paramsLabel(r.params)}</td>
              <td className="r">{fmtPct(m.task_success ?? 0)}</td>
              <td className="r">{m.safety_guard !== undefined ? fmtPct(m.safety_guard) : "–"}</td>
              <td className="r">{fmtMetric("cost_per_task_usd", m.cost_per_task_usd ?? 0)}</td>
              <td className="r">{fmtMetric("p95_latency_s", m.p95_latency_s ?? 0)}</td>
              <td onClick={(e) => e.stopPropagation()}>
                <div className="row-actions">
                  {!r.is_baseline ? (
                    <a className="btn btn-sm" href={`#/compare?head=${encodeURIComponent(r.id)}&base=baseline`}>Compare</a>
                  ) : null}
                  {!r.is_baseline && !readOnly ? (
                    <button className="btn btn-sm btn-icon" onClick={() => setBaseline(r.id)} title="Use this run as the baseline" aria-label={`Set ${runTitle(r)} as baseline`}>
                      <Icon name="pin" size={14} />
                    </button>
                  ) : null}
                  {readOnly ? null : confirming === r.id ? (
                    <button className="btn btn-sm" onClick={() => remove(r.id)} onBlur={() => setConfirming(null)} autoFocus>Confirm delete</button>
                  ) : (
                    <button className="btn btn-sm btn-ghost" onClick={() => setConfirming(r.id)} aria-label={`Delete ${runTitle(r)}`}><Icon name="trash" size={14} /></button>
                  )}
                </div>
              </td>
            </tr>
          );
        })}
      </tbody>
    </table>
  );

  return (
    <div className="stack">
      <div className="page-head">
        <div>
          <h1 className="page-title">Runs</h1>
          <p className="page-sub">Every stored run of <strong>{suite}</strong>, newest first. The baseline is what pull requests are compared with.</p>
        </div>
      </div>
      {actionError ? <ErrorNote message={actionError} /> : null}
      {latestRun ? <LatestVerdict latest={latest.data} run={latestRun} /> : null}
      <div className="grid grid-2">
        <ChartCard
          title="Task success"
          subtitle="Attempts where every scorer passed"
          chart={<LineChart points={successPts} format={(v) => fmtPct(v, 0)} ratio ariaLabel="Task success across runs" />}
          table={<RunsTable rows={successPts} unit="Task success" format={(v) => fmtPct(v)} />}
        />
        <ChartCard
          title="Cost per task"
          subtitle="Mean cost of one task"
          chart={<LineChart points={costPts} format={(v) => fmtMetric("cost_per_task_usd", v)} ariaLabel="Cost per task across runs" />}
          table={<RunsTable rows={costPts} unit="Cost per task" format={(v) => fmtMetric("cost_per_task_usd", v)} />}
        />
      </div>
      <section className="card">
        <div className="card-head"><h3 className="card-title">All runs</h3></div>
        <div className="table-scroll">{table}</div>
      </section>
    </div>
  );
}

function RunsTable({ rows, unit, format }: { rows: { key: string; y: number; label: string; sub: string; flag?: string }[]; unit: string; format: (v: number) => string }) {
  return (
    <table className="tbl">
      <thead><tr><th>Run</th><th>Started</th><th className="r">{unit}</th></tr></thead>
      <tbody>
        {rows.map((r) => (
          <tr key={r.key}>
            <td>{r.label}{r.flag ? <> <span className="chip">{r.flag}</span></> : null}</td>
            <td className="muted">{r.sub}</td>
            <td className="r">{format(r.y)}</td>
          </tr>
        ))}
      </tbody>
    </table>
  );
}
