/**
 * Can nobody on the way read what a person types here? That needs HTTPS, except on the machine
 * itself. The part of the setup that ends HTTPS tells us in the header `X-Forwarded-Proto`.
 */
export function isPrivateWay(host: string | null, protocol: string | null): boolean {
  if (protocol === "https") return true;
  const name = (host ?? "").replace(/:\d+$/, "").toLowerCase();
  return ["localhost", "127.0.0.1", "[::1]"].includes(name);
}
