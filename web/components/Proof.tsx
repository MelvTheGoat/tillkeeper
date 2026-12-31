"use client";

import { type CSSProperties, type KeyboardEvent, type ReactNode, useRef, useState } from "react";
import type { View } from "../lib/home.ts";

type Props = { views: View[]; children: ReactNode };

/** Four views of our results, with a small chart on a picture. The children stay the same. */
export function Proof({ views, children }: Props) {
  const [chosen, setChosen] = useState(0);
  const tabs = useRef<(HTMLButtonElement | null)[]>([]);
  const view = views[chosen];
  if (!view) return null;

  /** The arrow keys go from one tab to the next, as in other programs. */
  const move = (event: KeyboardEvent) => {
    const last = views.length - 1;
    const next = {
      ArrowRight: chosen === last ? 0 : chosen + 1,
      ArrowLeft: chosen === 0 ? last : chosen - 1,
      Home: 0,
      End: last,
    }[event.key];
    if (next === undefined) return;
    event.preventDefault();
    setChosen(next);
    tabs.current[next]?.focus();
  };

  return (
    <div className="proof">
      <div className="tabs" role="tablist" aria-label="Our results">
        {views.map(({ id, tab }, n) => (
          <button
            key={id}
            ref={(button) => {
              tabs.current[n] = button;
            }}
            type="button"
            role="tab"
            id={`tab-${id}`}
            aria-selected={n === chosen}
            aria-controls="view"
            tabIndex={n === chosen ? 0 : -1}
            onClick={() => setChosen(n)}
            onKeyDown={move}
          >
            {tab}
          </button>
        ))}
      </div>
      <div className="view" role="tabpanel" id="view" aria-labelledby={`tab-${view.id}`}>
        <h2>{view.title}</h2>
        <p>{view.text}</p>
      </div>
      <Bars key={view.id} view={view} />
      {children}
    </div>
  );
}

function Bars({ view }: { view: View }) {
  const { bars, most, about } = view;
  const [marked, setMarked] = useState(view.first);
  const least = Math.min(0, ...bars.map(({ value }) => value));
  const part = (value: number) => `${(Math.abs(value) / (most - least)) * 100}%`;
  const place = ((marked + 0.5) / bars.length) * 100;
  return (
    <figure className="photo">
      <div className="paper">
        <figcaption>{about}</figcaption>
        <div className="columns-of">
          {bars.map(({ name, value, says }, n) => (
            <button
              key={name}
              type="button"
              aria-label={says}
              aria-pressed={n === marked}
              onClick={() => setMarked(n)}
              onFocus={() => setMarked(n)}
              onPointerEnter={() => setMarked(n)}
            >
              <span className="space">
                <i
                  className={value < 0 ? "below" : undefined}
                  style={{
                    height: part(value),
                    bottom: value < 0 ? `calc(${part(least)} - ${part(value)})` : part(least),
                  }}
                />
              </span>
              <span className="under">{name}</span>
            </button>
          ))}
          <span
            className="tag"
            aria-hidden="true"
            style={{ "--place": `${place}%` } as CSSProperties}
          >
            {bars[marked]?.says}
          </span>
        </div>
      </div>
    </figure>
  );
}
