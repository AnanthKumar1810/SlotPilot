// Only finalized speech following a wake phrase can enter the editable draft.
const wake =
  /(?:^|[\s,.!?])(?:hey|హే)[\s,.-]*(?:slot[\s-]*pilot\b|స్లాట్\s*పైలట్)[\s,.:!?-]*/iu;
const silence = 20000;

export function handsFree({ prompt, bar, label, stopButton, toast }) {
  let mic, deadline, retry, ticker, lang, prefix, prefixTime, failures;
  function stop(message) {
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
      text = phrase.slice(match.index + match[0].length);
    } else {
      text = text.replace(wake, " ");
    }
    extend();
    if (!text.trim()) return;
    const draft = [prompt.value.trimEnd(), text.trim()]
      .filter(Boolean)
      .join(" ");
    prompt.value = draft.slice(0, prompt.maxLength);
    prompt.scrollTop = prompt.scrollHeight;
    if (draft.length > prompt.maxLength)
      stop("Message limit reached. Review your draft.");
  }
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
        if (mic === rec && awake()) extend();
      };
      rec.onresult = ({ results, resultIndex }) => {
        if (mic !== rec) return;
        failures = 0;
        for (
          let i = Math.max(resultIndex, committed);
          i < results.length;
          i++
        ) {
          const text = results[i][0].transcript.trim();
          if (!results[i].isFinal) {
            if (text && awake()) extend();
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
    start(language) {
      stop();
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
