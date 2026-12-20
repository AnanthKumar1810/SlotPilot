// Pure helpers for the voice turn manager and spoken replies (unit-tested in Node).

// A transcript that stops on a preposition, article, filler or correction word
// is almost certainly unfinished ("Schedule a meeting tomorrow at…").
const DANGLING =
  /(?:^|\s)(?:at|on|with|and|for|to|from|by|around|about|until|the|a|an|um+|uh+|er+|hmm+|actually|wait|so|then|maybe|make it|i mean|but|instead of|include|add|invite|extend by|kuda|kooda|kani|కానీ|కూడా|తో)[\s,.…-]*$/i;
export function isDangling(text) {
  return DANGLING.test(String(text).trim());
}
// How long to wait after a finalized segment before sending the turn.
export function endOfTurnDelay(text, device) {
  if (isDangling(text)) return 3000;
  return device ? 300 : 1300;
}

const zone = { timeZone: "Asia/Kolkata" };
function clock(iso) {
  const parts = new Date(iso)
    .toLocaleString("en-US", { ...zone, hour: "numeric", minute: "2-digit" })
    .split(/\s+/u);
  return { t: parts[0].replace(/:00$/, ""), m: parts[1] };
}
// "Monday, December 21, from 3 to 3:30 PM" — no abbreviations, symbols or zone codes.
export function spokenWhen(e, te = false) {
  const start = new Date(e.starts_at), end = new Date(e.ends_at);
  const locale = te ? "te-IN" : "en-US";
  const date = (d) => d.toLocaleDateString(locale, {...zone, day:"numeric", month:"long", weekday:"long"});
  const time = (d) => d.toLocaleTimeString(locale, {...zone, hour:"numeric", minute:"2-digit"});
  const overnight = date(start) !== date(end);
  if (te || overnight)
    return date(start) + ", " + time(start) + (te ? " నుండి " : " to ") +
      (overnight ? date(end) + ", " : "") + time(end) + (te ? " వరకు" : "");
  const a = clock(e.starts_at),
    b = clock(e.ends_at);
  const day = new Date(e.starts_at).toLocaleString("en-US", {
    ...zone,
    weekday: "long",
    month: "long",
    day: "numeric",
  });
  return (
    day +
    ", from " +
    (a.m === b.m ? a.t : a.t + " " + a.m) +
    " to " +
    b.t +
    " " +
    b.m
  );
}
