import { useState } from "react";
import type { Verdict } from "./api";
import { niceTicks } from "./format";
import { useWidth } from "./hooks";
import { useTip } from "./ui";

/* =====================================================================================
 * Horizontal bar chart: one series, one colour, value at the tip.
 * Marks: <= 24px thick, 4px rounded data end, square at the baseline, hairline solid grid.
 * ===================================================================================== */

export interface BarRow {
  key: string;
  label: string;
  value: number; // 0..1
  detail?: string;
}

export function HBarChart({
  rows,
  format,
  ariaLabel,
}: {
  rows: BarRow[];
  format: (v: number) => string;
  ariaLabel: string;
}) {
  const tip = useTip();
  return (
    <div className="hbar" ref={tip.wrapRef} role="group" aria-label={ariaLabel} onPointerLeave={tip.hide}>
      <div className="hbar-grid" aria-hidden="true">
        {[0, 25, 50, 75, 100].map((p) => (
          <span key={p} className={p === 0 ? "hbar-line hbar-line-axis" : "hbar-line"} style={{ left: `${p}%` }} />
        ))}
      </div>
      {rows.map((r) => {
        const pct = Math.max(0, Math.min(1, r.value)) * 100;
        const content = (
          <>
            <div className="tip-value">{format(r.value)}</div>
            <div className="tip-label">{r.label}</div>
            {r.detail ? <div className="tip-label">{r.detail}</div> : null}
          </>
        );
        return (
          <div
            key={r.key}
            className="hbar-row"
            tabIndex={0}
            aria-label={`${r.label}: ${format(r.value)}`}
            onPointerMove={(e) => tip.show(e, content)}
            onFocus={(e) => tip.showForElement(e.currentTarget, content)}
            onBlur={tip.hide}
          >
            <span className="hbar-label">{r.label}</span>
            <span className="hbar-track">
              <span className="hbar-bar" style={{ width: `${pct}%` }} />
              <span className="hbar-value" style={{ left: `calc(${pct}% + 8px)` }}>
                {format(r.value)}
              </span>
            </span>
          </div>
        );
      })}
      <div className="hbar-axis" aria-hidden="true">
        {[0, 50, 100].map((p) => (
          <span key={p} style={{ left: `${p}%` }}>
            {p}%
          </span>
        ))}
      </div>
      {tip.node}
    </div>
  );
}

/* =====================================================================================
 * Forest plot: change vs baseline with a 95% interval, one shared axis in points.
 * Only same-unit (percentage-point) metrics belong here: no dual axes.
 * ===================================================================================== */

export interface ForestRow {
  key: string;
  label: string;
  delta: number; // fraction, e.g. -0.079
  lo: number;
  hi: number;
  tolerance?: number; // positive fraction: fail when the whole interval is below -tolerance
  verdict?: Verdict;
}

const NICE_MAX = [2, 5, 10, 20, 30, 40, 50, 75, 100];

export function ForestChart({ rows, ariaLabel }: { rows: ForestRow[]; ariaLabel: string }) {
  const [ref, width] = useWidth<HTMLDivElement>();
  const tip = useTip();
  const [active, setActive] = useState<string | null>(null);
  const w = Math.max(320, width);
  const labelW = w < 520 ? 104 : 140;
  const rightPad = 34;
  const rowH = 36;
  const top = 8;
  const axisH = 40;
  const plotW = w - labelW - rightPad;
  const height = top + rows.length * rowH + axisH;

  const maxAbs = Math.max(
    2,
    ...rows.flatMap((r) => [Math.abs(r.lo * 100), Math.abs(r.hi * 100), Math.abs((r.tolerance ?? 0) * 100)]),
  );
  const niceMax = NICE_MAX.find((n) => n >= maxAbs * 1.1) ?? Math.ceil(maxAbs * 1.1);
  const x = (pts: number) => labelW + ((pts + niceMax) / (2 * niceMax)) * plotW;
  const ticks = niceTicks(-niceMax, niceMax, 4);
  const glyph: Record<Verdict, string> = { pass: "✓", warn: "▲", fail: "✕" };

  return (
    <div className="forest" ref={(el) => { (ref as React.MutableRefObject<HTMLDivElement | null>).current = el; (tip.wrapRef as React.MutableRefObject<HTMLDivElement | null>).current = el; }} onPointerLeave={() => { tip.hide(); setActive(null); }}>
      <svg width={w} height={height} role="img" aria-label={ariaLabel}>
        {ticks.map((t) => (
          <g key={t}>
            <line
              x1={x(t)}
              x2={x(t)}
              y1={top}
              y2={top + rows.length * rowH}
              className={t === 0 ? "axis-line" : "grid-line"}
            />
            <text x={x(t)} y={top + rows.length * rowH + 16} textAnchor="middle" className="axis-text">
              {t > 0 ? `+${t}` : t < 0 ? `−${Math.abs(t)}` : "0"}
            </text>
          </g>
        ))}
        <text x={labelW + plotW / 2} y={height - 6} textAnchor="middle" className="axis-title">
          Change from baseline, percentage points (95% interval)
        </text>
        {rows.map((r, i) => {
          const cy = top + i * rowH + rowH / 2;
          const d = r.delta * 100;
          const lo = r.lo * 100;
          const hi = r.hi * 100;
          const content = (
            <>
              <div className="tip-value">
                {d >= 0 ? "+" : "−"}
                {Math.abs(d).toFixed(1)} pts
              </div>
              <div className="tip-label">{r.label}</div>
              <div className="tip-label">
                95% interval {lo.toFixed(1)} to {hi.toFixed(1)}
              </div>
              {r.tolerance !== undefined ? (
                <div className="tip-label">{`Fails when the whole interval is below −${(r.tolerance * 100).toFixed(1)} pts`}</div>
              ) : null}
              {r.verdict ? <div className="tip-label">Rule result: {r.verdict}</div> : null}
            </>
          );
          return (
            <g key={r.key} className={active === r.key ? "forest-row forest-row-on" : "forest-row"}>
              <rect x={0} y={top + i * rowH} width={w} height={rowH} className="forest-hit" tabIndex={0}
                aria-label={`${r.label}: ${d.toFixed(1)} points, interval ${lo.toFixed(1)} to ${hi.toFixed(1)}`}
                onPointerMove={(e) => { setActive(r.key); tip.show(e, content); }}
                onFocus={(e) => { setActive(r.key); tip.showForElement(e.currentTarget, content); }}
                onBlur={() => { setActive(null); tip.hide(); }} />
              <text x={0} y={cy + 4} className="forest-label">{r.label}</text>
              {r.tolerance !== undefined ? (
                <line x1={x(-r.tolerance * 100)} x2={x(-r.tolerance * 100)} y1={cy - 9} y2={cy + 9} className="tol-tick" />
              ) : null}
              <line x1={x(lo)} x2={x(hi)} y1={cy} y2={cy} className="whisker" />
              <circle cx={x(d)} cy={cy} r={5} className="dot" />
              {r.verdict ? (
                <text x={w - 12} y={cy + 4} textAnchor="middle" className={`verdict-glyph glyph-${r.verdict}`}>
                  {glyph[r.verdict]}
                </text>
              ) : null}
            </g>
          );
        })}
      </svg>
      <div className="legend" aria-hidden="true">
        <span className="legend-item"><span className="key key-dot" /> Change and 95% interval</span>
        <span className="legend-item"><span className="key key-tol" /> Tolerance from the gate rule</span>
      </div>
      {tip.node}
    </div>
  );
}

/* =====================================================================================
 * Line chart: one series over runs (ordered oldest to newest). Crosshair + tooltip.
 * ===================================================================================== */

export interface LinePoint {
  key: string;
  y: number;
  label: string; // run label
  sub: string; // time text
  flag?: string; // e.g. "baseline"
}

/** End labels: the time, or the run name when the runs share the same minute. */
function axisText(p: LinePoint, useName: boolean): string {
  if (!useName) return p.sub;
  return p.label.length > 16 ? `${p.label.slice(0, 15)}…` : p.label;
}

export function LineChart({
  points,
  format,
  ariaLabel,
  ratio = false,
}: {
  points: LinePoint[];
  format: (v: number) => string;
  ariaLabel: string;
  ratio?: boolean;
}) {
  const [ref, width] = useWidth<HTMLDivElement>();
  const tip = useTip();
  const [hover, setHover] = useState<number | null>(null);
  const w = Math.max(260, width);
  const h = 190;

  if (points.length === 0) return <div className="chart-empty" ref={ref}>No runs yet.</div>;

  const ys = points.map((p) => p.y);
  let lo = Math.min(...ys);
  let hi = Math.max(...ys);
  const span = hi - lo || Math.max(Math.abs(hi) * 0.2, ratio ? 0.05 : 1e-6);
  lo -= span * 0.25;
  hi += span * 0.25;
  if (ratio) {
    hi = Math.min(1, hi);
    lo = Math.max(0, lo);
  } else {
    lo = Math.max(0, lo);
  }
  const ticks = niceTicks(lo, hi, 3);
  // Left margin grows with the widest tick label so "$0.0100" is never clipped.
  const labelChars = Math.max(...ticks.map((t) => format(t).length));
  const endChars = format(points[points.length - 1].y).length;
  const m = { l: Math.max(46, labelChars * 7 + 18), r: Math.max(56, endChars * 7.5 + 20), t: 12, b: 30 };
  const pw = w - m.l - m.r;
  const ph = h - m.t - m.b;
  const yPos = (v: number) => m.t + ph - ((v - lo) / (hi - lo || 1)) * ph;
  const xPos = (i: number) => (points.length === 1 ? m.l + pw / 2 : m.l + (i / (points.length - 1)) * pw);
  const path = points.map((p, i) => `${i === 0 ? "M" : "L"}${xPos(i).toFixed(1)},${yPos(p.y).toFixed(1)}`).join(" ");
  const area = `${path} L${xPos(points.length - 1).toFixed(1)},${m.t + ph} L${xPos(0).toFixed(1)},${m.t + ph} Z`;
  const last = points[points.length - 1];

  const onMove = (e: React.PointerEvent<SVGRectElement>) => {
    const r = e.currentTarget.getBoundingClientRect();
    const px = e.clientX - r.left;
    let idx = points.length === 1 ? 0 : Math.round((px / pw) * (points.length - 1));
    idx = Math.max(0, Math.min(points.length - 1, idx));
    setHover(idx);
    const p = points[idx];
    tip.showAt(xPos(idx), yPos(p.y), (
      <>
        <div className="tip-value">{format(p.y)}</div>
        <div className="tip-label">{p.label}</div>
        <div className="tip-label">{p.sub}{p.flag ? ` · ${p.flag}` : ""}</div>
      </>
    ));
  };

  return (
    <div className="line" ref={(el) => { (ref as React.MutableRefObject<HTMLDivElement | null>).current = el; (tip.wrapRef as React.MutableRefObject<HTMLDivElement | null>).current = el; }} onPointerLeave={() => { setHover(null); tip.hide(); }}>
      <svg width={w} height={h} role="img" aria-label={ariaLabel}>
        {ticks.map((t) => (
          <g key={t}>
            <line x1={m.l} x2={w - m.r} y1={yPos(t)} y2={yPos(t)} className="grid-line" />
            <text x={m.l - 8} y={yPos(t) + 4} textAnchor="end" className="axis-text">{format(t)}</text>
          </g>
        ))}
        <line x1={m.l} x2={w - m.r} y1={m.t + ph} y2={m.t + ph} className="axis-line" />
        <text x={m.l} y={h - 8} textAnchor="start" className="axis-text">{axisText(points[0], points[0].sub === last.sub)}</text>
        {points.length > 1 ? (
          <text x={w - m.r} y={h - 8} textAnchor="end" className="axis-text">{axisText(last, points[0].sub === last.sub)}</text>
        ) : null}
        <path d={area} className="line-area" />
        <path d={path} className="line-path" />
        {hover !== null ? (
          <line x1={xPos(hover)} x2={xPos(hover)} y1={m.t} y2={m.t + ph} className="crosshair" />
        ) : null}
        {points.length <= 40 ? points.map((p, i) => (
          <circle key={p.key} cx={xPos(i)} cy={yPos(p.y)} r={hover === i ? 6 : 4.5} className="dot" />
        )) : null}
        <text x={xPos(points.length - 1) + 10} y={yPos(last.y) + 4} className="end-label">{format(last.y)}</text>
        <rect x={m.l} y={m.t} width={pw} height={ph} fill="transparent" onPointerMove={onMove} />
      </svg>
      {tip.node}
    </div>
  );
}
