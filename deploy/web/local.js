import { voiceFetch } from "./guest-session.js";
import { pcmWav, speechIssue } from "./voice.js";

// Both decoders hear the same PCM. Bias only wake and supported meeting
// phrases. Never use constrained decoding for approvals, times or arbitrary names.
export function selectSpeech(free, guided, uncertain) {
  if (!guided || uncertain) return free;
  const prefix = /^hey slot pilot\b */i;
  const head = prefix.test(guided) ? "hey slot pilot " : "";
  const command = guided.replace(prefix, "");
  if (head && !command && !free.match(/\b(book|schedule|list|find|meeting)\b/))
    return head.trim();
  const start = /^(?:(?:can you|please) )?(?:book|schedule|set up|find|list)\b/;
  if (!start.test(command)) return free;
  const raw = free.slice(
    Math.max(0, free.search(/\b(?:book|schedule|set up|list|find)\b/)),
  );
  if (
    /\b(?:approve|reject|cancel|confirm|don't|do not|never|not|instead)\b/.test(
      free,
    )
  )
    return free;
  // A well-formed command with an out-of-directory name must be clarified.
  if (
    /^(?:book|schedule|set up) (?:a )?(?:meeting|call) with \w+/.test(raw) &&
    !/ with (?:rahul|priya)\b/.test(raw)
  )
    return head + raw;
  if (
    /\b(?:rahul|priya)\b/.test(raw) &&
    !command.includes(raw.match(/\b(?:rahul|priya)\b/)[0])
  )
    return head + raw;
  if (
    !guided.includes("[unk]") &&
    /^(?:(?:can you|please) )?(?:book|schedule|set up) (?:a )?(?:meeting|call) with (?:rahul|priya)(?: and (?:rahul|priya))?$/.test(
      command,
    ) &&
    !/\b(?:tomorrow|today|at|for|and|minutes|hour)\b/.test(
      raw.replace(/rahul and priya/, ""),
    ) &&
    (!free || /\b(?:meeting|call|book|schedule|with)\b/.test(free))
  )
    return guided;
  if (start.test(raw)) return head + raw;
  return head && !guided.includes("[unk]") && command.split(" ").length < 5
    ? guided
    : free;
}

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
        constructor(guided = false) {
          this.guided = guided;
          this.id = crypto.randomUUID();
          this.handlers = {};
          sessions.set(this.id, this);
          this.post("start");
        }
        post(op, frame) {
          worker.postMessage({ op, id: this.id, frame, guided: this.guided });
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
                : e.name === "NotFoundError" ||
                    e.name === "OverconstrainedError"
                  ? "No microphone found. Connect one, or type your request."
                  : e.name === "NotReadableError"
                    ? "The microphone is in use by another app."
                    : e.message,
            );
        });
    }
    abort() {
      this.controller.abort();
      receiver = null;
      this.decoder?.remove();
      this.guided?.remove();
      this.decoder = null;
    }
    capture() {
      const signal = this.controller.signal;
      let blocks = [],
        pre = [],
        quiet = 0,
        recentActivity = [],
        active = false,
        waiting = false,
        noise = 0.002;
      let guided = "",
        guidedPartial = "",
        uncertain = false,
        done = new Set();
      let finalized = "",
        last = "",
        results = [],
        backlog = []; // audio heard while the previous segment is being transcribed
      // Both decoders can revise earlier words while the user is speaking.
      // Keep a verified wake for the whole clip, never a partial command.
      let firstWake = "",
        firstWakeAt = 0,
        detected = false;
      let levels = [],
        lastChange = 0,
        previous = "";
      const tailFrames = 18; // 576 ms of quiet, separate from the 20 s idle timeout.
      let peakLevel = 0,
        tail = [],
        authorized = false;
      // A manual finish or an active utterance needs no second local
      // recognition pass. Standby still requires local wake verification.
      this.finishClip = () => {
        if (
          !active ||
          waiting ||
          signal.aborted ||
          !token ||
          !(authorized || awake())
        )
          return false;
        finish();
        return true;
      };
      const maxFrames = 875;
      const emit = (text, final) => {
        if (signal.aborted) return;
        const entry = Object.assign([{ transcript: text }], { isFinal: final });
        this.onresult({ results: [...results, entry] });
        if (final) results.push(entry);
      };
      const finish = async () => {
        if (waiting || signal.aborted) return;
        waiting = true;
        const free = finalized.trim() || last;
        const local = selectSpeech(free, guided.trim(), uncertain);
        let text = local;
        const match = wake.exec(local);
        const activated = detected || !!match;
        if (activated && !awake()) this.onwake?.();
        try {
          if (token && (authorized || awake() || activated)) {
            status("Gnani · Transcribing…");
            const samples = new Float32Array(blocks.length * 512);
            blocks.forEach((b, i) => samples.set(b, i * 512));
            // Lift quiet speech without clipping. Keep a little leading silence
            // for short decisions captured just after the mic restarts.
            let peak = 0;
            for (const v of samples) peak = Math.max(peak, Math.abs(v));
            const gain = Math.min(6, 0.65 / Math.max(0.001, peak));
            if (gain > 1)
              for (let i = 0; i < samples.length; i++) samples[i] *= gain;
            const padded = new Float32Array(samples.length + 1600);
            padded.set(samples, 1600);
            const response = await voiceFetch("/review/voice", {
              method: "POST",
              body: pcmWav(padded),
              headers: {
                Authorization: "Bearer " + token,
                "Content-Type": "audio/wav",
              },
              signal: AbortSignal.any([signal, AbortSignal.timeout(26000)]),
              redirect: "error",
            });
            if (!response.ok) {
              const problem = await response.json().catch(() => ({}));
              const message = speechIssue(response.status, problem?.code);
              // A transient Gnani throttle leaves the microphone and calendar
              // usable. Never submit the local preview or retry an approval.
              if (
                response.status === 422 ||
                response.status >= 500 ||
                (response.status === 429 && problem?.code === "provider_limit")
              )
                throw new DOMException(message, "UnclearSpeech");
              throw Error(message);
            }
            const result = await response.json();
            if (typeof result?.text !== "string" || !result.text.trim())
              throw new DOMException(
                "I missed that. Please repeat.",
                "UnclearSpeech",
              );
            text = result.text.trim();
            // Only strip acoustic variants after local wake verification.
            // Preserve the provider's command, including negations and names.
            if (activated) {
              const cleaned = text
                .replace(wake, " ")
                .trim()
                .replace(
                  /^(?:(?:hey|he['’]?s|hay|hi|a)[, .-]+)?(?:s?lot|slow|slop|slight|slut|slough)[ -]*pilot\b[, .!?-]*/iu,
                  "",
                );
              // Gnani may hear the entire command even if the local model
              // only recognized the wake phrase. Never lose that suffix.
              text = cleaned ? "hey slot pilot " + cleaned : "hey slot pilot";
            }
          }
          if (signal.aborted) return;
          status("");
          if (token && (authorized || activated)) this.ontranscribed?.();
          emit(text, true);
          this.onspeechend();
          if (!awake() && !activated)
            status("Wake phrase missed · Tap to wake", 2200);
        } catch (e) {
          if (signal.aborted) return;
          const temporary = [
            "TimeoutError",
            "TypeError",
            "SyntaxError",
            "NetworkError",
          ].includes(e.name);
          if (!temporary && e.name !== "UnclearSpeech") {
            failure(e.message);
            return;
          }
          status("");
          const draft = free.replace(wake, " ").trim();
          this.onunclear(
            temporary ? "Connection interrupted. Please repeat." : e.message,
            draft,
          );
          // Continue through the normal decoder reset and queued audio replay.
        }
        if (signal.aborted) return;
        firstWake = previous = "";
        firstWakeAt = lastChange = 0;
        detected = false;
        levels = [];
        peakLevel = 0;
        authorized = false;
        tail = [];
        blocks = [];
        active = false;
        quiet = 0;
        recentActivity = [];
        waiting = false;
        finalized = last = guided = guidedPartial = "";
        uncertain = false;
        done.clear();
        this.guided.remove();
        this.decoder.remove();
        setup();
        // Replay speech that arrived during transcription instead of dropping it.
        const queued = backlog;
        backlog = [];
        for (const frame of queued) receiver?.(frame);
      };
      const setup = () => {
        const raw = (this.decoder = new model.KaldiRecognizer());
        const biased = (this.guided = new model.KaldiRecognizer(true));
        const update = () => {
          const text = selectSpeech(last, guidedPartial, uncertain);
          if (text && text !== previous) {
            lastChange = blocks.length;
            previous = text;
          }
          if (!awake() && !detected) {
            const hit = wake.exec(text);
            if (!hit) {
              firstWake = "";
              return;
            }
            if (!firstWake) {
              firstWake = text;
              firstWakeAt = blocks.length;
              return;
            }
            // Do not open the microphone to the provider for a single
            // speculative hypothesis repeated by both decoders.
            if (text === firstWake || blocks.length - firstWakeAt < 4) return;
            detected = authorized = true;
            this.onwake?.();
          }
          if (text) emit(text, false);
        };
        for (const r of [raw, biased]) {
          r.on("partialresult", (d) => {
            if (this.decoder !== raw || waiting) return;
            const text = (
              (r === raw ? finalized : guided) +
              " " +
              (d.result.partial || "")
            ).trim();
            if (r === raw) last = text;
            else guidedPartial = text;
            update();
          });
          r.on("result", (d) => {
            if (this.decoder !== raw || waiting) return;
            const piece = d.result.text?.trim();
            if (piece) {
              if (r === raw)
                last = finalized = (finalized + " " + piece).trim();
              else {
                guidedPartial = guided = (guided + " " + piece).trim();
                uncertain ||= d.result.result?.some(
                  (w) =>
                    /^(rahul|priya|hey|slot|pilot)$/.test(w.word) &&
                    w.conf < 0.72,
                );
              }
              update();
            }
            if (quiet >= tailFrames || blocks.length >= maxFrames) {
              done.add(r);
              if (done.size === 2) finish();
            }
          });
        }
      };
      setup();
      receiver = (frame) => {
        if (signal.aborted) return;
        if (waiting || quiet >= tailFrames || blocks.length >= maxFrames) {
          backlog.push(frame);
          if (backlog.length > 875) backlog.shift();
          return;
        }
        let sum = 0;
        for (const v of frame) sum += v * v;
        const rms = Math.sqrt(sum / frame.length);
        meter(rms);
        const voiced = rms > Math.max(0.004, noise * 2.7);
        if (!active) {
          if (!voiced) noise = noise * 0.96 + rms * 0.04;
          pre.push(frame);
          if (pre.length > 12) pre.shift();
          // A quiet "vaddu" or "reject it" can have a gap between syllables.
          // Require 128 ms of activity in 288 ms without requiring contiguous frames.
          recentActivity.push(voiced);
          if (recentActivity.length > 9) recentActivity.shift();
          if (!voiced || recentActivity.filter(Boolean).length < 4) return;
          active = true;
          authorized = awake();
          blocks = pre;
          pre = [];
          this.onspeechstart();
          for (const b of blocks) {
            this.guided.acceptWaveformFloat(b);
            this.decoder.acceptWaveformFloat(b);
          }
          return;
        }

        if (awake()) authorized = true;
        blocks.push(frame);
        this.guided.acceptWaveformFloat(frame);
        this.decoder.acceptWaveformFloat(frame);
        // A fan or an open mic can keep every frame above the original
        // threshold. Learn a steady floor only after speech stops changing.
        levels.push(rms);
        if (levels.length > 40) levels.shift();
        const highest = Math.max(...levels);
        const lowest = Math.min(...levels);
        const steady =
          levels.length === 40 &&
          blocks.length - lastChange >= 28 &&
          highest < lowest * (highest < 0.022 ? 2.4 : 1.7);
        if (steady) noise = Math.max(noise, Math.min(0.008, lowest));
        // Bound a missed wake in changing background noise. Once awake,
        // preserve the full command window, including long dictation.
        const recheck =
          !authorized && !awake() && !detected && blocks.length >= 188;
        // Follow the drop from speech to room noise. A couple of clicks
        // should not force another full wait. Cap the relative threshold
        // so a single loud transient cannot hide a quieter continuation.
        peakLevel = Math.max(peakLevel * 0.993, rms);
        const low = !voiced || rms < Math.min(0.022, peakLevel * 0.32);
        tail.push(low);
        if (tail.length > tailFrames + 2) tail.shift();
        const ended =
          low &&
          tail.filter(Boolean).length >= tailFrames &&
          tail.slice(-3).every(Boolean) &&
          (blocks.length - lastChange >= 14 ||
            levels.slice(-12).every((level) => level < 0.004));
        quiet = steady || recheck || ended ? tailFrames : 0;
        if (quiet === tailFrames || blocks.length === maxFrames) {
          if (ended && levels.length >= tailFrames) {
            const floor = levels.slice(-tailFrames).sort((a, b) => a - b)[8];
            noise = Math.max(noise, Math.min(0.008, floor));
          }
          if (token && authorized) {
            finish();
            return;
          }
          this.guided.retrieveFinalResult();
          this.decoder.retrieveFinalResult();
          const r = this.decoder;
          setTimeout(() => {
            if (this.decoder === r && !signal.aborted) finish();
          }, 1500);
        }
      };
      status("");
      this.onstart();
    }
  }
  return { Recognizer, close };
}
