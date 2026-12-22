import Link from "next/link";
import type { CSSProperties } from "react";
import type { Chart as Data, Value } from "../lib/charts.ts";
import { dollars, percent } from "../lib/format.ts";
import { Kind } from "./Kind.tsx";
import { Scroll } from "./Scroll.tsx";

/** One chart from results/charts.json, with its weak spot and its numbers as a table. */
export function Chart({ data, level = 3 }: { data: Data; level?: 2 | 3 }) {
  const Title = `h${level}` as const;
  return (
    <figure className={`chart ${data.form}`} id={data.id}>
      <header>
        <div>
          <Title>{data.title}</Title>
          <Kind of={data.kind} />
        </div>
        <p className="soft">{data.says}</p>
      </header>
      {data.series.length > 1 && (
        <ul className="legend">
          {data.series.map((name, n) => (
            <li key={name} style={mark(n)}>
              <i />
              {name}
            </li>
          ))}
        </ul>
      )}
      <div className="plot">
        {data.rows.map((row) => (
          <Row key={row.name} data={data} row={row} />
        ))}
        {data.form === "dots" && (
          <div className="scale" aria-hidden="true">
            {[0, 0.25, 0.5, 0.75, 1].map((step) => (
              <span key={step}>{percent(step)}</span>
            ))}
          </div>
        )}
      </div>
      {data.weak && <p className="weak">{data.weak}</p>}
      <details>
        <summary>Show the numbers</summary>
        <Scroll>
          <table className="numbers">
            <thead>
              <tr>
                <th scope="col">{data.title}</th>
                {data.series.map((name) => (
                  <th scope="col" key={name}>
                    {name}
                  </th>
                ))}
              </tr>
            </thead>
            <tbody>
              {data.rows.map((row) => (
                <tr key={row.name}>
                  <td>{row.name}</td>
                  {row.values.map((value, n) => (
                    <td key={data.series[n]}>{value ? withRange(value, data.unit) : "-"}</td>
                  ))}
                </tr>
              ))}
            </tbody>
          </table>
        </Scroll>
        <p className="small soft">
          <Link href={`/docs/${data.page}`}>How this was measured</Link>
        </p>
      </details>
    </figure>
  );
}

function Row({ data, row }: { data: Data; row: Data["rows"][number] }) {
  const values = row.values.map((value) => value?.value ?? 0);
  return (
    <>
      <span className="row">{row.name}</span>
      {/* biome-ignore lint/a11y/noNoninteractiveTabindex: focus shows the same numbers as the mouse */}
      <div className="lane" tabIndex={0} role="img" aria-label={inWords(data, row)}>
        {data.form === "dots"
          ? row.values.map((value, n) => value && <Dot key={data.series[n]} value={value} n={n} />)
          : row.values.map(
              (value, n) =>
                value && (
                  <Bar
                    key={data.series[n]}
                    value={value}
                    n={n}
                    unit={data.unit}
                    span={span(data)}
                  />
                ),
            )}
        <div className="tip" aria-hidden="true">
          {row.values.map(
            (value, n) =>
              value && (
                <span key={data.series[n]}>
                  <b>{withRange(value, data.unit)}</b>{" "}
                  <span className="soft">
                    {data.series[n]}
                    {value.of ? `, of ${value.of.toLocaleString("en-US")}` : ""}
                  </span>
                </span>
              ),
          )}
          {values.length === 0 && "No number"}
        </div>
      </div>
    </>
  );
}

function Bar({
  value,
  n,
  unit,
  span,
}: {
  value: Value;
  n: number;
  unit: Data["unit"];
  span: Span;
}) {
  const size = (Math.abs(value.value) / (span.most - span.least)) * 100;
  const zero = (-span.least / (span.most - span.least)) * 100;
  const below = value.value < 0;
  // The label needs room next to the longest bar, so the bars get 85% of the width.
  const start = below ? zero - size : zero;
  return (
    <div className={`bar${below ? " below" : ""}`} style={mark(n)}>
      <i style={{ width: `${size * 0.85}%`, marginLeft: `${start * 0.85}%` }} />
      <span>{show(value.value, unit)}</span>
    </div>
  );
}

function Dot({ value, n }: { value: Value; n: number }) {
  const { low, high } = value;
  return (
    <>
      {low !== undefined && high !== undefined && (
        <i
          className="range"
          style={{ ...mark(n), left: `${low * 100}%`, width: `${(high - low) * 100}%` }}
        />
      )}
      <i className="dot" style={{ ...mark(n), left: `${value.value * 100}%` }} />
    </>
  );
}

type Span = { least: number; most: number };

/** Return the ends of the axis. Shares always go from 0 to 1, so that charts can be compared. */
function span(data: Data): Span {
  const all = data.rows.flatMap((row) => row.values.map((value) => value?.value ?? 0));
  return {
    least: Math.min(0, ...all),
    most: data.unit === "share" ? 1 : Math.max(0, ...all),
  };
}

function mark(n: number): CSSProperties {
  return { "--mark": `var(--series-${n + 1})` } as CSSProperties;
}

function show(value: number, unit: Data["unit"]): string {
  if (unit === "usd") return dollars(value);
  return unit === "times" ? value.toFixed(2) : percent(value);
}

function withRange(value: Value, unit: Data["unit"]): string {
  const text = show(value.value, unit);
  if (value.low === undefined || value.high === undefined) return text;
  return `${text} (${show(value.low, unit)} to ${show(value.high, unit)})`;
}

function inWords(data: Data, row: Data["rows"][number]): string {
  const parts = row.values.map((value, n) =>
    value ? `${data.series[n]}: ${show(value.value, data.unit)}` : "",
  );
  return `${row.name}. ${parts.filter(Boolean).join(". ")}`;
}
