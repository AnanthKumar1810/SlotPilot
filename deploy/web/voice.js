import { voiceFetch } from "./guest-session.js";
async function wav(blob) {
  const offline = new OfflineAudioContext(1, 1, 16000);
  const buffer = await offline.decodeAudioData(await blob.arrayBuffer());
  if (buffer.duration > 30) throw Error("Too long");
  const mix = new OfflineAudioContext(1, buffer.length, 16000);
  const source = mix.createBufferSource();
  source.buffer = buffer;
  source.connect(mix.destination);
  source.start();
  const samples = (await mix.startRendering()).getChannelData(0);
  return pcmWav(samples);
}
export function pcmWav(samples) {
  const bytes = samples.length * 2;
  const view = new DataView(new ArrayBuffer(44 + bytes));
  const tag = (offset, s) =>
    Array.from(s).forEach((c, i) => view.setUint8(offset + i, c.charCodeAt(0)));
  tag(0, "RIFF");
  view.setUint32(4, 36 + bytes, true);
  tag(8, "WAVEfmt ");
  view.setUint32(16, 16, true);
  view.setUint16(20, 1, true);
  view.setUint16(22, 1, true);
  view.setUint32(24, 16000, true);
  view.setUint32(28, 32000, true);
  view.setUint16(32, 2, true);
  view.setUint16(34, 16, true);
  tag(36, "data");
  view.setUint32(40, bytes, true);
  samples.forEach((v, i) =>
    view.setInt16(
      44 + 2 * i,
      Math.round(Math.min(1, Math.max(-1, v)) * 32767),
      true,
    ),
  );
  return new Blob([view.buffer], { type: "audio/wav" });
}

export function speechIssue(status, code) {
  if (status === 401) return "Session expired. Reconnect to use voice.";
  if (status === 429) {
    if (code === "guest_voice_limit")
      return "Guest voice inputs used up. Type here to keep this calendar.";
    if (code === "shared_limit")
      return "Shared reviewer limit reached. Try again later. Your calendar is unchanged.";
    return "Speech provider is busy. Try again later or type here.";
  }
  if (status === 422 && code === "invalid_clip")
    return "Recording interrupted. Record again or choose a valid WAV.";
  if (status === 422) return "I missed that. Please repeat.";
  if (status === 503 && !code)
    return "Gnani is unavailable. Choose Browser speech or type.";
  return "Speech service interrupted. Try again or type.";
}

export function voiceDialog({ modal, dlg, content, token, prompt, listener }) {
  const Speech = window.SpeechRecognition || window.webkitSpeechRecognition;
  modal(
    "Voice input",
    `<div class="actionbox voice-start">
 <strong>Hands-free conversation</strong>
 <p>Say <b>“Hey SlotPilot”</b>, then ask for a meeting. Pause to send. Review the time, then say <b>“approve it”</b> or <b>“reject it”</b>.</p>
 <button id="hands-free" class="primary">Enable hands-free</button>
 <small>After 20 seconds of silence, say the wake phrase again.</small>
 <label class="line">Recognition <select id="engine" class="outline"><option value="local">${token ? "Gnani · English + Telugu" : "Local · English demo"}</option><option value="browser">Browser speech</option></select></label>
 <p id="engine-note" role="status"></p>
 ${token.startsWith("guest.") ? "<small>Guest session · 30 min · 60 successful transcriptions · 20 spoken replies</small>" : ""}
 </div>
 <strong>Dictate and edit</strong>
 <p>Review your words before sending them.</p>
 <label class="line">Browser language <select class="outline" id="language"><option value="en-IN">English (India)</option><option value="te-IN">Telugu</option></select></label>
 <button id="record" class="outline">Start listening</button>
 <p id="status" role="status"></p>
 <details><summary>Gnani · Telugu-English</summary><p>Record up to 25 seconds or choose a WAV up to 30 seconds. Transcribe sends the clip to Gnani. Use synthetic data.</p><button id="capture" class="outline">Record clip</button><input type="file" accept=".wav,audio/wav" aria-label="Choose WAV recording"><audio id="preview" style="width:100%" controls hidden></audio><button id="upload" class="outline">Transcribe</button></details>
 <p id="error" class="error"></p>
 <textarea placeholder="Review your transcript…" rows="3" aria-label="Transcript"></textarea>
 <div class="actions"><button id="insert" class="primary">Insert into chat</button></div>`,
  );
  const el = (id) => content.querySelector("#" + id);
  const record = el("record"),
    out = content.querySelector("textarea"),
    status = el("status"),
    error = el("error"),
    upload = el("upload");
  let active;
  const controller = new AbortController();
  const capture = el("capture"),
    preview = el("preview"),
    input = content.querySelector("input[type=file]");
  const supported = !!(
    window.MediaRecorder &&
    window.OfflineAudioContext &&
    navigator.mediaDevices?.getUserMedia
  );
  let file, stream, timer, recorder, url;
  function select(clip) {
    out.value = "";
    if (url) URL.revokeObjectURL(url);
    preview.hidden = true;
    preview.removeAttribute("src");
    file = clip;
    if (file && file.size <= 4000000) {
      preview.src = url = URL.createObjectURL(file);
      preview.hidden = false;
    }
  }
  function lock(busy) {
    const local = el("engine").value === "local";
    el("hands-free").disabled =
      busy ||
      (local
        ? !navigator.mediaDevices?.getUserMedia || !window.AudioWorkletNode
        : !Speech);
    const unavailable = local
      ? !navigator.mediaDevices?.getUserMedia || !window.AudioWorkletNode
      : !Speech;
    el("engine-note").textContent = unavailable
      ? local && Speech
        ? "On-device listening is unavailable. Select Browser speech or type instead."
        : "This mode is unavailable here. Try another mode or type."
      : local
        ? "First use downloads about 47 MB. Wake detection runs locally. " +
          (token
            ? "After wake, Gnani transcribes English and Telugu and speaks replies. Gemini receives requests and calendar context. Use fictional data."
            : "Demo uses sample events and your device’s voice. Connect live for real bookings.")
        : "Your browser may process speech online, including in standby.";
    el("engine").disabled = busy;
    record.disabled = busy || !Speech;
    capture.disabled = busy || !supported || !token;
    upload.disabled = input.disabled = busy || !token;
  }
  lock(false);
  el("engine").onchange = () => lock(false);
  input.onchange = () => {
    error.textContent = "";
    select(input.files[0]);
  };
  function release() {
    clearTimeout(timer);
    stream?.getTracks().forEach((t) => t.stop());
  }
  controller.signal.addEventListener("abort", () => {
    release();
    select(null);
  });
  capture.onclick = async () => {
    if (recorder?.state === "recording") {
      capture.disabled = true;
      recorder.stop();
      return;
    }
    lock(true);
    error.textContent = "";
    input.value = "";
    select(null);
    try {
      stream = await navigator.mediaDevices.getUserMedia({ audio: true });
      if (controller.signal.aborted) {
        release();
        return;
      }
      recorder = new MediaRecorder(stream);
      const chunks = [];
      recorder.ondataavailable = (e) => chunks.push(e.data);
      recorder.onstop = async () => {
        release();
        if (controller.signal.aborted) return;
        capture.disabled = true;
        capture.textContent = "Preparing…";
        try {
          const clip = await wav(new Blob(chunks, { type: recorder.mimeType }));
          if (!controller.signal.aborted) select(clip);
        } catch {
          error.textContent = "Could not decode audio. Try a WAV file.";
        } finally {
          capture.textContent = "Record clip";
          lock(false);
        }
      };
      recorder.start();
      timer = setTimeout(() => {
        if (recorder.state === "recording") recorder.stop();
      }, 25000);
      capture.textContent = "Stop recording";
      capture.disabled = false;
    } catch {
      release();
      lock(false);
      error.textContent = "Check microphone permission or choose a WAV file.";
    }
  };

  if (!Speech) {
    record.disabled = true;
    status.textContent = "Browser dictation unavailable. Use on-device mode.";
  }
  el("hands-free").onclick = () => {
    const language = el("language").value;
    const engine = el("engine").value;
    dlg.close();
    listener.start(language, token, engine);
  };
  record.onclick = () => {
    if (active) {
      active.stop();
      return;
    }
    const mic = (active = new Speech());
    mic.lang = el("language").value;
    mic.onresult = (e) => {
      out.value = e.results[0][0].transcript;
    };
    mic.onerror = () => {
      error.textContent =
        "Could not hear you. Check microphone access or enter text.";
    };
    mic.onend = () => {
      active = null;
      record.textContent = "Start listening";
      status.textContent = "";
      lock(false);
    };
    error.textContent = "";
    record.textContent = "Stop";
    status.textContent = "Listening…";
    lock(true);
    record.disabled = false;
    try {
      mic.start();
    } catch {
      mic.onerror();
      mic.onend();
    }
  };
  dlg.addEventListener(
    "close",
    () => {
      active?.abort();
      controller.abort();
    },
    { once: true },
  );
  upload.onclick = async () => {
    if (!token) {
      error.textContent = "Connect live first.";
      return;
    }
    if (!file || file.size > 4000000) {
      error.textContent = "Choose a WAV file under 4 MB.";
      return;
    }
    lock(true);
    out.value = "";
    error.textContent = "";
    status.textContent = "Transcribing…";
    try {
      const r = await voiceFetch("/review/voice", {
        method: "POST",
        headers: {
          Authorization: "Bearer " + token,
          "Content-Type": "audio/wav",
        },
        body: file,
        redirect: "error",
        signal: controller.signal,
      });
      if (!r.ok) {
        const problem = await r.json().catch(() => ({}));
        throw Error(speechIssue(r.status, problem.code));
      }
      out.value = (await r.json()).text;
      error.textContent = "";
    } catch (e) {
      error.textContent = e.message;
    } finally {
      status.textContent = "";
      lock(false);
    }
  };
  el("insert").onclick = () => {
    if (out.value.trim()) {
      prompt.value = out.value.trim().slice(0, 2000);
      dlg.close();
      prompt.focus();
    }
  };
}
