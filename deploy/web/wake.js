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
    interim = false,
    hearing = false,
    previewWake = false,
    previewUntil = 0,
    reconnecting = false;
  const hint = prompt.placeholder;
  function activity(value) {
    hearing = value;
    bar.classList.toggle("hearing", value);
  }
  function display(text) {
    prompt.value = text.slice(0, prompt.maxLength);
    prompt.scrollTop = prompt.scrollHeight;
  }
  function discard() {
    clearTimeout(endTimer);
    prefix = phraseText = "";
    interim = previewWake = false;
    activity(false);
    display("");
  }
  function candidate(text) {
    return (performance.now() - prefixTime < 2500 ? prefix + " " : "") + text;
  }
  // Preview is replaceable. It never arms a command or commits a wake phrase.
  function preview(text) {
    const phrase = awake() ? text : candidate(text);
    const match = wake.exec(phrase);
    previewWake = !awake() && !!match;
    interim = !!text && (awake() || previewWake);
    if (interim) {
      if (previewWake) previewUntil = performance.now() + silence;
      clearTimeout(endTimer);
      if (awake()) extend();
      const tail = previewWake
        ? phrase.slice(match.index + match[0].length)
        : text.replace(wake, " ");
      display([phraseText, tail.trim()].filter(Boolean).join(" "));
    } else {
      display(phraseText);
    }
    activity(!!text);
    paint();
  }
  function stop(message) {
    activity(false);
    previewWake = reconnecting = false;
    prompt.placeholder = hint;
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
    if (previewWake && performance.now() >= previewUntil) discard();
    if (!awake() && !previewWake && (phraseText || interim)) discard();
    const active = awake() || previewWake;
    bar.classList.toggle("awake", active);
    prompt.placeholder = active
      ? "Tell me what to schedule…"
      : "Say “Hey SlotPilot” to begin";
    const status = reconnecting
      ? "Reconnecting mic…"
      : hearing
        ? active
          ? "Listening · Hearing you…"
          : "Checking wake phrase…"
        : phraseText
          ? "Listening · Finishing…"
          : active
            ? "Listening · " +
              Math.ceil((deadline - performance.now()) / 1000) +
              "s"
            : "Standby · Say “Hey SlotPilot”";
    if (label.textContent !== status) label.textContent = status;
  }
  function extend() {
    deadline = performance.now() + silence;
    paint();
  }
  function accept(text) {
    const now = performance.now();
    if (!awake()) {
      const phrase = candidate(text);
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
    display(phraseText);
    if (phraseText.length > prompt.maxLength)
      return stop("Request too long. Review your draft.");
    schedule();
  }
  function schedule() {
    clearTimeout(endTimer);
    if (phraseText && !interim) endTimer = setTimeout(finish, 1300);
  }
  async function finish() {
    if (
      !turn ||
      turn.signal.aborted ||
      sending ||
      !phraseText ||
      interim ||
      !awake()
    )
      return;
    if (prompt.value !== phraseText) return stop();
    const current = turn;
    const message = phraseText;
    phraseText = "";
    sending = true;
    activity(false);
    prompt.placeholder = hint;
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
        toast("Voice reply interrupted. Check the chat before retrying.");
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
      rec.onstart = () => {
        if (mic !== rec) return;
        reconnecting = false;
        paint();
      };
      rec.onspeechstart = () => {
        if (mic !== rec) return;
        activity(true);
        if (awake()) {
          clearTimeout(endTimer);
          extend();
        } else paint();
      };
      rec.onspeechend = () => {
        if (mic !== rec) return;
        activity(false);
        schedule();
        paint();
      };
      rec.onresult = ({ results }) => {
        if (mic !== rec) return;
        failures = 0;
        reconnecting = false;
        // Browsers revise the entire non-final suffix, sometimes across
        // multiple results. Append each finalized segment exactly once.
        if (!awake() && !previewWake && (interim || phraseText)) discard();
        interim = previewWake = false;
        while (committed < results.length && results[committed].isFinal) {
          const text = results[committed++][0].transcript.trim();
          if (text) accept(text);
          if (mic !== rec) return;
        }
        const partial = [];
        for (let i = committed; i < results.length; i++)
          partial.push(results[i][0].transcript.trim());
        preview(partial.join(" ").trim());
        if (!interim) schedule();
      };
      rec.onerror = ({ error }) => {
        if (mic !== rec || error === "no-speech") return;
        if (error === "network") {
          reconnecting = true;
          discard();
          paint();
          return;
        }
        stop(
          error === "not-allowed" || error === "service-not-allowed"
            ? "Microphone blocked. Allow access to use hands-free mode."
            : "Speech recognition stopped. Check your connection or use Gnani.",
        );
      };
      rec.onend = () => {
        if (mic !== rec) return;
        mic = null;
        activity(false);
        if (interim) {
          discard();
          toast("Speech cut off. Please repeat your request.");
        } else schedule();
        failures =
          performance.now() - started < 1000 || reconnecting ? failures + 1 : 0;
        reconnecting = failures > 1;
        paint();
        retry = setTimeout(
          listen,
          failures > 1 ? Math.min(10000, 250 * 2 ** failures) : 300,
        );
      };
      rec.start();
    } catch {
      stop("Cannot start hands-free mode in this browser.");
    }
  }
  stopButton.onclick = () => stop();
  document.addEventListener("visibilitychange", () => {
    if (!turn) return;
    if (document.hidden) {
      // Pause the mic and cancel unsubmitted speech until the tab returns.
      turn.abort();
      clearTimeout(retry);
      clearInterval(ticker);
      const last = mic;
      mic = null;
      last?.abort();
      if (!sending) discard();
      sending = false;
      deadline = 0;
      bar.classList.remove("awake");
      label.textContent = "Mic paused";
    } else if (turn.signal.aborted) {
      if (prompt.value.trim()) return stop();
      turn = new AbortController();
      reconnecting = false;
      paint();
      ticker = setInterval(paint, 200);
      listen();
    }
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
