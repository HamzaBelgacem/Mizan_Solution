const LOWER_IS_BETTER = new Set([
  "cost_per_task_usd",
  "latency_s",
  "p50_latency_s",
  "p95_latency_s",
  "tokens_per_task",
]);

export const isLowerBetter = (metric: string) => LOWER_IS_BETTER.has(metric);

const NAMES: Record<string, string> = {
  task_success: "Task success",
  tool_selection: "Tool selection",
  tool_arguments: "Tool arguments",
  trajectory: "Trajectory",
  contains: "Answer contains",
  safety_guard: "Safety guard",
  judge_rubric: "Judge rubric",
  cost_per_task_usd: "Cost per task",
  latency_s: "Mean latency",
  p50_latency_s: "p50 latency",
  p95_latency_s: "p95 latency",
  tokens_per_task: "Tokens per task",
};

export const metricName = (m: string) => NAMES[m] ?? m;

/** Metrics measured on a 0..1 scale (shown as percentages). */
export const isRatio = (m: string) => !(m.endsWith("_usd") || m.endsWith("_s") || m === "tokens_per_task");

export function fmtMetric(metric: string, v: number): string {
  if (metric.endsWith("_usd")) return `$${v.toFixed(4)}`;
  if (metric.endsWith("_s")) return `${v.toFixed(2)}s`;
  if (metric === "tokens_per_task") return Math.round(v).toLocaleString();
  return `${(v * 100).toFixed(1)}%`;
}

export function fmtDelta(metric: string, v: number): string {
  const sign = v >= 0 ? "+" : "−";
  const a = Math.abs(v);
  if (metric.endsWith("_usd")) return `${sign}$${a.toFixed(4)}`;
  if (metric.endsWith("_s")) return `${sign}${a.toFixed(2)}s`;
  if (metric === "tokens_per_task") return `${sign}${Math.round(a).toLocaleString()}`;
  return `${sign}${(a * 100).toFixed(1)} pts`;
}

export function fmtTime(iso: string): string {
  const d = new Date(iso);
  if (Number.isNaN(d.getTime())) return iso;
  return d.toLocaleString(undefined, { month: "short", day: "numeric", hour: "2-digit", minute: "2-digit" });
}

export function fmtPct(v: number, digits = 1): string {
  return `${(v * 100).toFixed(digits)}%`;
}

export function paramsLabel(params: Record<string, unknown>): string {
  const entries = Object.entries(params);
  return entries.length ? entries.map(([k, v]) => `${k}=${String(v)}`).join(", ") : "default";
}

/** A short, human label for a run in selectors and headings. */
export function runTitle(r: { label: string; id: string }): string {
  return r.label || r.id;
}

export function niceTicks(min: number, max: number, count = 4): number[] {
  if (max === min) return [min];
  const span = max - min;
  const raw = span / count;
  const pow = 10 ** Math.floor(Math.log10(raw));
  const f = raw / pow;
  const step = (f <= 1 ? 1 : f <= 2 ? 2 : f <= 5 ? 5 : 10) * pow;
  const start = Math.ceil(min / step) * step;
  const ticks: number[] = [];
  for (let t = start; t <= max + step * 1e-6; t += step) ticks.push(Number(t.toFixed(10)));
  return ticks;
}
