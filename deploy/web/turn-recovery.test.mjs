// Run with node --test deploy/web/turn-recovery.test.mjs. No network, browser or device.
import assert from "node:assert/strict";
import test from "node:test";
import { handsFree } from "./wake.js";
import { voiceDecision } from "./decision.js";
import { setTimeout as delay } from "node:timers/promises";
let worker, rawId, transcript;
const frameDuration = 32;
class Decoder {
  constructor() {
    worker = this;
    queueMicrotask(() => this.onmessage({ data: { event: "ready" } }));
  }
  postMessage({ op, id, guided }) {
    if (op === "start" && !guided) rawId = id;
    if (op === "final") {
      const text = transcript;
      queueMicrotask(() =>
        this.onmessage({ data: { event: "result", id, result: { text } } }),
      );
    }
  }
}
async function run(t) {
  let now = 1000,
    node;
  const messages = [],
    pending = [],
    actions = [],
    warnings = [];
  const proposal = { approval: { tool: "book_appointment" } };
  const label = {},
    prompt = {
      value: "",
      placeholder: "",
      maxLength: 700,
      addEventListener() {},
    };
  const sandbox = (obj, key, value) => {
    const old = Object.getOwnPropertyDescriptor(obj, key);
    Object.defineProperty(obj, key, { value, configurable: true });
    t.after(() =>
      old ? Object.defineProperty(obj, key, old) : delete obj[key],
    );
  };
  sandbox(globalThis, "Worker", Decoder);
  sandbox(
    globalThis,
    "AudioContext",
    class {
      state = "running";
      audioWorklet = { async addModule() {} };
      async resume() {}
      async close() {}
      createMediaStreamSource() {
        return { connect() {} };
      }
    },
  );
  sandbox(
    globalThis,
    "AudioWorkletNode",
    class {
      constructor() {
        node = this;
        this.port = {};
      }
      connect() {}
      disconnect() {}
    },
  );
  sandbox(navigator, "mediaDevices", {
    async getUserMedia() {
      return { getAudioTracks: () => [{}], getTracks: () => [] };
    },
  });
  sandbox(globalThis, "performance", { now: () => now });
  sandbox(globalThis, "window", { addEventListener() {} });
  sandbox(globalThis, "document", { addEventListener() {} });
  sandbox(globalThis, "fetch", async (url, opts) => {
    assert.equal(url, "/review/voice");
    return new Promise((resolve, reject) => {
      pending.push((text, status = 200) =>
        resolve(
          Response.json(
            status === 200 ? { text } : { code: "unclear_speech" },
            { status },
          ),
        ),
      );
      opts.signal?.addEventListener("abort", () =>
        reject(new DOMException("stopped", "AbortError")),
      );
    });
  });
  const listener = handsFree({
    label,
    prompt,
    bar: {
      style: { setProperty() {} },
      classList: { toggle() {}, remove() {} },
    },
    toast: (msg) => warnings.push(msg),
    stopButton: {},
    currentProposal: () => proposal,
    converse: async (text, cycle, recovered) => {
      messages.push(text);
      actions.push(voiceDecision(text, proposal, cycle, recovered));
      return "";
    },
  });
  t.after(() => listener.stop());
  listener.start("en-IN", "guest.test", "local");
  await delay(25);
  label.onclick();
  function partial(text) {
    worker.onmessage({
      data: { id: rawId, event: "partialresult", result: { partial: text } },
    });
  }
  function frames(n, amp) {
    for (let j = 0; j < n; j++) {
      now += frameDuration;
      node.port.onmessage({ data: new Float32Array(512).fill(amp) });
    }
  }
  function clip(phrase) {
    transcript = phrase;
    frames(14, 0.065);
    if (phrase) partial(phrase);
    frames(32, 0);
  }
  const advance = (ms) => (now += ms);
  const diagnostic = () =>
    JSON.stringify({
      messages,
      actions,
      requests: pending.length,
      display: prompt.value,
      label: label.textContent,
      warnings,
    });
  return {
    label,
    prompt,
    messages,
    actions,
    pending,
    partial,
    clip,
    frames,
    advance,
    diagnostic,
  };
}
const command = "schedule a meeting with Rahul tomorrow at three";
test("admitted follow-up still delivered once when STT returns 21 seconds later", async (t) => {
  const h = await run(t);
  h.clip(command);
  await delay(30);
  assert.equal(h.pending.length, 1, h.diagnostic());
  h.advance(21000);
  await delay(225);
  h.pending[0](command);
  await delay(800);
  assert.deepEqual(h.messages, [command], h.diagnostic());
  assert.equal(h.actions.includes("approve"), false, h.diagnostic());
});
for (const first of [command, "approve"]) {
  test(
    "queued unclear tail never submits or loses a valid final: " + first,
    async (t) => {
      const h = await run(t);
      h.clip(first);
      await delay(30);
      assert.equal(h.pending.length, 1, h.diagnostic());
      h.clip(""); // queued behind the in-flight transcription
      h.pending[0](first);
      await delay(50);
      assert.equal(h.pending.length, 2, h.diagnostic());
      h.pending[1]("", 422);
      await delay(1200);
      assert.deepEqual(h.messages, [], h.diagnostic());
      assert.equal(h.actions.includes("approve"), false, h.diagnostic());
      assert.equal(h.prompt.value.trim(), first, h.diagnostic());
    },
  );
}
test("uneven low fan noise after speech cannot block transcription for seven seconds", async (t) => {
  const h = await run(t);
  transcript = command;
  h.frames(14, 0.065);
  h.partial(command);
  for (let i = 0; i < 220; i++) h.frames(1, i % 2 ? 0.009 : 0.018);
  await delay(60);
  assert.equal(h.pending.length, 1, h.diagnostic());
});
test("soft continued words after loud approve cannot cause a clipped approval", async (t) => {
  const h = await run(t);
  transcript = "approve";
  h.frames(14, 0.095);
  h.partial("approve");
  for (let i = 0; i < 20; i++) {
    h.frames(1, i % 2 ? 0.009 : 0.018);
    if (i === 8) h.partial("approve but change");
    if (i === 16) h.partial("approve but change the time");
  }
  await delay(60);
  assert.equal(h.pending.length, 0, h.diagnostic());
  h.frames(28, 0);
  await delay(60);
  assert.equal(h.pending.length, 1, h.diagnostic());
  h.pending[0]("approve but change the time");
  await delay(700);
  assert.equal(h.actions.includes("approve"), false, h.diagnostic());
});

for (const phrase of ["I am approving", "I accept", "Accepted."]) {
  test("hands-free sends one terminal decision for " + phrase, async (t) => {
    const h = await run(t);
    h.clip(phrase);
    await delay(50);
    h.pending[0](phrase);
    await delay(1150);
    assert.deepEqual(h.actions, [phrase === "Accepted." ? "clarify" : "approve"], h.diagnostic());
  });
}

test("a correction arriving during the approval pause replaces the decision", async (t) => {
  const h = await run(t);
  h.clip("yes");
  await delay(50);
  h.pending[0]("yes");
  await delay(90);
  h.clip("but change it to one hour");
  await delay(50);
  h.pending[1]("but change it to one hour");
  await delay(1100);
  assert.deepEqual(
    h.messages,
    ["yes but change it to one hour"],
    h.diagnostic(),
  );
  assert.equal(h.actions.includes("approve"), false);
});
