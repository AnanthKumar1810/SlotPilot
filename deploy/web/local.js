import { pcmWav } from "./voice.js";

let modelPromise;
function getModel() {
  if (!modelPromise)
    modelPromise = new Promise((resolve, reject) => {
      const worker = new Worker("/assets/decoder.js");
      const timeout = setTimeout(fail, 90000);
      function fail() {
        clearTimeout(timeout);
        worker.terminate();
        modelPromise = null;
        reject(Error("Speech download failed. Retry or use browser speech."));
      }
      worker.onerror = fail;
      const sessions = new Map();
      class Decoder {
        constructor() {
          this.id = crypto.randomUUID();
          this.handlers = {};
          sessions.set(this.id, this);
          this.post("start");
        }
        post(op, frame) {
          worker.postMessage({ op, id: this.id, frame });
        }
        acceptWaveformFloat(frame) {
          this.post("audio", frame);
        }
        retrieveFinalResult() {
          this.post("final");
        }
        remove() {
          this.post("remove");
          sessions.delete(this.id);
        }
        on(event, callback) {
          this.handlers[event] = callback;
        }
      }
      worker.onmessage = ({ data }) => {
        if (data.event === "failure") return fail();
        if (data.event === "ready") {
          clearTimeout(timeout);
          resolve({ KaldiRecognizer: Decoder });
          return;
        }
        sessions.get(data.id)?.handlers[data.event]?.(data);
      };
    });
  return modelPromise;
}

export function localMic({ token, awake, wake, status, failure, meter }) {
  const ctx = new AudioContext({ sampleRate: 16000 });
  const unlocked = ctx.resume();
  let stream,
    node,
    model,
    receiver,
    closed = false;
  const ready = (async () => {
    await unlocked;
    status("Loading speech · 47 MB first use…");
    model = await getModel();
    if (closed) return;
    status("Allow microphone access…");
    await ctx.audioWorklet.addModule("/assets/frames.js");
    if (closed) return;
    stream = await navigator.mediaDevices.getUserMedia({
      audio: {
        channelCount: 1,
        echoCancellation: true,
        noiseSuppression: true,
        autoGainControl: true,
      },
    });
    if (closed) {
      stream.getTracks().forEach((t) => t.stop());
      return;
    }
    stream.getAudioTracks()[0].onended = () => {
      if (!closed) failure("Microphone disconnected. Re-enable hands-free.");
    };
    node = new AudioWorkletNode(ctx, "slotpilot-frames");
    ctx.createMediaStreamSource(stream).connect(node);
    node.connect(ctx.destination);
    node.port.onmessage = ({ data }) => receiver?.(data);
    if (ctx.state !== "running")
      throw Error("Audio suspended. Click Enable hands-free again.");
  })();
  function close() {
    closed = true;
    receiver = null;
    node?.disconnect();
    stream?.getTracks().forEach((t) => t.stop());
    ctx.close().catch(() => {});
  }
  // Match the event shape used by the existing turn manager.
  class Recognizer {
    local = true;
    start() {
      this.controller = new AbortController();
      ready
        .then(() => {
          if (!closed && !this.controller.signal.aborted) this.capture();
        })
        .catch((e) => {
          if (!closed)
            failure(
              e.name === "NotAllowedError"
                ? "Allow microphone access in the address bar and retry."
                : e.message,
            );
        });
    }
    abort() {
      this.controller.abort();
      receiver = null;
      this.decoder?.remove();
      this.decoder = null;
    }
    capture() {
      const signal = this.controller.signal;
      let blocks = [],
        pre = [],
        quiet = 0,
        loud = 0,
        active = false,
        waiting = false,
        noise = 0.002;
      let finalized = "",
        last = "",
        results = [];
      const emit = (text, final) => {
        if (signal.aborted) return;
        const entry = Object.assign([{ transcript: text }], { isFinal: final });
        this.onresult({ results: [...results, entry] });
        if (final) results.push(entry);
      };
      const finish = async () => {
        if (waiting || signal.aborted) return;
        waiting = true;
        const local = finalized.trim() || last;
        let text = local;
        const match = wake.exec(local);
        try {
          if (token && (awake() || match)) {
            status("Transcribing…");
            const samples = new Float32Array(blocks.length * 512);
            blocks.forEach((b, i) => samples.set(b, i * 512));
            const response = await fetch("/review/voice", {
              method: "POST",
              body: pcmWav(samples),
              headers: {
                Authorization: "Bearer " + token,
                "Content-Type": "audio/wav",
              },
              signal: AbortSignal.any([signal, AbortSignal.timeout(18000)]),
              redirect: "error",
            });
            if (!response.ok)
              throw Error(
                "Speech request failed (" +
                  response.status +
                  "). Check live access or try demo mode.",
              );
            text = (await response.json()).text;
            if (!awake() && match && !wake.test(text)) {
              // Never infer a wake phrase from an arbitrary cloud transcript.
              if (!local.slice(match.index + match[0].length).trim())
                text = "hey slot pilot";
              else text = local;
            }
          }
          if (signal.aborted) return;
          status("");
          emit(text, true);
          this.onspeechend();
          if (!awake() && !match)
            status("Wake phrase missed · Tap to wake", 2200);
        } catch (e) {
          if (!signal.aborted) failure(e.message);
          return;
        }
        if (signal.aborted) return;
        blocks = [];
        active = false;
        quiet = loud = 0;
        waiting = false;
        finalized = last = "";
        this.decoder.remove();
        setup();
      };
      const setup = () => {
        const r = (this.decoder = new model.KaldiRecognizer(16000));
        r.on("partialresult", (d) => {
          if (this.decoder !== r || waiting) return;
          const text = (finalized + " " + (d.result.partial || "")).trim();
          if (text && text !== last) {
            last = text;
            emit(text, false);
          }
        });
        r.on("result", (d) => {
          if (this.decoder !== r || waiting) return;
          const piece = d.result.text?.trim();
          if (piece) {
            finalized = (finalized + " " + piece).trim();
            last = finalized;
            emit(last, false);
          }
          if (quiet >= 31 || blocks.length >= 875) finish();
        });
      };
      setup();
      receiver = (frame) => {
        if (waiting || signal.aborted) return;
        let sum = 0;
        for (const v of frame) sum += v * v;
        const rms = Math.sqrt(sum / frame.length);
        meter(rms);
        const voiced = rms > Math.max(0.008, noise * 3);
        if (!active) {
          if (!voiced) noise = noise * 0.96 + rms * 0.04;
          pre.push(frame);
          if (pre.length > 12) pre.shift();
          loud = voiced ? loud + 1 : 0;
          if (loud < 3) return;
          active = true;
          blocks = pre;
          pre = [];
          this.onspeechstart();
          for (const b of blocks) this.decoder.acceptWaveformFloat(b, 16000);
          return;
        }
        if (quiet >= 31 || blocks.length >= 875) return;
        blocks.push(frame);
        this.decoder.acceptWaveformFloat(frame, 16000);
        quiet = voiced ? 0 : quiet + 1;
        if (quiet === 31 || blocks.length === 875) {
          this.decoder.retrieveFinalResult();
          const r = this.decoder;
          setTimeout(() => {
            if (this.decoder === r) finish();
          }, 1500);
        }
      };
      status("");
      this.onstart();
    }
  }
  return { Recognizer, close };
}
