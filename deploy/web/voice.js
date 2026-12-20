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

export function voiceDialog({ modal, dlg, content, token, prompt, listener }) {
  const Speech = window.SpeechRecognition || window.webkitSpeechRecognition;
  modal(
    "Voice input",
    `<div class="actionbox">
 <strong>Hands-free · “Hey SlotPilot”</strong>
 <p>Wait for Standby, then say “Hey SlotPilot, schedule a meeting with Rahul.” Pause to send. Speak to interrupt. After 20 seconds of silence, say the wake phrase again.</p>
 <label class="line">Recognition <select id="engine" class="outline"><option value="local">${token ? "Gnani · English + Telugu" : "Local · English demo"}</option><option value="browser">Browser speech</option></select></label>
 <p id="engine-note"></p>
 ${token ? "" : '<label id="voice-access">Optional Gnani speech for the sample calendar<input id="voice-token" type="password" autocomplete="off" maxlength="256" placeholder="SlotPilot organizer token"></label><p id="voice-info">With a token, active audio and replies go to Gnani. Your calendar stays in Demo mode. Never enter a provider key here.</p>'}
 ${token.startsWith("guest.") ? "<p>30 minutes · 30 chat turns · 20 voice inputs · 20 spoken replies</p>" : ""}
 <button id="hands-free" class="primary">Enable hands-free</button>
 </div>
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
    el("engine-note").textContent = local
      ? "First use downloads about 47 MB. Wake detection runs locally. " +
        (token
          ? "After wake, Gnani transcribes English and Telugu and speaks replies. Gemini receives requests and calendar context. Use fictional data."
          : "Demo uses sample events and your device’s voice. Connect live for real bookings.")
      : "Your browser may process speech online, including in standby.";
    if (!token) {
      el("voice-access").hidden = el("voice-info").hidden = !local;
    }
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
    const access =
      token || (engine === "local" ? el("voice-token").value.trim() : "");
    if (!token) el("voice-token").value = "";
    dlg.close();
    listener.start(language, access, engine);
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
    error.textContent = "Transcribing…";
    try {
      const r = await fetch("/review/voice", {
        method: "POST",
        headers: {
          Authorization: "Bearer " + token,
          "Content-Type": "audio/wav",
        },
        body: file,
        redirect: "error",
        signal: controller.signal,
      });
      if (!r.ok)
        throw Error(
          r.status === 503
            ? "Gnani is not configured. Use browser dictation."
            : "Could not transcribe. Check your WAV file and connection.",
        );
      out.value = (await r.json()).text;
      error.textContent = "";
    } catch (e) {
      error.textContent = e.message;
    } finally {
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
