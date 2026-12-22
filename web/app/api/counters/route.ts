import { watch } from "../../../lib/playground.ts";

export const dynamic = "force-dynamic";
export const GET = () => watch("/counters");
