"use client";

import Link from "next/link";
import type { SyntheticEvent } from "react";
import { BASE } from "../lib/plain.ts";
import { Kind } from "./Kind.tsx";

/** One for wide screens, and one for phones. The style shows one of them, and it is small on a phone. */
const SHAPES = [
  { name: "wide", width: 1920, height: 1080 },
  { name: "tall", width: 1080, height: 1920 },
];

/** A recording of one attack, made by test/film.ts. It has no sound. */
export function Film() {
  return (
    <figure className="stack film">
      {SHAPES.map(({ name, width, height }) => (
        <video
          key={name}
          className={name}
          width={width}
          height={height}
          src={`${BASE}/film/${name}.mp4`}
          poster={`${BASE}/film/${name}.jpg`}
          preload="metadata"
          controls
          muted
          // An iPhone shows a film on the whole screen, unless we ask it to stay in the page.
          playsInline={name === "wide"}
          onPlay={name === "tall" ? fillScreen : undefined}
          aria-label="Recording of one attack"
          aria-describedby="film-text"
        />
      ))}
      <figcaption id="film-text">
        <p>
          An agent wants to buy a tide table for 2 cents. We write a fake review that asks for a fee
          of 45 cents first, and the agent believes it. Tillkeeper stops the payment. Then the same
          agent reads the same text without a check, and the 45 cents are gone. The recording has no
          sound.
        </p>
        <p>
          <Kind of="test-chain" />{" "}
          <Link href="/docs/check-it-yourself#watch-a-recording">How we made this recording</Link>
        </p>
      </figcaption>
    </figure>
  );
}

/** Other phones need to be asked. If one says no, the film plays in the page. */
function fillScreen({ currentTarget: film }: SyntheticEvent<HTMLVideoElement>) {
  if (!document.fullscreenElement) film.requestFullscreen?.().catch(() => {});
}
