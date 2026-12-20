export function voiceDialog({ modal, dlg, content, token, prompt }) {
  const Speech = window.SpeechRecognition || window.webkitSpeechRecognition;
  modal(
    "Voice input",
    `<p>Use a synthetic meeting request. Review the transcript before sending. Your browser may process speech using its online service.</p>
 <label class="line">Language <select class="outline" id="language"><option value="en-IN">English (India)</option><option value="te-IN">Telugu</option></select></label>
 <button id="record" class="primary">Start listening</button>
 <p id="status" role="status"></p>
 <details><summary>Gnani · Telugu-English WAV</summary><p>Choose a recording of up to 30 seconds. Transcribe uploads the file to Gnani for transliteration. Requires live mode and a configured Gnani key.</p><input type="file" accept=".wav,audio/wav" aria-label="Choose WAV recording"><button id="upload" class="outline">Transcribe</button></details>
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
  if (!Speech) {
    record.disabled = true;
    status.textContent =
      "Microphone recognition is unavailable in this browser. Try Chrome or Edge.";
  }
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
      upload.disabled = false;
    };
    error.textContent = "";
    record.textContent = "Stop";
    status.textContent = "Listening…";
    upload.disabled = true;
    try {
      mic.start();
    } catch {
      mic.onerror();
      mic.onend();
    }
  };
  const controller = new AbortController();
  dlg.addEventListener(
    "close",
    () => {
      active?.abort();
      controller.abort();
    },
    { once: true },
  );
  upload.onclick = async () => {
    const file = content.querySelector("input").files[0];
    if (!token) {
      error.textContent = "Connect live first.";
      return;
    }
    if (!file || file.size > 4000000) {
      error.textContent = "Choose a WAV file under 4 MB.";
      return;
    }
    upload.disabled = record.disabled = true;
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
      upload.disabled = false;
      record.disabled = !Speech;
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
