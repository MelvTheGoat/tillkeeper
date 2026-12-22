/** Check every x402 payment with Tillkeeper before it is signed. */

import { randomBytes } from "node:crypto";
import { setTimeout as sleep } from "node:timers/promises";
import { type PaymentPolicy, x402Client } from "@x402/core/client";
import type {
  PaymentPayload,
  PaymentRequired,
  PaymentRequirements,
  SchemeNetworkClient,
} from "@x402/core/types";
import { wrapFetchWithPayment } from "@x402/fetch";

const BASE_SEPOLIA = "eip155:84532";
const TEST_USDC = "0x036CbD53842c5426634e7929541eC2318f3dCF7e";
const LONGEST_TEXT = 4000;
/** How many unfinished payments to remember, so that a retry continues the same one. */
const REMEMBER = 1000;
const TIMEOUT_MS = 10_000;
/** How long to wait before we ask for a fresh allowance. */
const RENEW_ALLOWANCE_MS = 600_000;
const FROM_ALLOWANCE =
  "Tillkeeper could not be reached, so this came from the owner's allowance for known payees.";

export type PayeeSource = "user" | "known_list" | "tool_result" | "web_page" | "unknown";
export type Outcome =
  "delivered" | "not_delivered" | "worse_than_agreed" | "refunded" | "payment_failed";

/** What Tillkeeper answered. The approval token is left out. */
export interface Decision {
  decision: "allow" | "hold" | "block";
  decision_id: string;
  reasons: { code: string; text: string }[];
  next_step: { action: string; check_again_at?: string | null; max_amount?: string | null };
  [more: string]: unknown;
}

/** What your program says about a payment. */
export interface About {
  /** What the human asked for. */
  task?: string;
  /** Where the payee came from. */
  payeeSource?: PayeeSource;
  /** With your own key, one payment is made at most once, even if your program restarts. */
  retryKey?: string;
  /**
   * The price that the agent expects, in the smallest unit of the token. If the owner's policy has
   * a limit for it, a much higher price waits for a person.
   */
  quotedAmount?: string;
}

export interface Settings {
  url: string;
  key: string;
  signerUrl: string;
  /** How long to wait when a payment is held. By default we do not wait. */
  waitForPersonMs?: number;
  /** Used for every request. Replace it in tests. */
  fetch?: typeof globalThis.fetch;
}

/** Nothing was paid. */
export class CannotPay extends Error {
  override name = "CannotPay";
  readonly code: string | undefined;

  constructor(message: string, code?: string) {
    super(message);
    this.code = code;
  }
}

/** Tillkeeper or the signer cannot be reached. Nobody said no. */
export class NoAnswer extends CannotPay {
  override name = "NoAnswer";
}

/** A person said yes, but it took a while. We ask the seller for the price again. */
class PriceTooOld extends CannotPay {
  readonly approved: Approved;

  constructor(approved: Approved) {
    super("A person said yes, but the price may be old. Ask the seller again.");
    this.approved = approved;
  }
}

/** Tillkeeper did not allow the payment. See `decision` for the reasons. */
export class PaymentStopped extends CannotPay {
  override name = "PaymentStopped";
  readonly decision: Decision;

  constructor(decision: Decision) {
    super(`${decision.decision}: ${decision.reasons.map((r) => r.text).join(" ")}`);
    this.decision = decision;
  }
}

/** The answer is no. Trying the same payment again will not help. */
export class PaymentBlocked extends PaymentStopped {
  override name = "PaymentBlocked";
}

/** A person must say yes first. Try the same request again later to go on with it. */
export class PaymentHeld extends PaymentStopped {
  override name = "PaymentHeld";
}

interface Answer {
  decision: Decision;
  token: string | undefined;
}

/** What we asked Tillkeeper about. */
interface Asked {
  payee: string;
  amount: string;
  asset: string;
  network: string;
  resource: string | undefined;
  task: string | undefined;
  payee_source: PayeeSource;
  quoted_amount: string | undefined;
  note: string | undefined;
}

interface Approved {
  payment: Asked;
  retryKey: string;
  /** Empty while we have only the allowance. */
  answer?: Answer;
}

/** What one request is about, and the first thing that went wrong in it. */
interface Purchase extends About {
  address?: string;
  problem?: unknown;
  /** We can get the price again. */
  canAskAgain?: boolean;
  /** A person said yes to this, and now we have a fresh price. */
  late?: Approved;
}

/** Say if a new price is for the same order, and not higher. */
function fits(now: Asked, before: Asked): boolean {
  const order = (asked: Asked) => JSON.stringify({ ...asked, amount: "", note: "" });
  return order(now) === order(before) && BigInt(now.amount) <= BigInt(before.amount);
}

/** Keep the offers that our signer can sign: exact amounts, paid with a signed transfer. */
const canSign: PaymentPolicy = (_version, offers) =>
  offers.filter(
    (offer) =>
      offer.scheme === "exact" && (offer.extra?.assetTransferMethod ?? "eip3009") === "eip3009",
  );

function readAnswer(data: Record<string, unknown>): Answer {
  const { approval_token: token, ...decision } = data as unknown as Decision & {
    approval_token?: string | null;
  };
  if (!Array.isArray(decision.reasons) || typeof decision.decision_id !== "string") {
    throw new CannotPay("Tillkeeper gave an answer we cannot read");
  }
  return { decision: decision as Decision, token: token ?? undefined };
}

/** Connects an agent to Tillkeeper. */
export class Tillkeeper {
  readonly #settings: Settings;
  readonly #fetch: typeof globalThis.fetch;
  #me: Record<string, unknown> | undefined;
  #unfinished: { same: string; retryKey: string }[] = [];
  /** Payees for which the last answer was not a yes. The allowance is not for them. */
  readonly #doubtful = new Set<string>();
  #allowance: string | undefined;
  #renewAt = Number.NEGATIVE_INFINITY;

  constructor(settings: Settings) {
    this.#settings = settings;
    this.#fetch = settings.fetch ?? globalThis.fetch;
  }

  /** Like the normal `fetch`, but it pays when a seller asks and Tillkeeper allows it. */
  async fetch(input: string | URL, init?: RequestInit, about: About = {}): Promise<Response> {
    const first: Purchase = { ...about, canAskAgain: true };
    try {
      return await this.#pay(input, init, first);
    } catch (error) {
      if (!(error instanceof PriceTooOld)) throw error;
      return await this.#pay(input, init, { ...about, late: error.approved });
    }
  }

  async #pay(
    input: string | URL,
    init: RequestInit | undefined,
    purchase: Purchase,
  ): Promise<Response> {
    purchase.address = new URL(input).href;
    const client = this.#attach(new x402Client(), purchase);
    // x402 has its own limit of 1 dollar for each payment. Here the owner's policy decides.
    client.setSpendControls(false);
    const ask: typeof globalThis.fetch = async (request, options) => {
      const reply = await this.#fetch(request, options);
      // If the seller sent us on to another address, that one is asking for the money.
      if (reply.status === 402 && reply.url) purchase.address = reply.url;
      return reply;
    };
    try {
      return await wrapFetchWithPayment(ask, client)(input, init);
    } catch (error) {
      throw purchase.problem ?? error;
    }
  }

  /** Add the check to an x402 client that you already have. */
  attach(client: x402Client, about: About = {}): x402Client {
    return this.#attach(client, { ...about });
  }

  /** See what this agent may still spend. */
  budget(): Promise<Record<string, unknown>> {
    return this.#call("GET", "/v1/budget");
  }

  /** Say what happened after a payment. */
  async report(decisionId: string, outcome: Outcome): Promise<void> {
    await this.#call("POST", `/v1/decisions/${decisionId}/outcome`, { outcome });
  }

  #attach(client: x402Client, purchase: Purchase): x402Client {
    const approved = new WeakMap<PaymentRequirements, Approved>();
    const unreported = new WeakMap<PaymentPayload, string>();
    const scheme: SchemeNetworkClient = {
      scheme: "exact",
      findDefaultAsset: (asset, network) =>
        network === BASE_SEPOLIA && asset.toLowerCase() === TEST_USDC.toLowerCase()
          ? { asset: TEST_USDC, decimals: 6, symbol: "USDC" }
          : undefined,
      createPaymentPayload: async (x402Version, offer) => {
        const approval = approved.get(offer);
        try {
          return { x402Version, payload: await this.#sign(offer, approval) };
        } catch (error) {
          purchase.problem = error;
          throw error;
        }
      },
    };
    client.register(BASE_SEPOLIA, scheme);
    client.registerPolicy(canSign);
    client.onBeforePaymentCreation(async ({ paymentRequired, selectedRequirements }) => {
      try {
        const approval = await this.#approve(paymentRequired, selectedRequirements, purchase);
        approved.set(selectedRequirements, approval);
      } catch (error) {
        purchase.problem = error;
        throw error;
      }
    });
    client.onAfterPaymentCreation(async ({ selectedRequirements, paymentPayload }) => {
      const id = approved.get(selectedRequirements)?.answer?.decision.decision_id;
      approved.delete(selectedRequirements);
      if (id !== undefined) unreported.set(paymentPayload, id);
    });
    client.onPaymentResponse(async ({ paymentPayload, delivered, settleResponse }) => {
      const id = unreported.get(paymentPayload);
      if (id === undefined) return;
      unreported.delete(paymentPayload);
      const outcome = delivered
        ? "delivered"
        : settleResponse?.success
          ? "not_delivered"
          : "payment_failed";
      // The payment is already made, so a failed report changes nothing.
      await this.report(id, outcome).catch(() => undefined);
    });
    return client;
  }

  async #approve(
    required: PaymentRequired,
    offer: PaymentRequirements,
    purchase: Purchase,
  ): Promise<Approved> {
    const payment: Asked = {
      payee: offer.payTo,
      amount: offer.amount,
      asset: offer.asset,
      network: offer.network,
      resource: purchase.address ?? required.resource?.url,
      task: purchase.task?.slice(0, LONGEST_TEXT) || undefined,
      payee_source: purchase.payeeSource ?? "unknown",
      quoted_amount: purchase.quotedAmount,
      note: required.resource?.description?.slice(0, LONGEST_TEXT) || undefined,
    };
    if (purchase.late && fits(payment, purchase.late.payment)) return purchase.late;
    const retryKey =
      purchase.retryKey ?? this.#takeUnfinished(payment) ?? randomBytes(16).toString("hex");
    const payee = payment.payee.toLowerCase();
    let first: Answer;
    let answer: Answer;
    try {
      this.#me ??= await this.#call("GET", "/v1/me");
      const body = { ...this.#me, ...payment, retry_key: retryKey };
      first = readAnswer(await this.#call("POST", "/v1/checks", body));
      this.#doubtful.add(payee);
      await this.#renewAllowance();
      answer = await this.#waitForPerson(first);
    } catch (error) {
      if (error instanceof NoAnswer && this.#allowance && !this.#doubtful.has(payee)) {
        return { payment, retryKey };
      }
      this.#remember(payment, retryKey);
      throw error;
    }
    if (answer.decision.decision === "hold") {
      this.#remember(payment, retryKey);
      throw new PaymentHeld(answer.decision);
    }
    if (answer.decision.decision !== "allow" || !answer.token) {
      throw new PaymentBlocked(answer.decision);
    }
    this.#doubtful.delete(payee);
    const approved = { payment, retryKey, answer };
    if (first.decision.decision === "hold" && purchase.canAskAgain) throw new PriceTooOld(approved);
    return approved;
  }

  /** Get a fresh allowance now and then, while Tillkeeper can be reached. */
  async #renewAllowance(): Promise<void> {
    if (performance.now() < this.#renewAt) return;
    this.#renewAt = performance.now() + RENEW_ALLOWANCE_MS;
    const reply = await this.#call("GET", "/v1/allowance").catch(() => undefined);
    if (reply) this.#allowance = typeof reply.allowance === "string" ? reply.allowance : undefined;
  }

  async #waitForPerson(first: Answer): Promise<Answer> {
    const end = performance.now() + (this.#settings.waitForPersonMs ?? 0);
    let answer = first;
    while (answer.decision.decision === "hold") {
      const left = end - performance.now();
      if (left <= 0) break;
      const again = Date.parse(answer.decision.next_step.check_again_at ?? "") - Date.now();
      await sleep(Math.min(Math.max(again || 0, 1000), left));
      answer = readAnswer(await this.#call("GET", `/v1/decisions/${answer.decision.decision_id}`));
    }
    return answer;
  }

  #remember(payment: Asked, retryKey: string): void {
    this.#unfinished.push({ same: JSON.stringify(payment), retryKey });
    this.#unfinished = this.#unfinished.slice(-REMEMBER);
  }

  /** Take the key of an earlier try. Two orders at the same time never get the same key. */
  #takeUnfinished(payment: Asked): string | undefined {
    const same = JSON.stringify(payment);
    const place = this.#unfinished.findIndex((entry) => entry.same === same);
    return place < 0 ? undefined : this.#unfinished.splice(place, 1)[0]?.retryKey;
  }

  async #sign(offer: PaymentRequirements, approved?: Approved): Promise<Record<string, unknown>> {
    if (!approved) throw new CannotPay("This payment was not checked");
    const payment = {
      network: offer.network,
      asset: offer.asset,
      payee: offer.payTo,
      amount: offer.amount,
      resource: approved.payment.resource ?? null,
      max_timeout_seconds: offer.maxTimeoutSeconds,
      retry_key: approved.retryKey,
    };
    const url = `${this.#settings.signerUrl.replace(/\/$/, "")}/sign`;
    if (approved.answer) {
      return this.#send("The signer", url, "POST", {}, { token: approved.answer.token, payment });
    }
    try {
      const body = { allowance: this.#allowance, payment };
      const signed = await this.#send("The signer", url, "POST", {}, body);
      const { nonce } = signed.authorization as { nonce: string };
      const decision: Decision = {
        decision: "allow",
        decision_id: `dec_${nonce.slice(2, 26)}`,
        reasons: [{ code: "from_allowance", text: FROM_ALLOWANCE }],
        next_step: { action: "pay" },
        scored_by: "allowance",
      };
      approved.answer = { decision, token: undefined };
      return signed;
    } catch (error) {
      this.#remember(approved.payment, approved.retryKey);
      throw error;
    }
  }

  #call(method: string, path: string, body?: unknown): Promise<Record<string, unknown>> {
    const url = this.#settings.url.replace(/\/$/, "") + path;
    const headers = { Authorization: `Bearer ${this.#settings.key}` };
    return this.#send("Tillkeeper", url, method, headers, body);
  }

  /** Send a request. If anything goes wrong, nothing is paid. */
  async #send(
    who: string,
    url: string,
    method: string,
    headers: Record<string, string>,
    body?: unknown,
  ): Promise<Record<string, unknown>> {
    let reply: Response;
    let text: string;
    try {
      reply = await this.#fetch(url, {
        method,
        headers: { ...headers, "Content-Type": "application/json" },
        ...(body === undefined ? {} : { body: JSON.stringify(body) }),
        redirect: "error",
        signal: AbortSignal.timeout(TIMEOUT_MS),
      });
      text = await reply.text();
    } catch {
      throw new NoAnswer(`${who} did not answer`);
    }
    if (reply.status >= 500) {
      throw new NoAnswer(`${who} does not work right now: status ${reply.status}`);
    }
    try {
      const data = text ? JSON.parse(text) : {};
      if (reply.ok && typeof data === "object") return data;
      const { code, message, next_step, fields } = data.error;
      throw new CannotPay([message, next_step, ...fields].join(" "), code);
    } catch (error) {
      if (error instanceof CannotPay) throw error;
      throw new CannotPay(`${who} gave an answer we cannot read`);
    }
  }
}
