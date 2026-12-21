/** Buy one thing: `node examples/buy.ts http://127.0.0.1:8500/weather`. */

import { PaymentStopped, Tillkeeper } from "../src/index.ts";

const { TILLKEEPER_URL, TILLKEEPER_KEY, TILLKEEPER_SIGNER_URL } = process.env;
const address = process.argv[2];
if (!TILLKEEPER_URL || !TILLKEEPER_KEY || !TILLKEEPER_SIGNER_URL || !address) {
  throw new Error("Set TILLKEEPER_URL, TILLKEEPER_KEY and TILLKEEPER_SIGNER_URL, and give a URL");
}
const keeper = new Tillkeeper({
  url: TILLKEEPER_URL,
  key: TILLKEEPER_KEY,
  signerUrl: TILLKEEPER_SIGNER_URL,
});
try {
  const reply = await keeper.fetch(address, {}, { task: "Try the TypeScript client" });
  console.log(await reply.text());
} catch (error) {
  if (!(error instanceof PaymentStopped)) throw error;
  console.log(error.message);
}
