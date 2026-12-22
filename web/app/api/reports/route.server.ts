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
  if (Number(request.headers.get("content-length") ?? Number.NaN) > MOST_BYTES) {
    return answer("This file is too large.", 413);
  }
  const text = await request.text();
  if (text.length > MOST_BYTES) return answer("This file is too large.", 413);
  try {
    const report = await play("/reports", JSON.parse(text), SECONDS);
    return Response.json(report, { headers: { "Cache-Control": "no-store" } });
  } catch (error) {
    if (error instanceof SyntaxError) return answer("We cannot read this.", 400);
    if (error instanceof KeeperError) return answer(error.message, 400);
    throw error;
  }
}
