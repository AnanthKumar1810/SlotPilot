import test from "node:test";
import assert from "node:assert/strict";
import { localMic } from "./local.js";

// Simulate AudioWorklet and decoder boundaries. Real capture/queue/WAV code runs.
async function harness(t) {
  let node,
    transcript = "",
    next = { text: "yes" },
    requests = 0;
  const events = [];
  const saved = [];
  function stub(obj, key, value) {
    const before = Object.getOwnPropertyDescriptor(obj, key);
    saved.push(() =>
      before ? Object.defineProperty(obj, key, before) : delete obj[key],
    );
    Object.defineProperty(obj, key, { value, configurable: true });
  }
  stub(
    globalThis,
    "Worker",
    class {
      constructor() {
        queueMicrotask(() => this.onmessage({ data: { event: "ready" } }));
      }
      postMessage({ op, id }) {
        if (op === "final")
          queueMicrotask(() =>
            this.onmessage({
              data: { event: "result", id, result: { text: transcript } },
            }),
          );
      }
    },
  );
  stub(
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
  stub(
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
  stub(navigator, "mediaDevices", {
    async getUserMedia() {
      return { getAudioTracks: () => [{}], getTracks: () => [] };
    },
  });
  stub(globalThis, "fetch", async (url, opts) => {
    assert.equal(url, "/review/voice");
    assert.equal(opts.body.type, "audio/wav");
    ++requests;
    return new Response(JSON.stringify(next), { status: next.status || 200 });
  });
  const device = localMic({
    token: "guest.test",
    awake: () => true,
    wake: /hey slot pilot/i,
    meter() {},
    status() {},
    failure: (m) => events.push("fatal:" + m),
  });
  const rec = new device.Recognizer();
  t.after(() => {
    rec.abort();
    device.close();
    for (const reset of saved.reverse()) reset();
  });
  rec.onresult = (e) => {
    const last = e.results.at(-1);
    if (last.isFinal) events.push(last[0].transcript);
  };
  rec.onunclear = () => events.push("repeat");
  rec.onspeechstart = () => {};
  rec.onspeechend = () => {};
  await new Promise((resolve) => {
    rec.onstart = resolve;
    rec.start();
  });
  const frame = (amp) =>
    node.port.onmessage({
      data: Float32Array.from(
        { length: 512 },
        (_, i) => amp * Math.sin(i * 0.09),
      ),
    });
  return {
    events,
    requests: () => requests,
    frame,
    async clip(n, heard = "", response = { text: "yes" }, amp = 0.08) {
      transcript = heard;
      next = response;
      for (let i = 0; i < n; i++) frame(amp);
      for (let i = 0; i < 32; i++) frame(0);
      await new Promise((resolve) => setImmediate(resolve));
    },
  };
}
test("ignore a brief unrecognized sound, retain a short answer", async (t) => {
  const mic = await harness(t);
  await mic.clip(3, "", { status: 422, code: "unclear_speech" });
  assert.equal(mic.requests(), 0);
  await mic.clip(6, "yes");
  assert.deepEqual(mic.events, ["yes"]);
});
test("a provider failure cannot authorize a pending booking or kill the microphone", async (t) => {
  const mic = await harness(t);
  for (const status of [422, 502, 504]) await mic.clip(10, "yes", { status });
  await mic.clip(9, "no", { text: "no" });
  assert.deepEqual(mic.events, ["repeat", "repeat", "repeat", "no"]);
});
test("a quiet answer reaches transcription", async (t) => {
  const mic = await harness(t);
  await mic.clip(10, "yes", { text: "yes" }, 0.009);
  assert.deepEqual(mic.events, ["yes"]);
});

test("a second speech segment prevents a partial command being sent", async (t) => {
  const { handsFree } = await import("./wake.js");
  t.mock.timers.enable({ apis: ["setTimeout", "setInterval"] });
  let mic;
  const requests = [];
  const doc = { addEventListener() {} };
  const win = {
    addEventListener() {},
    SpeechRecognition: class {
      start() {
        mic = this;
        this.onstart();
      }
      abort() {}
    },
  };
  globalThis.window = win;
  globalThis.document = doc;
  t.after(() => {
    delete globalThis.window;
    delete globalThis.document;
  });
  const listener = handsFree({
    prompt: {
      placeholder: "",
      value: "",
      maxLength: 700,
      addEventListener() {},
    },
    bar: { classList: { toggle() {} } },
    label: {},
    stopButton: {},
    toast() {},
    converse: async (text) => {
      requests.push(text);
      return "Reviewed";
    },
  });
  listener.start("en-IN", "guest.test", "browser");
  const results = [];
  function say(transcript) {
    results.push(Object.assign([{ transcript }], { isFinal: true }));
    mic.onresult({ results });
    mic.onspeechend();
  }
  say("hey slot pilot schedule a meeting at");
  t.mock.timers.tick(1000);
  mic.onspeechstart();
  t.mock.timers.tick(4500);
  assert.deepEqual(requests, []);
  say("three tomorrow");
  t.mock.timers.tick(1500);
  assert.deepEqual(requests, ["schedule a meeting at three tomorrow"]);
  listener.stop();
});

test("a quiet two-syllable decision survives an internal pause", async (t) => {
  const mic = await harness(t);
  for (const amp of [0.02, 0.025, 0.015, 0, 0, 0, 0, 0.015, 0.02])
    mic.frame(amp);
  await mic.clip(0, "vaddu", { text: "vaddu" });
  assert.equal(mic.requests(), 1);
  assert.deepEqual(mic.events, ["vaddu"]);
});
