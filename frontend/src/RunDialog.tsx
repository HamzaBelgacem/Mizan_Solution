import { FormEvent, useEffect, useRef, useState } from "react";
import { api, JobStatus } from "./api";
import { navigate } from "./hooks";
import { useApp } from "./context";
import { paramsLabel } from "./format";
import { ErrorNote, Icon } from "./ui";

function parseParams(text: string): Record<string, unknown> {
  const out: Record<string, unknown> = {};
  for (const part of text.split(/[,\n]/)) {
    const p = part.trim();
    if (!p) continue;
    const i = p.indexOf("=");
    if (i < 1) throw new Error(`"${p}" should look like key=value`);
    const key = p.slice(0, i).trim();
    const raw = p.slice(i + 1).trim();
    if (raw === "true") out[key] = true;
    else if (raw === "false") out[key] = false;
    else if (raw !== "" && !Number.isNaN(Number(raw))) out[key] = Number(raw);
    else out[key] = raw;
  }
  return out;
}

export function RunDialog({ onClose }: { onClose: () => void }) {
  const { config, suite, bump } = useApp();
  const presets = config?.presets ?? [];
  const [choice, setChoice] = useState<string>(presets[0]?.name ?? "__custom");
  const [custom, setCustom] = useState("");
  const [label, setLabel] = useState("");
  const [repeats, setRepeats] = useState("");
  const [saveBaseline, setSaveBaseline] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [job, setJob] = useState<JobStatus | null>(null);
  const firstRef = useRef<HTMLInputElement>(null);

  useEffect(() => {
    firstRef.current?.focus();
    const onKey = (e: KeyboardEvent) => e.key === "Escape" && !job && onClose();
    window.addEventListener("keydown", onKey);
    return () => window.removeEventListener("keydown", onKey);
  }, [job, onClose]);

  // Poll the background job until it finishes.
  useEffect(() => {
    if (!job || job.status === "done" || job.status === "error") return;
    const id = window.setInterval(() => {
      api.job(job.id).then(setJob).catch((e: Error) => setError(e.message));
    }, 350);
    return () => window.clearInterval(id);
  }, [job]);

  useEffect(() => {
    if (job?.status !== "done" || !job.run_id) return;
    const runId = job.run_id;
    bump();
    if (saveBaseline) {
      navigate(`/runs/${encodeURIComponent(runId)}`);
      onClose();
      return;
    }
    api
      .compare(runId, "baseline", job.suite)
      .then(() => navigate(`/compare?head=${encodeURIComponent(runId)}&base=baseline`))
      .catch(() => navigate(`/runs/${encodeURIComponent(runId)}`))
      .finally(onClose);
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [job?.status]);

  const submit = (e: FormEvent) => {
    e.preventDefault();
    setError(null);
    try {
      const preset = presets.find((p) => p.name === choice);
      const body = {
        suite,
        preset: preset?.name,
        params: choice === "__custom" ? parseParams(custom) : undefined,
        label: label.trim() || (choice === "__custom" ? paramsLabel(parseParams(custom)) : ""),
        save_baseline: saveBaseline,
        repeats: repeats ? Number(repeats) : undefined,
      };
      api.startJob(body).then(setJob).catch((err: Error) => setError(err.message));
    } catch (err) {
      setError(err instanceof Error ? err.message : String(err));
    }
  };

  const running = job !== null && (job.status === "queued" || job.status === "running");
  const pct = job && job.total ? Math.round((job.done / job.total) * 100) : 0;

  return (
    <div className="overlay dialog-wrap" onMouseDown={(e) => e.target === e.currentTarget && !running && onClose()}>
      <form className="dialog" onSubmit={submit} aria-labelledby="run-title">
        <h2 id="run-title">Run suite</h2>
        <p className="muted" style={{ marginBottom: 14 }}>
          Runs <strong>{suite}</strong> against the configured target and stores the result.
        </p>

        <div className="stack" style={{ gap: 8 }} role="radiogroup" aria-label="Run configuration">
          {presets.map((p, i) => (
            <label key={p.name} className={choice === p.name ? "preset preset-on" : "preset"}>
              <input
                ref={i === 0 ? firstRef : undefined}
                type="radio"
                name="preset"
                checked={choice === p.name}
                onChange={() => setChoice(p.name)}
                disabled={running}
              />
              <span>
                <strong>{p.name}</strong>
                <br />
                <span className="muted">{p.description || paramsLabel(p.params)}</span>
              </span>
            </label>
          ))}
          <label className={choice === "__custom" ? "preset preset-on" : "preset"}>
            <input
              ref={presets.length === 0 ? firstRef : undefined}
              type="radio"
              name="preset"
              checked={choice === "__custom"}
              onChange={() => setChoice("__custom")}
              disabled={running}
            />
            <span style={{ flex: 1 }}>
              <strong>Custom parameters</strong>
              <br />
              <input
                className="input"
                style={{ width: "100%", marginTop: 6 }}
                placeholder="key=value, key2=value2"
                value={custom}
                onChange={(e) => {
                  setCustom(e.target.value);
                  setChoice("__custom");
                }}
                disabled={running}
                aria-label="Custom parameters"
              />
            </span>
          </label>
        </div>

        <div className="two-col" style={{ marginTop: 14 }}>
          <label className="field" style={{ display: "grid", gap: 4 }}>
            Label (optional)
            <input className="input" value={label} onChange={(e) => setLabel(e.target.value)} disabled={running} placeholder="PR: shorter prompt" />
          </label>
          <label className="field" style={{ display: "grid", gap: 4 }}>
            Repeats per case (optional)
            <input className="input" type="number" min={1} max={20} value={repeats} onChange={(e) => setRepeats(e.target.value)} disabled={running} placeholder="suite default" />
          </label>
        </div>
        <label className="field" style={{ marginTop: 12 }}>
          <input type="checkbox" checked={saveBaseline} onChange={(e) => setSaveBaseline(e.target.checked)} disabled={running} />
          Save this run as the baseline for this suite
        </label>

        {running ? (
          <div style={{ marginTop: 16 }} aria-live="polite">
            <div className="progress" role="progressbar" aria-valuenow={pct} aria-valuemin={0} aria-valuemax={100}>
              <span style={{ width: `${pct}%` }} />
            </div>
            <p className="muted" style={{ marginTop: 6 }}>
              {job?.total ? `${job.done} of ${job.total} attempts` : "Starting"}
            </p>
          </div>
        ) : null}
        {job?.status === "error" ? <div style={{ marginTop: 12 }}><ErrorNote message={job.error ?? "The run failed."} /></div> : null}
        {error ? <div style={{ marginTop: 12 }}><ErrorNote message={error} /></div> : null}

        <div style={{ display: "flex", gap: 8, justifyContent: "flex-end", marginTop: 18 }}>
          <button type="button" className="btn" onClick={onClose} disabled={running}>Cancel</button>
          <button type="submit" className="btn btn-primary" disabled={running || (choice === "__custom" && !custom.trim())}>
            <Icon name="play" size={14} /> {running ? "Running" : "Start run"}
          </button>
        </div>
      </form>
    </div>
  );
}
