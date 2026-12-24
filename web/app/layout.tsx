import "@fontsource-variable/host-grotesk/wght.css";
import "@fontsource/hedvig-letters-serif/latin-400.css";
import "@fontsource/ibm-plex-mono/latin-400.css";
import "./globals.css";
import type { Metadata, Viewport } from "next";
import Link from "next/link";
import type { ReactNode } from "react";
import { Nav } from "../components/Nav.tsx";
import { SOURCE } from "../lib/links.ts";
import { BASE, HAS_SERVER } from "../lib/plain.ts";
import { POLICY } from "../lib/policy.ts";
import { SITE } from "../lib/site.ts";

export const metadata: Metadata = {
  title: { default: "Tillkeeper: a check before your AI agent pays", template: "%s · Tillkeeper" },
  description:
    "Tillkeeper checks each payment of an AI agent before the money moves, and says allow, hold or block, with reasons.",
  metadataBase: SITE,
  alternates: { canonical: SITE && "./" }, // The address of the page itself.
  openGraph: {
    siteName: "Tillkeeper",
    type: "website",
    locale: "en",
    // Drawn by test/pictures.ts.
    images: SITE && {
      url: "/link.png",
      width: 1200,
      height: 630,
      alt: "Tillkeeper. A check before your AI agent pays. Allow, hold or block, with reasons.",
    },
  },
  twitter: { card: "summary_large_image" },
};

export const viewport: Viewport = {
  themeColor: "#ece3d0",
};

export default function Layout({ children }: { children: ReactNode }) {
  return (
    <html lang="en">
      {/* Without a server, nobody can send this as a header. */}
      {!HAS_SERVER && (
        <head>
          <meta httpEquiv="Content-Security-Policy" content={POLICY.join("; ")} />
        </head>
      )}
      <body>
        <a className="skip" href="#content">
          Skip to the content
        </a>
        <header className="top">
          <Link className="name" href="/">
            <Mark />
            Tillkeeper
          </Link>
          <Nav />
        </header>
        <main id="content">{children}</main>
        <footer className="bottom">
          <div className="wide">
            <span>Test money only. Nothing here can spend real money.</span>
            <a href={SOURCE}>Source code</a>
            <Link href="/docs/glossary">Glossary</Link>
            <Link href="/docs/privacy">Privacy</Link>
            <a href={`${BASE}/llms.txt`}>llms.txt, for AI tools</a>
          </div>
        </footer>
      </body>
    </html>
  );
}

/** A receipt from a till. */
function Mark() {
  return (
    <svg width="20" height="23" viewBox="0 0 22 25" aria-hidden="true">
      <path fill="currentColor" d="M1 1h20v23l-3.3-2-3.4 2-3.3-2-3.3 2-3.4-2L1 24z" />
    </svg>
  );
}
