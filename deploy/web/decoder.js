const grammar = [
  "hey slot pilot",
  "hey slot pilot book a meeting with rahul",
  "schedule a meeting with rahul and priya",
  "book a meeting with priya",
  "book a meeting with rahul",
  "schedule a meeting with priya",
  "please set up a call with rahul",
  "find time with rahul and priya tomorrow afternoon",
  "can you book a meeting with",
  "tomorrow at three pm for thirty minutes",
  "today at ten am for fifteen minutes",
  "one two three four five six seven eight nine ten eleven twelve",
  "forty five minutes",
  "an hour",
  "half an hour",
  "first second third one",
  "yes no",
  "list my meetings",
  "right",
  "try",
  "project review tomorrow morning evening for sixty minutes",
  "[unk]",
];
// Isolate the WASM runtime from the page and calendar credentials.
let model;
const sessions = new Map();
async function init() {
  const response = await fetch(
    "https://cdn.jsdelivr.net/npm/vosk-browser@0.0.8/dist/vosk.js",
    {
      credentials: "omit",
      integrity:
        "sha384-nqyY8clHf93uBYFkgkACShMTuvE3U57yXSJaf0Ws+XgzcoUe6OB/1BiOfHqKOWeg",
    },
  );
  if (!response.ok) throw Error("Download failed");
  const url = URL.createObjectURL(
    new Blob([await response.arrayBuffer()], { type: "text/javascript" }),
  );
  try {
    importScripts(url);
  } finally {
    URL.revokeObjectURL(url);
  }
  model = await Vosk.createModel(
    "https://ccoreilly.github.io/vosk-browser/models/vosk-model-small-en-us-0.15.tar.gz",
    -1,
  );
  postMessage({ event: "ready" });
}
init().catch(() => postMessage({ event: "failure" }));
onmessage = ({ data: { id, op, frame, guided } }) => {
  if (op === "start") {
    const decoder = new model.KaldiRecognizer(
      16000,
      guided ? JSON.stringify(grammar) : undefined,
    );
    decoder.setWords(true);
    sessions.set(id, decoder);
    for (const event of ["result", "partialresult"])
      decoder.on(event, (d) => postMessage({ id, event, result: d.result }));
  } else if (op === "audio")
    sessions.get(id)?.acceptWaveformFloat(frame, 16000);
  else if (op === "final") sessions.get(id)?.retrieveFinalResult();
  else if (op === "remove") {
    sessions.get(id)?.remove();
    sessions.delete(id);
  }
};
