// Small accessible charts (single series, teal). Every chart has a table view and per-mark tooltips.
import { useId, useState, type ReactNode } from "react";
import { useTranslation } from "react-i18next";
import { BarChart3, Table2 } from "lucide-react";
import { formatCompact, formatNumber } from "../lib/format";

export interface Datum { key: string; label: string; value: number }

function niceMax(v: number): number {
  if (v <= 0) return 1;
  const p = 10 ** Math.floor(Math.log10(v));
  const n = v / p;
  const step = n <= 1 ? 1 : n <= 2 ? 2 : n <= 5 ? 5 : 10;
  return step * p;
}

function ChartFrame({ title, summary, table, children }: { title: string; summary: string; table: ReactNode; children: ReactNode }) {
  const { t } = useTranslation();
  const [asTable, setAsTable] = useState(false);
  return (
    <figure className="chart">
      <figcaption className="chart-head">
        <span className="chart-title">{title}</span>
        <button type="button" className="btn btn-ghost btn-sm" aria-pressed={asTable} onClick={() => setAsTable((v) => !v)}>
          {asTable ? <BarChart3 aria-hidden size={16} /> : <Table2 aria-hidden size={16} />}
          <span>{asTable ? t("chart.showChart") : t("chart.showTable")}</span>
        </button>
      </figcaption>
      <p className="sr-only">{summary}</p>
      {asTable ? table : children}
    </figure>
  );
}

function DataTable({ data, keyHeader, valueHeader }: { data: Datum[]; keyHeader: string; valueHeader: string }) {
  const { i18n } = useTranslation();
  return (
    <div className="table-wrap">
      <table className="table">
        <thead><tr><th scope="col">{keyHeader}</th><th scope="col" className="num">{valueHeader}</th></tr></thead>
        <tbody>
          {data.map((d) => (
            <tr key={d.key}><th scope="row">{d.label}</th><td className="num">{formatNumber(d.value, i18n.language)}</td></tr>
          ))}
        </tbody>
      </table>
    </div>
  );
}

/** Horizontal bars: categories with long (Tamil) labels wrap instead of being cut. */
export function BarList({ title, data, keyHeader, valueHeader }: { title: string; data: Datum[]; keyHeader: string; valueHeader: string }) {
  const { t, i18n } = useTranslation();
  const max = niceMax(Math.max(0, ...data.map((d) => d.value)));
  const top = [...data].sort((a, b) => b.value - a.value)[0];
  const summary = top ? t("chart.summaryTop", { title, label: top.label, value: formatNumber(top.value, i18n.language), n: data.length }) : t("chart.noData");
  return (
    <ChartFrame title={title} summary={summary} table={<DataTable data={data} keyHeader={keyHeader} valueHeader={valueHeader} />}>
      {data.length === 0 ? (
        <p className="muted">{t("chart.noData")}</p>
      ) : (
        <ul className="barlist" aria-hidden>
          {data.map((d) => (
            <li key={d.key} className="barlist-row" title={`${d.label}: ${formatNumber(d.value, i18n.language)}`}>
              <span className="barlist-label">{d.label}</span>
              <span className="barlist-track">
                <span className="barlist-bar" style={{ width: `${(d.value / max) * 100}%` }} />
                <span className="barlist-value">{formatCompact(d.value, i18n.language)}</span>
              </span>
            </li>
          ))}
        </ul>
      )}
    </ChartFrame>
  );
}

/** Vertical columns over time (weeks). SVG with hairline grid, 4px rounded tops, focusable marks with a tooltip. */
export function ColumnChart({ title, data, keyHeader, valueHeader }: { title: string; data: Datum[]; keyHeader: string; valueHeader: string }) {
  const { t, i18n } = useTranslation();
  const uid = useId();
  const [hover, setHover] = useState<number | null>(null);
  const W = 640, H = 260, padL = 44, padR = 12, padT = 16, padB = 40;
  const max = niceMax(Math.max(0, ...data.map((d) => d.value)));
  const ticks = [0, 0.25, 0.5, 0.75, 1].map((f) => f * max);
  const plotW = W - padL - padR, plotH = H - padT - padB;
  const band = data.length ? plotW / data.length : plotW;
  const barW = Math.min(24, band * 0.6);
  const last = data.at(-1);
  const summary = last ? t("chart.summaryLast", { title, label: last.label, value: formatNumber(last.value, i18n.language), n: data.length }) : t("chart.noData");
  const h = hover !== null ? data[hover] : null;

  return (
    <ChartFrame title={title} summary={summary} table={<DataTable data={data} keyHeader={keyHeader} valueHeader={valueHeader} />}>
      {data.length === 0 ? (
        <p className="muted">{t("chart.noData")}</p>
      ) : (
        <div className="colchart">
          <svg viewBox={`0 0 ${W} ${H}`} role="group" aria-labelledby={`${uid}-d`} preserveAspectRatio="xMidYMid meet">
            <desc id={`${uid}-d`}>{summary}</desc>
            {ticks.map((v) => {
              const y = padT + plotH - (v / max) * plotH;
              return (
                <g key={v}>
                  <line x1={padL} x2={W - padR} y1={y} y2={y} className="grid" />
                  <text x={padL - 8} y={y + 4} textAnchor="end" className="tick">{formatCompact(v, i18n.language)}</text>
                </g>
              );
            })}
            {data.map((d, i) => {
              const x = padL + i * band + (band - barW) / 2;
              const bh = (d.value / max) * plotH;
              const y = padT + plotH - bh;
              const r = Math.min(4, bh);
              const path = `M${x},${padT + plotH} V${y + r} Q${x},${y} ${x + r},${y} H${x + barW - r} Q${x + barW},${y} ${x + barW},${y + r} V${padT + plotH} Z`;
              const showLabel = i === data.length - 1 || i === hover;
              return (
                <g key={d.key}
                  tabIndex={0}
                  role="img"
                  aria-label={`${d.label}: ${formatNumber(d.value, i18n.language)}`}
                  className={`col${hover === i ? " on" : ""}`}
                  onMouseEnter={() => setHover(i)} onMouseLeave={() => setHover(null)}
                  onFocus={() => setHover(i)} onBlur={() => setHover(null)}>
                  <rect x={padL + i * band} y={padT} width={band} height={plotH} className="hit" />
                  {bh > 0 && <path d={path} className="bar" />}
                  {showLabel && <text x={x + barW / 2} y={y - 6} textAnchor="middle" className="val">{formatCompact(d.value, i18n.language)}</text>}
                  <text x={x + barW / 2} y={H - padB + 18} textAnchor="middle" className="tick">{d.label}</text>
                </g>
              );
            })}
          </svg>
          {h && (
            <div className="chart-tip" role="status" style={{ left: `${((padL + (hover ?? 0) * band + band / 2) / W) * 100}%` }}>
              <span className="tip-label">{h.label}</span>
              <span className="tip-value">{formatNumber(h.value, i18n.language)}</span>
            </div>
          )}
        </div>
      )}
    </ChartFrame>
  );
}

export function StatTile({ label, value, note }: { label: string; value: string; note?: string }) {
  return (
    <div className="stat">
      <p className="stat-label">{label}</p>
      {/* zeros and "no data yet" step back so the numbers that moved are what you read first */}
      <p className={`stat-value${/^(0|0\.0|—|-)$/.test(value.trim()) ? " stat-value-idle" : ""}`}>{value}</p>
      {note && <p className="stat-note">{note}</p>}
    </div>
  );
}
