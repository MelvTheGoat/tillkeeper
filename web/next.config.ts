import type { NextConfig } from "next";
import { BASE, HAS_SERVER } from "./lib/plain.ts";
import { POLICY } from "./lib/policy.ts";

const config: NextConfig = {
  poweredByHeader: false,
  // The results and the docs are one folder up. They are read while the site is built.
  outputFileTracingRoot: `${import.meta.dirname}/..`,
  turbopack: { root: `${import.meta.dirname}/..` },
};

const withServer: NextConfig = {
  output: "standalone",
  // A page that needs a server has a name like page.server.tsx.
  pageExtensions: ["server.tsx", "server.ts", "tsx", "ts"],
  headers: async () => [
    {
      source: "/:path*",
      headers: [
        {
          key: "Content-Security-Policy",
          value: [...POLICY, "frame-ancestors 'none'"].join("; "),
        },
        { key: "X-Content-Type-Options", value: "nosniff" },
        // After one visit over HTTPS, the browser never uses anything else. It ignores this on HTTP.
        { key: "Strict-Transport-Security", value: "max-age=31536000" },
        { key: "Referrer-Policy", value: "strict-origin-when-cross-origin" },
        { key: "Permissions-Policy", value: "camera=(), microphone=(), geolocation=()" },
      ],
    },
  ],
};

/** Plain files, written to the folder `out`. The pages that need a server are left out. */
const plainFiles: NextConfig = {
  output: "export",
  basePath: BASE,
  trailingSlash: true,
  // A page like page.plain.tsx takes the place of one that needs a server.
  pageExtensions: ["plain.tsx", "tsx", "ts"],
};

export default { ...config, ...(HAS_SERVER ? withServer : plainFiles) };
