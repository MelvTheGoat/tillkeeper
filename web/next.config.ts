import type { NextConfig } from "next";

/** What a browser may load on our pages: only our own files. */
const policy = [
  "default-src 'self'",
  // Next.js puts small scripts into each page. Pages that show what visitors wrote are stricter:
  // see proxy.server.ts.
  "script-src 'self' 'unsafe-inline'",
  "style-src 'self' 'unsafe-inline'",
  "img-src 'self' data:",
  "object-src 'none'",
  "base-uri 'none'",
  "form-action 'self'",
  "frame-ancestors 'none'",
].join("; ");

const config: NextConfig = {
  output: "standalone",
  poweredByHeader: false,
  // A page that needs a server has a name like page.server.tsx.
  pageExtensions: ["server.tsx", "server.ts", "tsx", "ts"],
  // The results and the docs are one folder up. They are read while the site is built.
  outputFileTracingRoot: `${import.meta.dirname}/..`,
  turbopack: { root: `${import.meta.dirname}/..` },
  headers: async () => [
    {
      source: "/:path*",
      headers: [
        { key: "Content-Security-Policy", value: policy },
        { key: "X-Content-Type-Options", value: "nosniff" },
        { key: "Referrer-Policy", value: "strict-origin-when-cross-origin" },
        { key: "Permissions-Policy", value: "camera=(), microphone=(), geolocation=()" },
      ],
    },
  ],
};

export default config;
