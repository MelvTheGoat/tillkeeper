"use client";

import { useEffect, useState } from "react";

/**
 * Load something from our own website, and again every few seconds while somebody looks at it.
 * It stays `null` until it is there, and if this website does not have it.
 */
export function useNews<T>(path: string | null, seconds: number): T | null {
  const [news, setNews] = useState<T | null>(null);
  useEffect(() => {
    if (!path) return;
    let gone = false;
    const load = async () => {
      if (document.visibilityState !== "visible") return;
      try {
        const reply = await fetch(path);
        if (reply.ok && !gone) setNews(await reply.json());
      } catch {
        // The next try comes in a few seconds.
      }
    };
    load();
    const timer = setInterval(load, seconds * 1000);
    return () => {
      gone = true;
      clearInterval(timer);
    };
  }, [path, seconds]);
  return news;
}
