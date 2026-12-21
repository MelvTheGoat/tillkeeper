# Tillkeeper client for TypeScript

Checks every x402 payment with Tillkeeper before it is signed. It has no wallet key. It runs on Node.js 22.18 or newer, not in a browser, because an agent's key must not be in a web page.

It is not on npm yet. Build it from a copy of this repo:

```bash
npm ci && npm run build
```

[How to use it](../../docs/x402.md). There is a short example in [`examples/buy.ts`](examples/buy.ts).
