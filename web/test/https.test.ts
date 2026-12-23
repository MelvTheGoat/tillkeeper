import assert from "node:assert/strict";
import { test } from "node:test";
import { isPrivateWay } from "../lib/https.ts";

test("a password needs HTTPS, except on the machine itself", () => {
  for (const host of ["localhost:3300", "127.0.0.1:3300", "127.0.0.1", "[::1]:3300"]) {
    assert.ok(isPrivateWay(host, null), host);
  }
  assert.ok(isPrivateWay("keeper.example", "https"));
  for (const host of [
    "keeper.example",
    "localhost.example",
    "127.0.0.1.example:80",
    "10.0.0.5",
    "",
    null,
  ]) {
    assert.ok(!isPrivateWay(host, null), String(host));
    assert.ok(!isPrivateWay(host, "http"), String(host));
  }
});
