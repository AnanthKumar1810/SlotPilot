import { decision } from "./decision.js";
import { localMic } from "./local.js";
import { speaker } from "./playback.js";
import { endOfTurnDelay } from "./speech-format.js";
// Keep pre-wake conversation out of the chat. Recovered text cannot approve changes.
const wake =
  /(?:^|[\s,.!?])(?:hey|హే)[\s,.-]*(?:slot[\s-]*pilot\b|స్లాట్\s*పైలట్)[\s,.:!?-]*/iu;
const silence = 20000;

export function handsFree({
  prompt,
  bar,
  label,
  stopButton,
  toast,
  converse,
  currentProposal = () => null,
}) {
  let device,
    engine,
    access,
    note = "",
    noteTimer;
  function setupDevice() {
    if (engine !== "local") return;
    note = "Starting mic…";
    device = localMic({
      token: access,
      awake,
      wake,
      status(text, ms) {
        clearTimeout(noteTimer);
        note = text;
        if (ms)
          noteTimer = setTimeout(() => {
            note = "";
            paint();
          }, ms);
        paint();
      },
      failure: (msg) => stop(msg),
      meter: (level) =>
        bar.style.setProperty("--level", Math.min(1, level * 12).toFixed(2)),
    });
  }
  let mic, deadline, retry, ticker, lang, prefix, prefixTime, failures;
  let playback,
    echoUntil = 0,
    spoken = "",
    stableTimer,
    lastPartial = "",
    finalizing = false,
    fallback = false;
  let cycle,
    turn,
    output,
    sending,
    endTimer,
    phraseText = "",
    reviewDraft = "",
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
  function clearPartial() {
    clearTimeout(stableTimer);
    lastPartial = "";
    finalizing = false;
  }
  function discard() {
    clearPartial();
    fallback = false;
    clearTimeout(endTimer);
    endTimer = 0;
    prefix = phraseText = reviewDraft = "";
    interim = previewWake = false;
    activity(false);
    display("");
  }
  function candidate(text) {
    return (performance.now() - prefixTime < 2500 ? prefix + " " : "") + text;
  }
  // Some engines leave a stable interim result without ever finalizing it.
  // Ask for a final result first, then retire that recognizer before recovery.
  function recover() {
    if (!turn || turn.signal.aborted || !interim || !lastPartial || sending)
      return;
    const text = lastPartial;
    const old = mic;
    mic = null;
    old?.abort();
    clearPartial();
    clearTimeout(retry);
    interim = previewWake = false;
    activity(false);
    fallback = true;
    accept(text);
    if (!turn) return;
    if (phraseText) {
      clearTimeout(endTimer);
      endTimer = 0;
      finish();
    } else {
      fallback = false;
      listen();
    }
  }
  function settle(delay = 2600) {
    if (device) return;
    clearTimeout(stableTimer);
    stableTimer = setTimeout(() => {
      if (!interim || !lastPartial) return;
      if (mic?.stop) {
        stableTimer = setTimeout(recover, 650);
        try {
          finalizing = true;
          mic.stop();
        } catch {
          recover();
        }
      } else recover();
    }, delay);
  }
  // The latest revision replaces the entire unfinished suffix.
  function preview(text) {
    if (/^(right|try|um|uh)$/i.test(text.trim())) text = "";
    const phrase = awake() ? text : candidate(text);
    const match = wake.exec(phrase);
    previewWake = !awake() && !!match;
    interim = !!text && (awake() || previewWake);
    if (interim) {
      if (lastPartial !== text) {
        lastPartial = text;
        settle();
      }
      if (previewWake) previewUntil = performance.now() + silence;
      clearTimeout(endTimer);
      endTimer = 0;
      if (awake() && !/^(?:right|try|uh|um)$/i.test(text)) extend();
      const tail = previewWake
        ? phrase.slice(match.index + match[0].length)
        : text.replace(wake, " ");
      display([phraseText, tail.trim()].filter(Boolean).join(" "));
    } else {
      clearPartial();
      display(phraseText);
    }
    activity(!!text);
    paint();
  }
  function stop(message) {
    device?.close();
    device = null;
    access = null;
    note = "";
    clearTimeout(noteTimer);
    clearPartial();
    fallback = false;
    playback?.abort();
    playback = null;
    echoUntil = 0;
    spoken = "";
    activity(false);
    previewWake = reconnecting = false;
    prompt.placeholder = hint;
    turn?.abort();
    turn = null;
    output?.close();
    output = null;
    sending = false;
    clearTimeout(endTimer);
    endTimer = 0;
    phraseText = reviewDraft = "";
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
    if (sending || playback) return;
    bar.classList.toggle(
      "retry",
      /repeat|interrupted|unavailable|again/i.test(note),
    );
    if (note) {
      if (label.textContent !== note) label.textContent = note;
      return;
    }
    if (previewWake && performance.now() >= previewUntil) discard();
    if (
      !awake() &&
      !previewWake &&
      !hearing &&
      (phraseText || interim) &&
      !endTimer
    )
      discard();
    const active = awake() || previewWake;
    bar.classList.toggle("awake", active);
    prompt.placeholder = active
      ? "Tell me what to schedule…"
      : "Say “Hey SlotPilot” to begin";
    const status = reconnecting
      ? "Reconnecting mic…"
      : hearing
        ? active
          ? device && access
            ? "Listening · Tap to finish"
            : "Listening · Hearing you…"
          : "Checking wake phrase · Tap to wake"
        : phraseText
          ? "Listening · Finishing…"
          : active
            ? (currentProposal()
                ? "Say “approve” or “reject” · "
                : "Listening · ") +
              Math.ceil((deadline - performance.now()) / 1000) +
              "s"
            : "Standby · Say “Hey SlotPilot”";
    const shown =
      active && access && device && hearing && interim
        ? "English preview · Tap to finish"
        : status + (active && access && device ? " · Gnani" : "");
    if (label.textContent !== shown) label.textContent = shown;
  }
  function extend() {
    deadline = performance.now() + silence;
    paint();
  }
  function normalize(text) {
    return text
      .toLowerCase()
      .replace(/[^\p{L}\p{M}\p{N}]+/gu, " ")
      .trim();
  }
  function echo(text) {
    // Suppress a late transcription of an entire spoken reply even if the
    // recognizer finishes after playback has already stopped.
    if (spoken && normalize(text) === spoken && spoken.split(" ").length >= 5)
      return true;
    if (!playback && performance.now() >= echoUntil) return false;
    const words = normalize(text);
    return (
      words &&
      (" " + spoken + " ").includes(" " + words + " ") &&
      (words.split(" ").length >= 3 ||
        decision(text, currentProposal()?.approval?.tool) === "approve" ||
        /^(approve (the )?change|reject change|yes|confirm|book it|go ahead)$/.test(
          words,
        ))
    );
  }
  function interrupt() {
    if (!playback) return;
    const old = playback;
    playback = null;
    echoUntil = performance.now() + 1200;
    old.abort();
    extend();
  }
  function accept(text) {
    const now = performance.now();
    reviewDraft = "";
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
      cycle = { proposal: currentProposal() };
      text = phrase.slice(match.index + match[0].length);
    } else {
      text = text.replace(wake, " ");
    }
    // Do not feed filler or garbled background speech back through the speaker.
    const words = normalize(text);
    if (
      words &&
      (/^(?:(?:right|try|uh+|um+|hmm+|ah+|er+|okay|ok|all right|yeah right) ?)+$/.test(
        words,
      ) ||
        (!access &&
          !phraseText &&
          !decision(text, currentProposal()?.approval?.tool) &&
          !/^(?:(?:please|can you|could you|i want to|i need to|let s|actually|no) )?(?:book|schedule|arrange|set up|find|list|show|what|move|cancel|make|reject|approve|yes|yeah|yep|no|confirm|go ahead|avunu|first|second|third|the first|the second|the third|choose|pick|call|rahul|priya|with|i said|i meant|today|tomorrow|at|for|half|an hour|one|fifteen|thirty|forty|sixty|morning|afternoon|evening|repu|\d+)\b/i.test(
            words.replace(/^right (?=(?:book|schedule|list|find)\b)/, ""),
          ) &&
          !/[\u0c00-\u0c7f]/u.test(words)))
    ) {
      if (!phraseText) display("");
      if (!awake()) extend();
      if (turn && !note) {
        note = "Unclear speech · Please repeat";
        clearTimeout(noteTimer);
        noteTimer = setTimeout(() => {
          note = "";
          paint();
        }, 1700);
      }
      return;
    }
    if (note.startsWith("Unclear speech")) {
      clearTimeout(noteTimer);
      note = "";
    }
    extend();
    if (!text.trim()) return;
    if (!access)
      text = text.replace(/^right[, ]+(?=(?:book|schedule|list|find)\b)/i, "");
    phraseText = [phraseText, text.trim()].filter(Boolean).join(" ");
    display(phraseText);
    if (phraseText.length > prompt.maxLength)
      return stop("Request too long. Review your draft.");
    clearTimeout(endTimer);
    endTimer = 0;
    schedule();
  }
  function schedule() {
    if (phraseText && !interim && !endTimer)
      endTimer = setTimeout(
        finish,
        device &&
          currentProposal() &&
          decision(phraseText, currentProposal()?.approval?.tool) === "approve"
          ? 900
          : endOfTurnDelay(phraseText, !!device),
      );
  }
  async function finish() {
    endTimer = 0;
    if (
      !turn ||
      turn.signal.aborted ||
      sending ||
      !phraseText ||
      interim ||
      hearing
    )
      return;
    if (prompt.value !== phraseText) return stop();
    const current = turn;
    const message = phraseText;
    const recovered = fallback;
    fallback = false;
    clearPartial();
    phraseText = "";
    sending = true;
    activity(false);
    prompt.placeholder = hint;
    clearTimeout(retry);
    const last = mic;
    mic = null;
    last?.abort();
    label.textContent = "Thinking…";
    let response;
    try {
      response = await converse(message, cycle, recovered);
    } catch {
      response = "Please check your calendar before retrying.";
    }
    if (current.signal.aborted || current !== turn) return;
    sending = false;
    const controller = (playback = new AbortController());
    spoken = normalize(response);
    deadline = Infinity;
    label.textContent = "Speaking · Interrupt anytime";
    listen();
    if (controller.signal.aborted) return;
    try {
      await output.play(response, controller.signal);
    } catch {
      if (!controller.signal.aborted)
        toast("Could not play the reply. Check the chat.");
    }
    if (playback !== controller || current.signal.aborted) return;
    playback = null;
    echoUntil = performance.now() + 300;
    extend();
  }
  prompt.addEventListener("input", () => {
    if (turn) stop("Hands-free stopped for typing.");
  });
  function listen() {
    const Speech =
      device?.Recognizer ||
      window.SpeechRecognition ||
      window.webkitSpeechRecognition;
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
      rec.onwake = () => {
        if (mic !== rec || awake() || !turn || sending) return;
        prefix = "";
        cycle = { proposal: currentProposal() };
        extend();
      };
      rec.ontranscribed = () => {
        // A turn begun while awake remains valid across slow provider responses.
        if (mic === rec && turn && !turn.signal.aborted) extend();
      };
      rec.onspeechstart = () => {
        if (mic !== rec) return;
        clearTimeout(noteTimer);
        note = "";
        interrupt();
        activity(true);
        if (awake()) {
          extend();
          if (phraseText && !interim) {
            // Wait for the next segment to finish, even during a slow STT call.
            clearTimeout(endTimer);
            endTimer = 0;
          }
          if (interim) settle();
          paint();
        } else paint();
      };
      rec.onspeechend = () => {
        if (mic !== rec) return;
        activity(false);
        if (interim) settle(1300);
        else {
          clearTimeout(endTimer);
          endTimer = 0;
        }
        schedule();
        paint();
      };
      rec.onresult = ({ results }) => {
        if (mic !== rec) return;
        failures = 0;
        reconnecting = false;
        if (finalizing && results.length <= committed && lastPartial) return;
        // Browsers revise the entire non-final suffix, sometimes across
        // multiple results. Append each finalized segment exactly once.
        if (!awake() && !previewWake && (interim || phraseText)) discard();
        interim = previewWake = false;
        while (committed < results.length && results[committed].isFinal) {
          const text = results[committed++][0].transcript.trim();
          if (text && !echo(text)) {
            interrupt();
            accept(text);
          }
          if (mic !== rec) return;
        }
        const partial = [];
        for (let i = committed; i < results.length; i++)
          partial.push(results[i][0].transcript.trim());
        const tail = partial.join(" ").trim();
        if (tail && !echo(tail)) interrupt();
        preview(echo(tail) ? "" : tail);
        if (!interim) schedule();
      };
      rec.onunclear = (reason, localDraft = "") => {
        if (mic !== rec) return;
        // Keep usable words for manual review only. Clear the queued
        // command and all timers so this text cannot trigger a voice action.
        const draft = [phraseText || reviewDraft, localDraft]
          .filter(Boolean)
          .join(" ")
          .trim();
        discard();
        reviewDraft = draft.slice(0, prompt.maxLength);
        if (reviewDraft) display(reviewDraft);
        clearTimeout(noteTimer);
        note = draft
          ? "Part missed · Review draft or repeat"
          : reason || "I missed that. Please repeat.";
        if (awake()) extend();
        else note += " Say Hey SlotPilot.";
        noteTimer = setTimeout(() => {
          note = "";
          paint();
        }, 3500);
        paint();
      };
      rec.onerror = ({ error }) => {
        if (
          mic !== rec ||
          error === "no-speech" ||
          (error === "aborted" && finalizing)
        )
          return;
        if (error === "network") {
          reconnecting = true;
          if (interim) {
            discard();
            toast("Recognition lost connection. Please repeat your request.");
          }
          paint();
          return;
        }
        stop(
          error === "audio-capture"
            ? "No microphone found. Connect one, or type your request."
            : error === "not-allowed" || error === "service-not-allowed"
              ? "Microphone blocked. Allow access to use hands-free mode."
              : "Speech recognition stopped. Check your connection or use Gnani.",
        );
      };
      rec.onend = () => {
        if (mic !== rec) return;
        mic = null;
        activity(false);
        if (interim) {
          settle(1300);
          return;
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
  label.onclick = () => {
    if (
      turn &&
      !sending &&
      !playback &&
      hearing &&
      !note &&
      mic?.finishClip?.()
    )
      return;
    if (
      !turn ||
      sending ||
      playback ||
      awake() ||
      previewWake ||
      (note && !note.startsWith("Wake phrase missed"))
    )
      return;
    clearTimeout(noteTimer);
    note = prefix = "";
    cycle = { proposal: currentProposal() };
    extend();
  };
  stopButton.onclick = () => stop();
  document.addEventListener("visibilitychange", () => {
    if (!turn) return;
    if (document.hidden) {
      // Pause the mic and cancel unsubmitted speech until the tab returns.
      playback?.abort();
      playback = null;
      turn.abort();
      clearTimeout(retry);
      clearInterval(ticker);
      const last = mic;
      mic = null;
      last?.abort();
      if (!sending) discard();
      sending = false;
      device?.close();
      device = null;
      clearTimeout(noteTimer);
      note = "";
      deadline = 0;
      bar.classList.remove("awake");
      label.textContent = "Mic paused";
    } else if (turn.signal.aborted) {
      if (prompt.value.trim()) return stop();
      turn = new AbortController();
      reconnecting = false;
      paint();
      setupDevice();
      ticker = setInterval(paint, 200);
      listen();
    }
  });
  window.addEventListener("pagehide", () => stop());
  return {
    stop,
    // Route a clicked suggestion through the active turn so the next
    // spoken answer refers to the revised proposal.
    suggestion(message) {
      if (!turn || turn.signal.aborted || sending) return false;
      interrupt();
      discard();
      cycle = { proposal: currentProposal() };
      extend();
      phraseText = message;
      display(message);
      finish();
      return true;
    },
    start(language, token, selected) {
      stop();
      if (prompt.value.trim())
        return toast("Send or clear your draft before enabling hands-free.");
      turn = new AbortController();
      engine = selected;
      access = token;
      output = speaker(token, toast);
      lang = language;
      deadline = failures = prefixTime = 0;
      prefix = "";
      bar.hidden = false;
      paint();
      setupDevice();
      ticker = setInterval(paint, 200);
      listen();
    },
  };
}
