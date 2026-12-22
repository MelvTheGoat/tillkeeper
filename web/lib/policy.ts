/** What a browser may load on our pages: only our own files. */
export const POLICY = [
  "default-src 'self'",
  // Next.js puts small scripts into each page. Pages that show what visitors wrote are stricter:
  // see proxy.server.ts.
  "script-src 'self' 'unsafe-inline'",
  "style-src 'self' 'unsafe-inline'",
  "img-src 'self' data:",
  "object-src 'none'",
  "base-uri 'none'",
  "form-action 'self'",
];
