// Unlock audio on the initial button press, before asynchronous chat replies.
export function speaker(token, toast) {
  let context, source, utterance;
  const Audio = window.AudioContext || window.webkitAudioContext;
  if (token && Audio) {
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
        const response = await fetch("/review/speak", {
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
        const buffer = await context.decodeAudioData(
          await response.arrayBuffer(),
        );
        if (signal.aborted) return;
        if (context.state !== "running") throw Error();
        source = context.createBufferSource();
        source.buffer = buffer;
        source.connect(context.destination);
        await new Promise((resolve, reject) => {
          source.onended = resolve;
          source.start();
        });
        source = null;
        return;
      } catch {
        if (signal.aborted) return;
        toast("Gnani playback unavailable. Trying browser voice.");
      }
    }
    if (!window.speechSynthesis) throw Error();
    await new Promise((resolve, reject) => {
      utterance = new SpeechSynthesisUtterance(cleaned);
      utterance.lang = /[\u0C00-\u0C7F]/u.test(cleaned) ? "te-IN" : "en-IN";
      utterance.onend = resolve;
      utterance.onerror = reject;
      window.speechSynthesis.speak(utterance);
    });
    utterance = null;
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
      context?.close().catch(() => {});
    },
  };
}
