import { speaker } from "./playback.js";
// Never forward interim recognition results or pre-wake conversation.
const wake =
  /(?:^|[\s,.!?])(?:hey|హే)[\s,.-]*(?:slot[\s-]*pilot\b|స్లాట్\s*పైలట్)[\s,.:!?-]*/iu;
const silence = 20000;

export function handsFree({ prompt, bar, label, stopButton, toast, converse }) {
  let mic, deadline, retry, ticker, lang, prefix, prefixTime, failures;
  let cycle,
    turn,
    output,
    sending,
    endTimer,
    phraseText = "",
    interim = false;
  function stop(message) {
    turn?.abort();
    turn = null;
    output?.close();
    output = null;
    sending = false;
    clearTimeout(endTimer);
    phraseText = "";
    interim = false;
    const last = mic;
    mic = null;
    clearTimeout(retry);
    clearInterval(ticker);
    bar.hidden = true;
    last?.abort();
    if (message) toast(message);
  }
  function awake() {
    return performance.now() < deadline;
  }
  function paint() {
    if (sending) return;
    if (!awake() && phraseText) {
      clearTimeout(endTimer);
      phraseText = "";
      interim = false;
      return stop("Incomplete speech. Review the draft before sending.");
    }
    bar.classList.toggle("awake", awake());
    label.textContent = awake()
      ? "Listening · " + Math.ceil((deadline - performance.now()) / 1000) + "s"
      : "Standby · Say “Hey SlotPilot”";
  }
  function extend() {
    deadline = performance.now() + silence;
    paint();
  }
  function accept(text) {
    const now = performance.now();
    if (!awake()) {
      const phrase = (now - prefixTime < 2500 ? prefix + " " : "") + text;
      const match = wake.exec(phrase);
      if (!match) {
        // Keep only a possible partial wake phrase across speech segments.
        prefix =
          phrase.match(
            /(?:^|\s)((?:hey|హే)[\s,.-]*(?:slot|స్లాట్)?)[.!?]*$/iu,
          )?.[1] || "";
        prefixTime = now;
        return;
      }
      prefix = "";
      cycle = {};
      text = phrase.slice(match.index + match[0].length);
    } else {
      text = text.replace(wake, " ");
    }
    extend();
    if (!text.trim()) return;
    phraseText = [phraseText, text.trim()].filter(Boolean).join(" ");
    prompt.value = phraseText.slice(0, prompt.maxLength);
    prompt.scrollTop = prompt.scrollHeight;
    if (phraseText.length > prompt.maxLength)
      return stop("Request too long. Review your draft.");
    schedule();
  }
  function schedule() {
    clearTimeout(endTimer);
    if (phraseText && !interim) endTimer = setTimeout(finish, 1300);
  }
  async function finish() {
    if (!turn || sending || !phraseText || interim || !awake()) return;
    if (prompt.value !== phraseText) return stop();
    const current = turn;
    const message = phraseText;
    phraseText = "";
    sending = true;
    clearTimeout(retry);
    const last = mic;
    mic = null;
    last?.abort();
    label.textContent = "Thinking…";
    try {
      const response = await converse(message, cycle);
      if (current.signal.aborted) return;
      label.textContent = "Speaking…";
      await output.play(response, current.signal);
      // Give the speaker tail time to decay before reopening recognition.
      await new Promise((resolve) => setTimeout(resolve, 350));
    } catch {
      if (!current.signal.aborted)
        return stop("Voice paused. Check the chat before retrying.");
    }
    if (current.signal.aborted) return;
    sending = false;
    turn = new AbortController();
    extend();
    listen();
  }
  prompt.addEventListener("input", () => {
    if (turn) stop("Hands-free stopped for typing.");
  });
  function listen() {
    const Speech = window.SpeechRecognition || window.webkitSpeechRecognition;
    const started = performance.now();
    try {
      const rec = (mic = new Speech());
      rec.lang = lang;
      rec.continuous = true;
      rec.interimResults = true;
      let committed = 0;
      rec.onspeechstart = () => {
        if (mic === rec && awake()) {
          clearTimeout(endTimer);
          extend();
        }
      };
      rec.onspeechend = () => {
        if (mic === rec) schedule();
      };
      rec.onresult = ({ results, resultIndex }) => {
        if (mic !== rec) return;
        failures = 0;
        interim = false;
        for (
          let i = Math.max(resultIndex, committed);
          i < results.length;
          i++
        ) {
          const text = results[i][0].transcript.trim();
          if (!results[i].isFinal) {
            if (text && awake()) {
              clearTimeout(endTimer);
              interim = true;
              extend();
            }
            break;
          }
          committed = i + 1;
          if (text) accept(text);
          if (mic !== rec) break;
        }
      };
      rec.onerror = ({ error }) => {
        if (mic !== rec || error === "no-speech") return;
        stop(
          error === "not-allowed" || error === "service-not-allowed"
            ? "Microphone blocked. Allow access to use hands-free mode."
            : "Speech recognition stopped. Check your connection or use Gnani.",
        );
      };
      rec.onend = () => {
        if (mic !== rec) return;
        mic = null;
        if (interim && phraseText)
          return stop("Speech interrupted. Review the partial draft.");
        interim = false;
        schedule();
        failures = performance.now() - started < 1000 ? failures + 1 : 0;
        if (failures >= 3)
          return stop("Browser listening stopped. Try again or use Gnani.");
        retry = setTimeout(listen, 300);
      };
      rec.start();
    } catch {
      stop("Cannot start hands-free mode in this browser.");
    }
  }
  stopButton.onclick = () => stop();
  document.addEventListener("visibilitychange", () => {
    if (document.hidden) stop();
  });
  window.addEventListener("pagehide", () => stop());
  return {
    stop,
    start(language, token) {
      stop();
      if (prompt.value.trim())
        return toast("Send or clear your draft before enabling hands-free.");
      turn = new AbortController();
      output = speaker(token, toast);
      lang = language;
      deadline = failures = prefixTime = 0;
      prefix = "";
      bar.hidden = false;
      paint();
      ticker = setInterval(paint, 200);
      listen();
    },
  };
}
