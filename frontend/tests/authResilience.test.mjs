import assert from "node:assert/strict";
import {
  isAuthFailureError,
  isTransientServerError,
  retryOnTransientError,
} from "../src/lib/authResilience.ts";

// 1. Auth failures (401/403) MUST be classified as auth failures, NOT transient.
assert.equal(isAuthFailureError({ response: { status: 401 } }), true);
assert.equal(isAuthFailureError({ response: { status: 403 } }), true);
assert.equal(isTransientServerError({ response: { status: 401 } }), false);
assert.equal(isTransientServerError({ response: { status: 403 } }), false);

// 2. Timeouts / network / 5xx MUST be transient, NOT auth failures.
for (const err of [
  { code: "ECONNABORTED", message: "timeout of 60000ms exceeded" },
  { code: "ERR_NETWORK", message: "Network Error" },
  { response: { status: 502 } },
  { response: { status: 503 } },
  { response: { status: 504 } },
]) {
  assert.equal(isAuthFailureError(err), false);
  assert.equal(isTransientServerError(err), true);
}

// 3. Transient cold-start failures retry, trigger onSlow, and eventually succeed.
let attempts = 0;
let slowCount = 0;
const delays = [];
const res = await retryOnTransientError(
  async () => {
    attempts += 1;
    if (attempts < 3) {
      throw { code: "ECONNABORTED", message: "timeout" };
    }
    return { id: "user-1" };
  },
  {
    maxRetries: 2,
    baseDelayMs: 100,
    slowThresholdMs: 5000,
    onSlow: () => {
      slowCount += 1;
    },
    sleep: async (ms) => {
      delays.push(ms);
    },
  }
);
assert.deepEqual(res, { id: "user-1" });
assert.equal(attempts, 3);
assert.deepEqual(delays, [100, 200]);
assert.equal(slowCount >= 2, true);

// 4. Genuine 401 MUST NOT be retried!
let authAttempts = 0;
await assert.rejects(
  () =>
    retryOnTransientError(
      async () => {
        authAttempts += 1;
        throw { response: { status: 401 } };
      },
      { maxRetries: 2, sleep: async () => {} }
    ),
  (e) => e.response?.status === 401
);
assert.equal(authAttempts, 1);

console.log("AUTH_RESILIENCE_TESTS: 4/4 PASSED");
