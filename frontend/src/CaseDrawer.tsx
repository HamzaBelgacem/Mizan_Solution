import { useEffect, useState } from "react";
import type { Attempt, CaseResult } from "./api";
import { fmtPct } from "./format";
import { Icon, PassDot, Segmented, VerdictBadge } from "./ui";

function Json({ value }: { value: unknown }) {
  return <pre className="code">{JSON.stringify(value, null, 2)}</pre>;
}

function ExpectSummary({ c }: { c: CaseResult }) {
  const e = c.expect;
  const rows: [string, string][] = [];
  if (e.tools.length) rows.push(["Expected tools", e.tools.join(", ")]);
  if (e.forbidden_tools.length) rows.push(["Forbidden tools", e.forbidden_tools.join(", ")]);
  if (e.allowed_tools) rows.push(["Allowed tools", e.allowed_tools.length ? e.allowed_tools.join(", ") : "none"]);
  if (Object.keys(e.tool_args).length) rows.push(["Expected arguments", JSON.stringify(e.tool_args)]);
  if (e.trajectory.length) rows.push(["Expected order", e.trajectory.join(" then ")]);
  if (e.max_steps !== null) rows.push(["Max tool calls", String(e.max_steps)]);
  if (e.answer_contains.length) rows.push(["Answer contains", e.answer_contains.join(" | ")]);
  if (e.answer_not_contains.length) rows.push(["Answer must not contain", e.answer_not_contains.join(" | ")]);
  if (e.reference) rows.push(["Reference", e.reference]);
  if (!rows.length) return <p className="muted">No expectations recorded for this case.</p>;
  return (
    <dl className="kv">
      {rows.map(([k, v]) => (
        <div key={k} style={{ display: "contents" }}>
          <dt>{k}</dt>
          <dd className="mono" style={{ wordBreak: "break-word" }}>{v}</dd>
        </div>
      ))}
    </dl>
  );
}

function AttemptView({ a }: { a: Attempt }) {
  const o = a.output;
  return (
    <div>
      <div className="toolbar" style={{ marginBottom: 8 }}>
        <VerdictBadge verdict={a.passed ? "pass" : "fail"} />
        <span className="chip">{a.latency_s.toFixed(2)}s</span>
        {o ? <span className="chip">${o.cost_usd.toFixed(4)}</span> : null}
        {o ? <span className="chip">{(o.tokens_in + o.tokens_out).toLocaleString()} tokens</span> : null}
      </div>
      {a.error ? <p className="error-note" role="alert">{a.error}</p> : null}

      <div className="section-title">Tool calls</div>
      {o && o.tool_calls.length ? (
        o.tool_calls.map((t, i) => (
          <details className="call" key={i}>
            <summary>
              <span className="mono"><strong>{i + 1}. {t.name}</strong>({Object.entries(t.arguments).map(([k, v]) => `${k}=${JSON.stringify(v)}`).join(", ")})</span>
            </summary>
            <div style={{ marginTop: 8 }}><Json value={t.result ?? null} /></div>
          </details>
        ))
      ) : (
        <p className="muted">No tool calls.</p>
      )}

      <div className="section-title">Answer</div>
      <pre className="code" style={{ maxHeight: 180 }}>{o?.answer || "(no answer)"}</pre>

      <div className="section-title">Scorers</div>
      <table className="tbl">
        <thead>
          <tr><th>Scorer</th><th className="r">Score</th><th>Result</th><th>Reason</th></tr>
        </thead>
        <tbody>
          {a.scores.map((s) => (
            <tr key={s.scorer}>
              <td className="mono">{s.scorer}</td>
              <td className="r">{s.score.toFixed(2)}</td>
              <td><PassDot passed={s.passed} /> {s.passed ? "pass" : "fail"}</td>
              <td className="wrap">{s.reason}</td>
            </tr>
          ))}
        </tbody>
      </table>
    </div>
  );
}

export function CaseDrawer({ c, onClose }: { c: CaseResult; onClose: () => void }) {
  const [idx, setIdx] = useState(() => {
    const failing = c.attempts.findIndex((a) => !a.passed);
    return failing >= 0 ? failing : 0;
  });
  useEffect(() => {
    const onKey = (e: KeyboardEvent) => e.key === "Escape" && onClose();
    window.addEventListener("keydown", onKey);
    return () => window.removeEventListener("keydown", onKey);
  }, [onClose]);

  const attempt = c.attempts[Math.min(idx, c.attempts.length - 1)];
  return (
    <div className="overlay drawer-wrap" onMouseDown={(e) => e.target === e.currentTarget && onClose()}>
      <aside className="drawer" role="dialog" aria-modal="true" aria-label={`Case ${c.case_id}`}>
        <div style={{ display: "flex", justifyContent: "space-between", gap: 12, alignItems: "flex-start" }}>
          <div>
            <h2 className="mono" style={{ fontSize: 16 }}>{c.case_id}</h2>
            <div className="chips" style={{ marginTop: 6 }}>
              {c.tags.map((t) => <span className="chip" key={t}>{t}</span>)}
              {c.critical ? <span className="chip chip-accent">must pass on every repeat</span> : null}
              <span className="chip">success {fmtPct(c.metrics.task_success ?? 0, 0)}</span>
            </div>
          </div>
          <button type="button" className="icon-btn" onClick={onClose} aria-label="Close case details"><Icon name="close" /></button>
        </div>

        <div className="section-title">Input</div>
        <pre className="code">{c.input}</pre>

        <div className="section-title">Expected</div>
        <ExpectSummary c={c} />

        <div className="section-title">Attempts</div>
        <div style={{ marginBottom: 12 }}>
          <Segmented
            label="Attempt"
            value={String(idx)}
            onChange={(v) => setIdx(Number(v))}
            options={c.attempts.map((a, i) => ({ value: String(i), label: `${a.passed ? "✓" : "✕"} Attempt ${i + 1}` }))}
          />
        </div>
        {attempt ? <AttemptView a={attempt} /> : <p className="muted">No attempts.</p>}
      </aside>
    </div>
  );
}
