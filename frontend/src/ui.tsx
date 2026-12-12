import { ReactNode, useCallback, useRef, useState } from "react";
import type { Verdict } from "./api";

/* ---------- icons (inline, stroke-based, inherit currentColor) ---------- */

const PATHS = {
  check: "M20 6 9 17l-5-5",
  x: "M18 6 6 18M6 6l12 12",
  warn: "M12 3 2 20h20L12 3zM12 10v4M12 17.5v.01",
  play: "M6 4l14 8-14 8z",
  sun: "M12 8a4 4 0 1 0 0 8 4 4 0 0 0 0-8zM12 2v2M12 20v2M4.9 4.9l1.4 1.4M17.7 17.7l1.4 1.4M2 12h2M20 12h2M4.9 19.1l1.4-1.4M17.7 6.3l1.4-1.4",
  moon: "M21 12.8A9 9 0 1 1 11.2 3a7 7 0 0 0 9.8 9.8z",
  table: "M3 5h18v14H3zM3 10h18M3 15h18M9 5v14",
  chart: "M4 20V10M10 20V4M16 20v-8M22 20H2",
  scale: "M12 3v18M6 21h12M5 7h14M5 7l-3 7a3 3 0 0 0 6 0zM19 7l-3 7a3 3 0 0 0 6 0z",
  pin: "M12 17v5M9 3h6l-1 6 3 3H7l3-3-1-6z",
  arrow: "M5 12h14M13 6l6 6-6 6",
  close: "M18 6 6 18M6 6l12 12",
  lock: "M6 11h12v9H6zM8 11V8a4 4 0 0 1 8 0v3",
  logout: "M9 21H5a2 2 0 0 1-2-2V5a2 2 0 0 1 2-2h4M16 17l5-5-5-5M21 12H9",
  trash: "M4 7h16M10 11v6M14 11v6M6 7l1 13h10l1-13M9 7V4h6v3",
} as const;

export type IconName = keyof typeof PATHS;

export function Icon({ name, size = 16 }: { name: IconName; size?: number }) {
  return (
    <svg
      width={size}
      height={size}
      viewBox="0 0 24 24"
      fill="none"
      stroke="currentColor"
      strokeWidth={2}
      strokeLinecap="round"
      strokeLinejoin="round"
      aria-hidden="true"
      focusable="false"
    >
      <path d={PATHS[name]} />
    </svg>
  );
}

/* ---------- status ---------- */

const VERDICT_LABEL: Record<Verdict, string> = { pass: "Pass", warn: "Warn", fail: "Fail" };
const VERDICT_ICON: Record<Verdict, IconName> = { pass: "check", warn: "warn", fail: "x" };

/** Status is never colour alone: every badge carries an icon and a word. */
export function VerdictBadge({ verdict, large = false }: { verdict: Verdict; large?: boolean }) {
  return (
    <span className={`badge badge-${verdict}${large ? " badge-lg" : ""}`}>
      <span className="badge-icon">
        <Icon name={VERDICT_ICON[verdict]} size={large ? 18 : 14} />
      </span>
      {VERDICT_LABEL[verdict]}
    </span>
  );
}

export function PassDot({ passed }: { passed: boolean }) {
  return (
    <span
      className={`attempt-dot ${passed ? "attempt-pass" : "attempt-fail"}`}
      title={passed ? "Attempt passed" : "Attempt failed"}
      role="img"
      aria-label={passed ? "passed" : "failed"}
    >
      <Icon name={passed ? "check" : "x"} size={10} />
    </span>
  );
}

/* ---------- small building blocks ---------- */

export function StatTile({
  label,
  value,
  sub,
}: {
  label: string;
  value: string;
  sub?: ReactNode;
}) {
  return (
    <div className="tile">
      <div className="tile-label">{label}</div>
      <div className="tile-value">{value}</div>
      {sub ? <div className="tile-sub">{sub}</div> : null}
    </div>
  );
}

export function Segmented<T extends string>({
  value,
  options,
  onChange,
  label,
}: {
  value: T;
  options: { value: T; label: string; icon?: IconName }[];
  onChange: (v: T) => void;
  label: string;
}) {
  return (
    <div className="segmented" role="group" aria-label={label}>
      {options.map((o) => (
        <button
          key={o.value}
          type="button"
          className={o.value === value ? "seg seg-on" : "seg"}
          aria-pressed={o.value === value}
          onClick={() => onChange(o.value)}
        >
          {o.icon ? <Icon name={o.icon} size={14} /> : null}
          {o.label}
        </button>
      ))}
    </div>
  );
}

export function ChartCard({
  title,
  subtitle,
  chart,
  table,
}: {
  title: string;
  subtitle?: string;
  chart: ReactNode;
  table: ReactNode;
}) {
  const [view, setView] = useState<"chart" | "table">("chart");
  return (
    <section className="card chart-card">
      <header className="card-head">
        <div>
          <h3 className="card-title">{title}</h3>
          {subtitle ? <p className="card-sub">{subtitle}</p> : null}
        </div>
        <Segmented
          label={`${title} view`}
          value={view}
          onChange={setView}
          options={[
            { value: "chart", label: "Chart", icon: "chart" },
            { value: "table", label: "Table", icon: "table" },
          ]}
        />
      </header>
      {view === "chart" ? chart : <div className="table-scroll">{table}</div>}
    </section>
  );
}

export function EmptyState({
  title,
  children,
  action,
}: {
  title: string;
  children?: ReactNode;
  action?: ReactNode;
}) {
  return (
    <div className="empty">
      <div className="empty-icon">
        <Icon name="scale" size={28} />
      </div>
      <h3>{title}</h3>
      {children ? <p>{children}</p> : null}
      {action}
    </div>
  );
}

export function ErrorNote({ message }: { message: string }) {
  return (
    <div className="error-note" role="alert">
      <Icon name="warn" size={16} /> {message}
    </div>
  );
}

/* ---------- tooltip ---------- */

interface Tip {
  x: number;
  y: number;
  content: ReactNode;
}

/**
 * One tooltip per chart. Positions are relative to the chart wrapper. Content is React
 * children (text nodes), so untrusted labels can never inject markup.
 */
export function useTip() {
  const wrapRef = useRef<HTMLDivElement>(null);
  const [tip, setTip] = useState<Tip | null>(null);
  const showAt = useCallback((x: number, y: number, content: ReactNode) => setTip({ x, y, content }), []);
  const show = useCallback((e: { clientX: number; clientY: number }, content: ReactNode) => {
    const r = wrapRef.current?.getBoundingClientRect();
    if (r) setTip({ x: e.clientX - r.left, y: e.clientY - r.top, content });
  }, []);
  const showForElement = useCallback((el: Element, content: ReactNode) => {
    const wrap = wrapRef.current?.getBoundingClientRect();
    const r = el.getBoundingClientRect();
    if (wrap) setTip({ x: r.left - wrap.left + r.width / 2, y: r.top - wrap.top + r.height / 2, content });
  }, []);
  const hide = useCallback(() => setTip(null), []);
  const width = wrapRef.current?.getBoundingClientRect().width ?? 0;
  const flip = tip !== null && width > 0 && tip.x > width * 0.6;
  const node = tip ? (
    <div
      className={flip ? "tip tip-left" : "tip"}
      style={{ left: tip.x, top: tip.y }}
      role="tooltip"
    >
      {tip.content}
    </div>
  ) : null;
  return { wrapRef, show, showAt, showForElement, hide, node };
}
