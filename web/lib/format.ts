/** Write a share as a percentage, without digits that say more than we know. */
export function percent(share: number): string {
  const value = share * 100;
  return `${value > 0 && value < 9.95 ? value.toFixed(1) : Math.round(value)}%`;
}

/** Write an amount in dollars. Small amounts keep the digits that matter. */
export function dollars(amount: number): string {
  const size = Math.abs(amount);
  const digits = size >= 100 ? 0 : size >= 0.095 || size === 0 ? 2 : size >= 0.0095 ? 3 : 4;
  let text = size.toLocaleString("en-US", {
    minimumFractionDigits: Math.min(digits, 2),
    maximumFractionDigits: digits,
  });
  if (size > 0 && Number(text.replaceAll(",", "")) === 0) text = "0.0001 or less";
  return `${amount < 0 ? "-" : ""}$${text}`;
}

/** Write a length of time in the two largest units that fit. */
export function duration(seconds: number): string {
  const units: [number, string][] = [
    [86_400, "day"],
    [3_600, "hour"],
    [60, "minute"],
    [1, "second"],
  ];
  const [size, name] = units.find(([length]) => seconds >= length) ?? [1, "second"];
  const count = Math.round(seconds / size);
  return `${count} ${name}${count === 1 ? "" : "s"}`;
}

/** Write an amount in the owner's currency, with the digits that matter. */
export function money(amount: string, currency = "USD"): string {
  return currency === "USD" ? dollars(Number(amount)) : `${Number(amount)} ${currency}`;
}

/** Write a point in time for people. The server does not know their time zone, so we say ours. */
export function moment(time: string): string {
  const text = new Date(time).toLocaleString("en-GB", {
    day: "numeric",
    month: "short",
    hour: "2-digit",
    minute: "2-digit",
    timeZone: "UTC",
  });
  return `${text} UTC`;
}

/**
 * Show characters that a person cannot see, or that turn text around.
 *
 * A seller could use them to make a name or an address look like another one. Line ends stay.
 */
export function plain(text: string): string {
  return text.replace(/(?!\n)[\p{Cc}\p{Cf}\p{Co}\p{Cn}]/gu, "\u{fffd}");
}

/** Shorten a wallet address. The start and the end are not enough to compare two of them. */
export function shortAddress(address: string): string {
  return /^0x[0-9a-fA-F]{40}$/.test(address)
    ? `${address.slice(0, 10)}...${address.slice(-8)}`
    : address;
}
