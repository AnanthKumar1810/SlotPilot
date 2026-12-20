// Local fallback when the browser has no installed voice. meSpeak 2.0.2
// (GPL), unmodified files from https://github.com/mikolalysenko/mespeak
async function resource(path, hash) {
  const res = await fetch(
    "https://cdn.jsdelivr.net/npm/mespeak@2.0.2/" + path,
    { credentials: "omit", integrity: "sha384-" + hash },
  );
  if (!res.ok) throw Error();
  return path.endsWith(".js") ? res.blob() : res.json();
}
function load(blob) {
  const url = URL.createObjectURL(
    new Blob([blob], { type: "text/javascript" }),
  );
  try {
    importScripts(url);
  } finally {
    URL.revokeObjectURL(url);
  }
}
async function init() {
  const [engine, api, config, voice] = await Promise.all([
    resource(
      "src/ESpeak.js",
      "ytsIDtyOhMAfUHhEi/dD9cD6wDDc429GHqM9kAQMwDCKh2udPhGbAY+H3pps0gtc",
    ),
    resource(
      "src/index.js",
      "JY9gVc8Cv/SNB+26cVOLgSnNzrNZVG7gmuNt7gNvGD7BP74sLgoAAg+cBbNUZCWw",
    ),
    resource(
      "src/mespeak_config.json",
      "DeuHx8FJE7jsc2dd93NEZ1TnypwpVOLgjIoRTrdGGb4bWJTokOqs5+BQhnccQvZ5",
    ),
    resource(
      "voices/en/en-us.json",
      "qdHdC/nNPBsxKGRH6leE6oWie2rXBl+oNUd8D+gf6VW5Q34ICL99s5eWYozcrAAp",
    ),
  ]);
  self.module = {};
  load(engine);
  const factory = self.module.exports;
  self.require = () => factory;
  load(api);
  const tts = self.module.exports;
  tts.loadConfig(config);
  tts.loadVoice(voice);
  return tts;
}
let ready;
self.onmessage = async ({ data }) => {
  try {
    ready ??= init();
    const tts = await ready;
    const audio = new Uint8Array(
      tts.speak(data.text, { speed: 159, rawdata: "array" }),
    );
    postMessage({ id: data.id, audio }, [audio.buffer]);
  } catch {
    postMessage({ id: data.id, error: true });
  }
};
