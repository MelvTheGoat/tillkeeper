import { BASE } from "./plain.ts";

/**
 * Where this website is, such as `https://example.com`. Search engines and chat apps need the full
 * address of a page and of its picture. Without it, we leave those out.
 */
const ADDRESS = process.env.SITE_ADDRESS;

export const SITE = ADDRESS ? new URL(`${BASE}/`, ADDRESS) : undefined;
