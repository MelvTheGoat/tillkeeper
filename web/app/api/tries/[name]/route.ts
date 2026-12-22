import { watch } from "../../../../lib/playground.ts";

export const dynamic = "force-dynamic";

/** How far a visitor's try is. Only that visitor knows its name. */
export async function GET(_: Request, { params }: { params: Promise<{ name: string }> }) {
  const { name } = await params;
  return watch(`/tries/${encodeURIComponent(name)}`, 0);
}
