// Types mirror src/mizan/models.py. That file is the contract between core and dashboard.

export type Verdict = "pass" | "warn" | "fail";

export interface ToolCall {
  name: string;
  arguments: Record<string, unknown>;
  result?: unknown;
}

export interface AgentOutput {
  answer: string;
  tool_calls: ToolCall[];
  tokens_in: number;
  tokens_out: number;
  cost_usd: number;
  latency_s: number | null;
  metadata: Record<string, unknown>;
}

export interface Expect {
  tools: string[];
  forbidden_tools: string[];
  allowed_tools: string[] | null;
  tool_args: Record<string, Record<string, unknown>>;
  answer_contains: string[];
  answer_not_contains: string[];
  trajectory: string[];
  max_steps: number | null;
  reference: string | null;
}

export interface ScoreResult {
  scorer: string;
  score: number;
  passed: boolean;
  reason: string;
}

export interface Attempt {
  repeat: number;
  output: AgentOutput | null;
  error: string | null;
  latency_s: number;
  scores: ScoreResult[];
  passed: boolean;
}

export interface CaseResult {
  case_id: string;
  input: string;
  tags: string[];
  critical: boolean;
  expect: Expect;
  attempts: Attempt[];
  metrics: Record<string, number>;
}

export interface RunSummary {
  n_cases: number;
  n_attempts: number;
  n_errors: number;
  total_cost_usd: number;
  aborted: boolean;
  abort_reason: string | null;
  metrics: Record<string, number>;
}

export interface RunListItem {
  id: string;
  suite: string;
  label: string;
  created_at: string;
  dataset_hash: string;
  git_sha: string | null;
  params: Record<string, unknown>;
  repeats: number;
  is_baseline: boolean;
  summary: RunSummary;
}

export interface RunResult extends RunListItem {
  config_hash: string;
  cases: CaseResult[];
}

export interface MetricComparison {
  metric: string;
  base: number;
  head: number;
  delta: number;
  ci_low: number | null;
  ci_high: number | null;
  lower_is_better: boolean;
  n_cases: number;
}

export interface RuleOutcome {
  kind: "relative" | "absolute" | "budget" | "critical" | "dataset" | "run";
  metric: string | null;
  description: string;
  verdict: Verdict;
  detail: string;
}

export interface CaseDelta {
  case_id: string;
  tags: string[];
  base: number;
  head: number;
  delta: number;
}

export interface Comparison {
  base_id: string | null;
  head_id: string;
  suite: string;
  verdict: Verdict;
  metrics: MetricComparison[];
  rules: RuleOutcome[];
  regressions: CaseDelta[];
  notes: string[];
}

export interface CompareResponse {
  comparison: Comparison;
  base: RunListItem | null;
  head: RunListItem;
}

export interface SuiteInfo {
  name: string;
  description: string;
  dataset: string;
  repeats: number;
  max_spend_usd: number | null;
  scorers: string[];
  gate: {
    relative: Record<string, { max_drop: number | null; max_increase: number | null }>;
    absolute: Record<string, { min: number | null; max: number | null }>;
    budget: Record<string, number>;
    critical_tag: string | null;
    confidence: number;
  };
}

export interface Preset {
  name: string;
  description: string;
  params: Record<string, unknown>;
}

export interface AppConfig {
  version: string;
  read_only: boolean;
  auth_required: boolean;
  config_path: string;
  target: { entrypoint: string; kwargs: Record<string, unknown> };
  suites: SuiteInfo[];
  presets: Preset[];
}

export interface JobRequest {
  suite?: string;
  preset?: string;
  params?: Record<string, unknown>;
  label?: string;
  save_baseline?: boolean;
  repeats?: number;
}

export interface JobStatus {
  id: string;
  status: "queued" | "running" | "done" | "error";
  suite: string;
  label: string;
  done: number;
  total: number;
  run_id: string | null;
  error: string | null;
}

export interface AuthStatus {
  auth_required: boolean;
  authenticated: boolean;
  username: string | null;
}

/** Fired when a data request comes back 401 (the session expired), so the app can show the login. */
export const UNAUTHORIZED_EVENT = "mizan-unauthorized";

async function json<T>(res: Response): Promise<T> {
  if (res.status === 401 && !new URL(res.url, window.location.href).pathname.startsWith("/api/auth/")) {
    window.dispatchEvent(new Event(UNAUTHORIZED_EVENT));
  }
  if (!res.ok) {
    let message = res.statusText || `HTTP ${res.status}`;
    try {
      const body = await res.json();
      if (body && typeof body.detail === "string") message = body.detail;
      else if (body && body.detail) message = JSON.stringify(body.detail);
    } catch {
      /* keep the status text */
    }
    throw new Error(message);
  }
  return res.json() as Promise<T>;
}

const post = (url: string, body?: unknown) =>
  fetch(url, {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: body === undefined ? undefined : JSON.stringify(body),
  });

export const api = {
  me: () => fetch("/api/auth/me").then((r) => json<AuthStatus>(r)),
  login: (username: string, password: string) =>
    post("/api/auth/login", { username, password }).then((r) => json<AuthStatus>(r)),
  logout: () => post("/api/auth/logout").then((r) => json<{ authenticated: boolean }>(r)),
  config: () => fetch("/api/config").then((r) => json<AppConfig>(r)),
  runs: (suite?: string) =>
    fetch(`/api/runs${suite ? `?suite=${encodeURIComponent(suite)}` : ""}`).then((r) =>
      json<RunListItem[]>(r),
    ),
  run: (id: string) => fetch(`/api/runs/${encodeURIComponent(id)}`).then((r) => json<RunResult>(r)),
  compare: (head: string, base: string, suite?: string) => {
    const q = new URLSearchParams({ head, base });
    if (suite) q.set("suite", suite);
    return fetch(`/api/compare?${q}`).then((r) => json<CompareResponse>(r));
  },
  setBaseline: (id: string) =>
    post(`/api/runs/${encodeURIComponent(id)}/baseline`).then((r) => json<RunListItem>(r)),
  deleteRun: (id: string) =>
    fetch(`/api/runs/${encodeURIComponent(id)}`, { method: "DELETE" }).then((r) =>
      json<{ deleted: string }>(r),
    ),
  startJob: (req: JobRequest) => post("/api/jobs", req).then((r) => json<JobStatus>(r)),
  job: (id: string) => fetch(`/api/jobs/${id}`).then((r) => json<JobStatus>(r)),
};
