import { voiceFetch } from "./guest-session.js";
// Unlock audio on the initial button press, before asynchronous chat replies.
export function speaker(token, toast) {
  let context, source, utterance, localVoice;
  const Audio = window.AudioContext || window.webkitAudioContext;
  if (Audio) {
    try {
      context = new Audio();
      context.resume().catch(() => {});
    } catch {
      context = null;
    }
  }

  function cancel() {
    source?.stop();
    source = null;
    if (utterance) window.speechSynthesis?.cancel();
    utterance = null;
  }

  async function speak(text, signal) {
    const cleaned = text.replace(/\s+/g, " ").trim().slice(0, 450);
    if (!cleaned || signal.aborted) return;
    if (token && context) {
      try {
        const response = await voiceFetch("/review/speak", {
          method: "POST",
          headers: {
            Authorization: "Bearer " + token,
            "Content-Type": "text/plain",
          },
          body: cleaned,
          signal,
          redirect: "error",
        });
        if (!response.ok) throw Error();
        await playBytes(await response.arrayBuffer(), signal);
        return;
      } catch {
        if (signal.aborted) return;
        toast("Gnani playback unavailable. Trying browser voice.");
      }
    }
    try {
      if (!window.speechSynthesis) throw Error();
      await new Promise((resolve, reject) => {
        utterance = new SpeechSynthesisUtterance(cleaned);
        utterance.lang = /[\u0C00-\u0C7F]/u.test(cleaned) ? "te-IN" : "en-IN";
        utterance.onend = resolve;
        utterance.onerror = reject;
        window.speechSynthesis.speak(utterance);
      });
      utterance = null;
    } catch {
      if (signal.aborted) return;
      utterance = null;
      if (!context) throw Error();
      localVoice ??= new Worker("/assets/offline-voice.js");
      const bytes = await new Promise((resolve, reject) => {
        const id = crypto.randomUUID();
        localVoice.onerror = reject;
        localVoice.onmessage = ({ data }) => {
          if (data.id === id)
            data.error ? reject(Error()) : resolve(data.audio.buffer);
        };
        localVoice.postMessage({ text: cleaned, id });
      });
      await playBytes(bytes, signal);
    }
  }
  async function playBytes(bytes, signal) {
    if (signal.aborted) return;
    const buffer = await context.decodeAudioData(bytes);
    if (signal.aborted) return;
    if (context.state !== "running") throw Error();
    const playing = context.createBufferSource();
    source = playing;
    playing.buffer = buffer;
    playing.connect(context.destination);
    await new Promise((resolve) => {
      playing.onended = resolve;
      playing.start();
    });
    if (source === playing) source = null;
  }
  return {
    async play(text, signal) {
      let timeout;
      try {
        await Promise.race([
          speak(text, signal),
          new Promise((_, reject) => {
            timeout = setTimeout(reject, 75000);
            signal.addEventListener("abort", reject, { once: true });
          }),
        ]);
      } finally {
        clearTimeout(timeout);
        cancel();
      }
    },
    close() {
      cancel();
      localVoice?.terminate();
      context?.close().catch(() => {});
    },
  };
}
