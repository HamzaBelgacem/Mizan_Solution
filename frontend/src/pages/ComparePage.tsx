import { api, Comparison } from "../api";
import { ForestChart, ForestRow } from "../charts";
import { useApp } from "../context";
import { fmtDelta, fmtMetric, fmtPct, isLowerBetter, isRatio, metricName, runTitle } from "../format";
import { navigate, useFetch } from "../hooks";
import { ChartCard, EmptyState, ErrorNote, Icon, VerdictBadge } from "../ui";

function forestRows(c: Comparison, gate: Record<string, { max_drop: number | null }> | undefined): ForestRow[] {
  const ruleFor = (metric: string) => c.rules.find((r) => r.kind === "relative" && r.metric === metric);
  return c.metrics
    .filter((m) => isRatio(m.metric) && !isLowerBetter(m.metric) && m.ci_low !== null && m.ci_high !== null)
    .map((m) => ({
      key: m.metric,
      label: metricName(m.metric),
      delta: m.delta,
      lo: m.ci_low as number,
      hi: m.ci_high as number,
      tolerance: gate?.[m.metric]?.max_drop ?? undefined,
      verdict: ruleFor(m.metric)?.verdict,
    }));
}

export function ComparePage({ head, base, suiteParam }: { head: string; base: string; suiteParam?: string }) {
  const { suite, config, refreshKey } = useApp();
  const runs = useFetch(() => api.runs(suiteParam ?? suite), [suiteParam ?? suite, refreshKey]);
  const cmp = useFetch(() => api.compare(head, base, suiteParam ?? suite), [head, base, suiteParam, suite, refreshKey]);

  const go = (nextHead: string, nextBase: string) =>
    navigate(`/compare?head=${encodeURIComponent(nextHead)}&base=${encodeURIComponent(nextBase)}`);

  const controls = (
    <div className="toolbar">
      <label className="field">Run
        <select className="select" value={head} onChange={(e) => go(e.target.value, base)}>
          <option value="latest">Latest run</option>
          {(runs.data ?? []).map((r) => <option key={r.id} value={r.id}>{runTitle(r)}</option>)}
        </select>
      </label>
      <label className="field">compared with
        <select className="select" value={base} onChange={(e) => go(head, e.target.value)}>
          <option value="baseline">Baseline</option>
          <option value="none">No baseline (absolute rules only)</option>
          {(runs.data ?? []).map((r) => <option key={r.id} value={r.id}>{runTitle(r)}</option>)}
        </select>
      </label>
    </div>
  );

  if (cmp.error && !cmp.data) {
    return (
      <div className="stack">
        {controls}
        <EmptyState title="Nothing to compare yet">
          {cmp.error}
        </EmptyState>
      </div>
    );
  }
  const data = cmp.data;
  if (!data) return <div className="stack">{controls}<p className="muted">Loading comparison</p></div>;

  const c = data.comparison;
  const suiteCfg = config?.suites.find((s) => s.name === c.suite);
  const rows = forestRows(c, suiteCfg?.gate.relative);
  const failed = c.rules.filter((r) => r.verdict === "fail").length;
  const warned = c.rules.filter((r) => r.verdict === "warn").length;
  const headline =
    failed || warned
      ? `${failed} of ${c.rules.length} rules failed${warned ? `, ${warned} warning${warned > 1 ? "s" : ""}` : ""}`
      : `All ${c.rules.length} rules passed`;

  return (
    <div className="stack">
      <div className="page-head" style={{ marginBottom: 0 }}>
        <div>
          <h1 className="page-title">Gate result</h1>
          <p className="page-sub">
            <a className="link" href={`#/runs/${encodeURIComponent(data.head.id)}`}>{runTitle(data.head)}</a>
            {" against "}
            {data.base ? <a className="link" href={`#/runs/${encodeURIComponent(data.base.id)}`}>{runTitle(data.base)}</a> : "no baseline"}
          </p>
        </div>
      </div>
      {controls}

      <section className="card verdict-card" aria-label="Gate verdict">
        <VerdictBadge verdict={c.verdict} large />
        <div className="verdict-text">
          <div className="verdict-title">{headline}</div>
          <p className="muted">
            A rule fails only when a regression is beyond its tolerance and unlikely to be noise. Budgets and critical cases
            fail immediately.
          </p>
        </div>
      </section>
      {cmp.error ? <ErrorNote message={cmp.error} /> : null}
      {c.notes.map((n) => <p key={n} className="muted"><Icon name="warn" size={14} /> {n}</p>)}

      {rows.length ? (
        <ChartCard
          title="Change from baseline"
          subtitle="Quality metrics on one shared axis. The tick marks the tolerance; a rule fails when the whole interval lies beyond it."
          chart={<ForestChart rows={rows} ariaLabel="Change from baseline with 95% intervals" />}
          table={
            <table className="tbl">
              <thead><tr><th>Metric</th><th className="r">Change</th><th className="r">Interval low</th><th className="r">Interval high</th><th className="r">Tolerance</th></tr></thead>
              <tbody>
                {rows.map((r) => (
                  <tr key={r.key}>
                    <td>{r.label}</td>
                    <td className="r">{fmtDelta(r.key, r.delta)}</td>
                    <td className="r">{fmtDelta(r.key, r.lo)}</td>
                    <td className="r">{fmtDelta(r.key, r.hi)}</td>
                    <td className="r">{r.tolerance !== undefined ? `−${(r.tolerance * 100).toFixed(1)} pts` : "–"}</td>
                  </tr>
                ))}
              </tbody>
            </table>
          }
        />
      ) : null}

      <section className="card">
        <div className="card-head"><h3 className="card-title">Rules</h3></div>
        <div className="table-scroll">
          <table className="tbl">
            <thead><tr><th>Result</th><th>Rule</th><th>Detail</th></tr></thead>
            <tbody>
              {c.rules.map((r, i) => (
                <tr key={i}>
                  <td><VerdictBadge verdict={r.verdict} /></td>
                  <td className="wrap">{r.description}</td>
                  <td className="wrap muted">{r.detail}</td>
                </tr>
              ))}
              {c.rules.length === 0 ? <tr><td colSpan={3} className="muted">No gate rules are configured for this suite.</td></tr> : null}
            </tbody>
          </table>
        </div>
      </section>

      <section className="card">
        <div className="card-head"><h3 className="card-title">All metrics</h3></div>
        <div className="table-scroll">
          <table className="tbl">
            <thead><tr><th>Metric</th><th className="r">Baseline</th><th className="r">This run</th><th className="r">Change</th><th className="r">95% interval of change</th></tr></thead>
            <tbody>
              {c.metrics.map((m) => (
                <tr key={m.metric}>
                  <td>{metricName(m.metric)}</td>
                  <td className="r">{fmtMetric(m.metric, m.base)}</td>
                  <td className="r">{fmtMetric(m.metric, m.head)}</td>
                  <td className="r">{fmtDelta(m.metric, m.delta)}</td>
                  <td className="r muted">{m.ci_low !== null && m.ci_high !== null ? `${fmtDelta(m.metric, m.ci_low)} to ${fmtDelta(m.metric, m.ci_high)}` : "n/a"}</td>
                </tr>
              ))}
              {c.metrics.length === 0 ? <tr><td colSpan={5} className="muted">No baseline, so there is nothing to compare.</td></tr> : null}
            </tbody>
          </table>
        </div>
      </section>

      {c.regressions.length ? (
        <section className="card">
          <div className="card-head"><h3 className="card-title">Worst regressions</h3><p className="card-sub">Cases whose task success dropped the most</p></div>
          <div className="table-scroll">
            <table className="tbl">
              <thead><tr><th>Case</th><th>Groups</th><th className="r">Baseline</th><th className="r">This run</th></tr></thead>
              <tbody>
                {c.regressions.map((d) => (
                  <tr key={d.case_id} className="click" onClick={() => navigate(`/runs/${encodeURIComponent(c.head_id)}?case=${encodeURIComponent(d.case_id)}`)}>
                    <td><a className="link mono" href={`#/runs/${encodeURIComponent(c.head_id)}?case=${encodeURIComponent(d.case_id)}`} onClick={(e) => e.stopPropagation()}>{d.case_id}</a></td>
                    <td><span className="chips">{d.tags.map((t) => <span className="chip" key={t}>{t}</span>)}</span></td>
                    <td className="r">{fmtPct(d.base, 0)}</td>
                    <td className="r">{fmtPct(d.head, 0)}</td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        </section>
      ) : null}
    </div>
  );
}
