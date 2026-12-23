import { KeeperError } from "../../../lib/keeper.ts";
import { play } from "../../../lib/playground.ts";

export const dynamic = "force-dynamic";

const MOST_BYTES = 3_000_000;
const SECONDS = 90;

/** Pass a visitor's payments on, and the report back. Nothing is saved on the way. */
export async function POST(request: Request) {
  const answer = (message: string, status: number) => Response.json({ message }, { status });
  // Another website cannot send this type without asking our server first. We never say yes.
  if (!request.headers.get("content-type")?.startsWith("application/json")) {
    return answer("Send JSON.", 415);
  }
  const text = await readUpTo(MOST_BYTES, request);
  if (text === null) return answer("This file is too large.", 413);
  try {
    const report = await play("/reports", JSON.parse(text), SECONDS);
    return Response.json(report, { headers: { "Cache-Control": "no-store" } });
  } catch (error) {
    if (error instanceof SyntaxError) return answer("We cannot read this.", 400);
    if (error instanceof KeeperError) return answer(error.message, 400);
    throw error;
  }
}

/** Read the body, and stop as soon as it is too large. The sender may lie about the size. */
async function readUpTo(most: number, request: Request): Promise<string | null> {
  if (Number(request.headers.get("content-length")) > most) return null;
  const parts: Uint8Array[] = [];
  let size = 0;
  for await (const part of request.body ?? []) {
    size += part.length;
    if (size > most) return null;
    parts.push(part);
  }
  return Buffer.concat(parts).toString("utf8");
}
