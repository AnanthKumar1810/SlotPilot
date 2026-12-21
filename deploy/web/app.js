import {
  guestConnection,
  openGuest,
  setGuestTransport,
} from "./guest-session.js";
import { sample, simulate } from "./demo.js";
import { handsFree } from "./wake.js";
import { voiceDialog } from "./voice.js";
import { decision, voiceDecision } from "./decision.js";
import { spokenCalendarSummary, spokenWhen } from "./speech-format.js";
const $ = (id) => document.getElementById(id);
const icons = {
  grid: "M3 3h7v7H3zM14 3h7v7h-7zM3 14h7v7H3zM14 14h7v7h-7z",
  pulse: "M2 12h5l3-9 4 18 3-9h5",
  plug: "m14 4 6 6M8 10l6 6M5 13l6 6M9 17l-4 4m7-13 4-4m0 8 4-4M6 14a5 5 0 0 0 7 4l3-3-7-7z",
  external: "M14 3h7v7m0-7L10 14m0-10H4v16h16v-6",
  spark:
    "M10 3Q10 12 2 12Q10 12 10 21Q10 12 18 12Q10 12 10 3ZM19 2v6m-3-3h6m-3 11v5m-2.5-2.5h5",
  edit: "M12 4H5Q3 4 3 6v13q0 2 2 2h13q2 0 2-2v-7M17 4l3 3m-9 9-4 1 1-4L18 3q1-1 2 0l1 1q1 1 0 2z",
  left: "m15 6-6 6 6 6",
  right: "m9 6 6 6-6 6",
  down: "m6 9 6 6 6-6",
  up: "M12 20V4m-7 7 7-7 7 7",
  arrow: "M4 12h16m-6-6 6 6-6 6",
  mic: "M9 5a3 3 0 0 1 6 0v7a3 3 0 0 1-6 0zM5 10v2a7 7 0 0 0 14 0v-2M12 19v3",
  shield: "M12 2 3.5 5v6q0 7 8.5 11 8.5-4 8.5-11V5ZM8 12l3 3 5-6",
  refresh: "M20 11a8 8 0 1 0-2 7m2-13v6h-6",
  x: "m6 6 12 12M6 18 18 6",
  calendar:
    "M5 5h14q2 0 2 2v12q0 2-2 2H5q-2 0-2-2V7q0-2 2-2zM7 3v4m10-4v4M3 10h18m-13 5h4m-2-2v4",
  clock: "M21 12a9 9 0 1 1-18 0 9 9 0 1 1 18 0M12 7v5l4 2",
  language: "M2 5h13m-7-3v3m4 0Q11 14 3 17m2-9q1 5 7 8m0 5 5-12 5 12m-8-4h6",
};
const icon = (k) =>
  `<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.8" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><path d="${icons[k]}"/></svg>`;
document
  .querySelectorAll("[data-i]")
  .forEach((n) => (n.outerHTML = icon(n.dataset.i)));
const esc = (x) =>
  String(x ?? "").replace(/[&<>"']/g, (c) => "&#" + c.charCodeAt(0) + ";");
const DAY = 86400000,
  H = 3600000,
  zone = 5.5 * H;
const start = (x) => Math.floor((+new Date(x) + zone) / DAY) * DAY - zone;
const today = () => start(Date.now());
const fmt = (t, opts) =>
  new Date(t).toLocaleString("en-US", { timeZone: "Asia/Kolkata", ...opts });
const time = (t) =>
  fmt(t, { hour: "numeric", minute: "2-digit" }).replace(":00 ", " ");
const date = (t) =>
  fmt(t, { weekday: "short", month: "short", day: "numeric" });
const range = (e) => time(e.starts_at) + " – " + time(e.ends_at);
const pretty = (e) => date(e.starts_at) + " · " + range(e) + " IST";
const parse = (t) => Date.parse(t);
const names = {
  "00000000-0000-0000-0000-000000000002": "Rahul",
  "00000000-0000-0000-0000-000000000003": "Priya",
};
const guests = (e) =>
  (e.member_ids || []).map((id) => (Object.hasOwn(names, id) ? names[id] : id));
const colors = ["#735ed5", "#288874", "#dc8758", "#477cbb", "#bd658b"];
const shades = ["", "sky", "mint", "peach", "rose"];
const guestMode = () => token.startsWith("guest.");
let token = "",
  session = null,
  busy = false,
  serial = 0,
  logs = [],
  events = sample(today()),
  offers = [],
  pending = null,
  slots = [],
  draft = {},
  focus = today(),
  notice;
const cols = () => Number($("view").value);
const thread = $("thread"),
  dlg = $("dialog"),
  content = $("content"),
  prompt = $("prompt");
const listener = handsFree({
  converse,
  currentProposal: () => pending,
  prompt,
  bar: $("wake-bar"),
  label: $("wake-label"),
  stopButton: $("wake-stop"),
  toast,
});
function sizeCalendar() {
  const small = innerWidth <= 680;
  for (const o of $("view").options) o.disabled = small && Number(o.value) > 3;
  if (small && cols() > 3) $("view").value = "3";
}
sizeCalendar();
const scenarios = [
  [
    "calendar",
    "",
    "Find time with Rahul & Priya",
    "Find a 45-minute slot with Rahul and Priya tomorrow afternoon",
  ],
  [
    "clock",
    "amber",
    "Resolve a scheduling conflict",
    "Book Design sync tomorrow at 10 AM for 60 minutes",
  ],
  [
    "language",
    "teal",
    "Try a Telugu-English request",
    "Rahul tho repu afternoon meeting schedule cheyyi.",
  ],
];
function toast(s) {
  $("toast").textContent = s;
  $("toast").hidden = false;
  clearTimeout(notice);
  notice = setTimeout(() => ($("toast").hidden = true), 4500);
}
function modal(title, html) {
  listener.stop();
  $("heading").textContent = title;
  content.innerHTML = html;
  if (!dlg.open) dlg.showModal();
}
$("close").onclick = () => dlg.close();
function showLog() {
  modal(
    "Agent activity",
    `<p>${token ? "Tool events returned by the live agent." : "Simulated steps for this sample calendar."} Newest first.</p>` +
      (logs
        .map(
          (l) =>
            `<div class="entry"><small>${esc(l.route)} · ${l.when}</small><strong>${esc(l.msg)}</strong>${l.steps.map((s) => `<div class="line"><code>${esc(s.tool || "Discovered " + s.discovered + " tools")}</code><small>${esc(s.outcome ?? "")}</small></div>`).join("")}<small>${esc(l.state)} · ${l.ms} ms</small></div>`,
        )
        .join("") || "<p>Send a request to see its steps here.</p>") +
      '<div class="actions"><a class="outline" href="/docs" target="_blank" rel="noopener">API docs ↗</a></div>',
  );
}
$("activity").onclick = showLog;
$("workspace").onclick = () => thread.scrollIntoView({ block: "center" });
$("jump").onclick = () =>
  document.querySelector(".calendar").scrollIntoView({ behavior: "smooth" });
function ensureVisible() {
  if (innerWidth <= 900)
    document.querySelector(".assistant").scrollIntoView({ block: "center" });
}
function eventDetails(e) {
  const people = guests(e);
  modal(
    e.kind === "conflict"
      ? "Conflict"
      : e.kind === "offer"
        ? "Proposed time"
        : "Meeting details",
    `<h2>${esc(e.title)}</h2><p>${esc(pretty(e))}</p><p>${people.length ? "Guests · " + esc(people.join(", ")) : "No guests listed"}</p>${e.id ? "<p><small>" + esc(e.id) + "</small></p>" : ""}<div class="actions"></div>`,
  );
  const actions = content.querySelector(".actions");
  function action(label, cb) {
    let b = document.createElement("button");
    b.className = "outline";
    b.textContent = label;
    b.onclick = () => {
      dlg.close();
      ensureVisible();
      cb();
    };
    actions.append(b);
  }
  if (e.kind)
    action("Review in chat", () => (thread.scrollTop = thread.scrollHeight));
  else {
    action("Reschedule", () => {
      prompt.value = "Move " + e.title + " to tomorrow at 4 PM";
      prompt.focus();
    });
    action("Cancel meeting", () => send("Cancel " + e.title));
  }
}
function renderCalendar(go = false) {
  const count = cols(),
    first = focus - (count > 1 ? 1 : 0) * DAY,
    last = first + (count - 1) * DAY;
  const month = (t) => fmt(t, { month: innerWidth < 681 ? "short" : "long" });
  $("month").textContent =
    (month(first) === month(last)
      ? month(first)
      : fmt(first, { month: "short" }) +
        " – " +
        fmt(last, { month: "short" })) +
    " " +
    fmt(last, { year: "numeric" });
  document.documentElement.style.setProperty("--cols", count);
  const dates = $("dates"),
    grid = $("grid"),
    sc = $("scroll");
  const unit = Math.max(65, Math.min(100, Math.round(sc.clientHeight / 8.4)));
  grid.style.setProperty("--hour", unit + "px");
  dates.innerHTML = "<small>IST</small>";
  grid.innerHTML =
    '<div class="times">' +
    Array.from(
      { length: 24 },
      (_, i) =>
        "<span>" + (i % 12 || 12) + (i < 12 ? " AM" : " PM") + "</span>",
    ).join("") +
    "</div>";
  for (let i = 0; i < count; i++) {
    const day = first + i * DAY,
      current = day === today() ? " current" : "";
    const btn = document.createElement("button");
    btn.className = "date" + current;
    btn.innerHTML =
      fmt(day, { weekday: "short" }) +
      "<b>" +
      fmt(day, { day: "numeric" }) +
      "</b>";
    btn.title = date(day);
    btn.onclick = () => {
      focus = day;
      $("view").value = "1";
      renderCalendar(true);
    };
    dates.append(btn);
    const col = document.createElement("div");
    col.className = "day" + current;
    const entries = [...events, ...offers].filter(
      (e) => parse(e.starts_at) < day + DAY && parse(e.ends_at) > day,
    );
    for (const e of entries) {
      const a = Math.max(day, parse(e.starts_at)),
        b = Math.min(day + DAY, parse(e.ends_at)),
        height = ((b - a) / H) * unit;
      const item = document.createElement("button");
      const hue = e.shade ?? shades[e.title.length % 5];
      item.className =
        "event " + hue + " " + (e.kind || "") + (height < 55 ? " compact" : "");
      item.style.top = ((a - day) / H) * unit + 2 + "px";
      item.style.height = Math.max(20, height - 4) + "px";
      if (
        entries.some(
          (other) =>
            other !== e &&
            Boolean(other.kind) !== Boolean(e.kind) &&
            parse(other.starts_at) < b &&
            parse(other.ends_at) > a,
        )
      ) {
        item.style.width = "calc(50% - 4px)";
        item.style.left = e.kind ? "50%" : "2px";
      }
      item.title = e.title + " · " + pretty(e);
      const people = guests(e);
      item.innerHTML =
        "<b>" +
        esc(e.title) +
        "</b>" +
        (height > 38 ? "<small>" + esc(range(e)) + "</small>" : "") +
        (height > 86 && people.length
          ? '<div class="people">' +
            people
              .slice(0, 4)
              .map(
                (p, j) =>
                  `<span class="avatar" style="background:${colors[(i + j) % 5]}">${esc(
                    p
                      .split(" ")
                      .map((w) => w[0])
                      .join("")
                      .slice(0, 2)
                      .toUpperCase(),
                  )}</span>`,
              )
              .join("") +
            "</div>"
          : "");
      item.onclick = () => eventDetails(e);
      col.append(item);
    }
    if (current) {
      let n = document.createElement("div");
      n.className = "now";
      n.style.top = ((Date.now() - day) / H) * unit + "px";
      col.append(n);
    }
    grid.append(col);
  }
  if (go) {
    const target = offers[0]?.starts_at;
    sc.scrollTop = target
      ? Math.max(0, ((parse(target) - start(target)) / H - 1.5) * unit)
      : unit * 8.55;
  }
}
function move(d) {
  focus += d * cols() * DAY;
  renderCalendar();
}
$("prev").onclick = () => move(-1);
$("next").onclick = () => move(1);
$("view").onchange = () => renderCalendar(true);
$("today").onclick = () => {
  focus = today();
  renderCalendar(true);
};
window.addEventListener("resize", () => {
  sizeCalendar();
  renderCalendar();
});
async function request(path, body, key = token) {
  const response = await connection.send(path, {
    method: body ? "POST" : "GET",
    headers: {
      Authorization: "Bearer " + key,
      ...(body ? { "Content-Type": "application/json" } : {}),
    },
    body: body ? JSON.stringify(body) : undefined,
    redirect: "error",
    cache: "no-store",
    signal: AbortSignal.timeout(60000),
  });
  if (!response.ok && key.startsWith("guest.")) {
    const reason = await response.json().catch(() => ({}));
    const failure = Error(reason.detail || "Guest service unavailable.");
    failure.status = response.status;
    failure.code = reason.code;
    throw failure;
  }
  if (!response.ok)
    throw Error(
      {
        401: "Check the organizer API token.",
        403: "Access denied.",
        409: "This proposal changed or expired. Ask again.",
        422: "Check your input and retry.",
      }[response.status] ||
        "Request failed (" +
          response.status +
          "). Check the calendar before retrying.",
    );
  return response.json();
}
async function calendar(key) {
  if (key.startsWith("guest."))
    return request("/review/guest/calendar", null, key);
  let rows = [];
  for (let page = 0; page < 50; page++) {
    const more = await request(
      "/appointments?limit=100&offset=" + page * 100,
      null,
      key,
    );
    rows.push(...more);
    if (more.length < 100) return rows;
  }
  throw Error("Too many meetings to display safely.");
}
async function refresh(manual = false) {
  const n = ++serial;
  try {
    const data = token ? await calendar(token) : events;
    if (n !== serial) return;
    events = data;
    renderCalendar();
    if (manual) toast("Calendar refreshed");
  } catch (e) {
    if (n === serial) toast(e.message);
  }
}
$("refresh").onclick = () => refresh(true);
setInterval(() => {
  if (!document.hidden && !busy && !expired) refresh();
}, 60000);
function toggle(key, rows) {
  saved = false;
  historyItems = [];
  $("memory").hidden = true;
  token = key;
  serial++;
  events = rows;
  logs = [];
  $("counter").hidden = true;
  $("mode").classList.toggle("live", !!key);
  $("mode").textContent = guestMode()
    ? "Guest calendar"
    : key
      ? "Live mode"
      : "Local demo";
  $("connect").innerHTML =
    icon("plug") +
    (guestMode() ? "Organizer" : key ? "Disconnect" : "Connect live");
  $("hint").textContent = guestMode()
    ? "Private for 30 min · Changes reset on reload"
    : key
      ? "Live calendar · Review changes before approval."
      : "Demo changes stay in this tab.";
  focus = today();
  reset();
  renderCalendar(true);
}
$("connect").onclick = () => {
  if (busy) return toast("Wait for the current request to finish.");
  if (token && !guestMode()) {
    location.reload();
    return;
  }
  modal(
    "Connect live calendar",
    `<p>Use the organizer API_TOKEN from the SlotPilot operator. Never enter a Gemini or Gnani key.</p><form id="auth"><label>Organizer token<input id="token" type="password" required autocomplete="off" spellcheck="false" maxlength="256"></label><p>Held in memory until you disconnect or reload. This opens the shared demo calendar. Use fictional meeting details only.</p><p class="error" id="auth-error" role="alert"></p><button class="primary">Connect calendar</button></form>`,
  );
  $("token").focus();
  $("auth").onsubmit = async (e) => {
    e.preventDefault();
    const form = e.currentTarget,
      btn = form.querySelector("button"),
      key = $("token").value.trim();
    if (!key) return;
    btn.disabled = true;
    btn.textContent = "Connecting…";
    try {
      const rows = await calendar(key);
      if (!dlg.open || !form.isConnected) return;
      toggle(key, rows);
      dlg.close();
      toast("Connected to the live calendar");
    } catch (err) {
      form.querySelector(".error").textContent = err.message;
      btn.disabled = false;
      btn.textContent = "Connect calendar";
    }
  };
};
dlg.addEventListener("close", () => {
  content.replaceChildren();
});
function reset() {
  listener.stop();
  if (busy) return;
  session = null;
  offers = [];
  slots = [];
  draft = {};
  pending = null;
  prompt.value = "";
  thread.className = "empty";
  thread.innerHTML = `<div class="welcome"><div class="art"></div><h1>What can I schedule?</h1><p>Tell me who, when, and for how long.</p><div class="scenarios">${scenarios.map(([symbol, color, title]) => `<button><span class="tile ${color}">${icon(symbol)}</span>${title}${icon("arrow")}</button>`).join("")}</div></div>`;
  thread.querySelectorAll("button").forEach(
    (b, i) =>
      (b.onclick = () => {
        if (i === 1 && token && !guestMode()) {
          const conflict = events.find(
            (e) =>
              parse(e.starts_at) > Date.now() &&
              parse(e.starts_at) % 60000 === 0,
          );
          if (conflict) {
            const t = conflict.starts_at,
              when = new Date(parse(t) + zone).toISOString().slice(0, 10);
            send(
              "Book Design sync " + when + " at " + time(t) + " for 60 minutes",
            );
            return;
          }
          modal(
            "Create a conflict scenario",
            '<p>Your live calendar has no upcoming meeting to overlap. Approve a team meeting first, then start a new conversation and choose this scenario again.</p><button class="primary" id="create">Preview a team meeting</button>',
          );
          $("create").onclick = () => {
            dlg.close();
            send(
              "Find a 45-minute slot with Rahul and Priya tomorrow afternoon, then book the first one",
            );
          };
          return;
        }
        send(scenarios[i][3]);
      }),
  );
  renderCalendar();
}
$("reset").onclick = reset;
function append(cls, html) {
  const node = document.createElement("div");
  node.className = cls;
  node.innerHTML = html;
  thread.append(node);
  return node;
}
function suggest(message) {
  if (!busy && !listener.suggestion(message)) return send(message);
}
function choices(options) {
  const bar = append("actions removable", "");
  for (const [label, cb] of options) {
    const b = document.createElement("button");
    b.className = "chip";
    b.textContent = label;
    b.onclick = cb;
    bar.append(b);
  }
}
function guestEditLabel(tool, args) {
  if (!guestMode() || tool !== "reschedule_appointment") return null;
  const original = events.find((e) => e.id === args.id);
  if (!original) return null;
  const added = guests(args).filter((n) => !guests(original).includes(n));
  const moved = parse(original.starts_at) !== parse(args.starts_at);
  const resized = parse(original.ends_at) !== parse(args.ends_at);
  if (added.length)
    return (
      "Add " + added.join(", ") + (moved || resized ? " and update time" : "")
    );
  if (!moved && resized) return "Change duration";
  return null;
}
function reply(r, message) {
  pending = null;
  offers = [];
  slots = r.result?.slots?.slice(0, 3) || [];
  if (r.status !== "confirm")
    append(
      "bubble",
      esc(
        r.language !== "te-IN" && r.status === "conflict" && slots.length
          ? "That time overlaps another meeting. The first open alternative starts at " +
              pretty(slots[0]) +
              "."
          : r.message,
      ),
    );
  if (r.status === "confirm" && r.proposal) {
    pending = {
      message,
      request_id: r.request_id,
      session_id: r.session_id,
      approval: r.proposal,
    };
    const args = { ...r.target, ...r.proposal.arguments };
    const label =
      guestEditLabel(r.proposal.tool, args) ||
      {
        book_appointment: "Book meeting",
        reschedule_appointment: "Reschedule meeting",
        cancel_appointment: "Cancel meeting",
        add_member: "Add guest",
        remove_member: "Remove guest",
      }[r.proposal.tool];
    const box = append(
      "actionbox",
      `<small>Approval required · ${esc(label)}</small><strong>${esc(args.title)}</strong>${esc(pretty(args))}<div>${esc(guests(args).join(", "))}</div>${args.member_id ? "<div>Guest · " + esc(names[args.member_id] || args.member_id) + "</div>" : ""}<div class="removable"><small>${$("wake-bar").hidden ? "Type" : "Say"} “approve” or “reject”</small><div class="actions"><button class="primary">Approve</button><button class="outline">Reject</button></div></div>`,
    );
    if (guestMode() && r.proposal.tool === "book_appointment" && guests(args).length === 1) {
      const hint = document.createElement("small");
      hint.textContent = "Wrong name? Say or type “Spell the name” followed by the letters.";
      box.querySelector(".removable").prepend(hint);
    }
    box.querySelector(".primary").onclick = () => send("Approve", pending);
    box.querySelector(".outline").onclick = () => send("Reject proposal");
    offers = [{ ...args, kind: "offer", title: args.title }];
    if (
      r.proposal.tool === "book_appointment" &&
      parse(args.ends_at) - parse(args.starts_at) !== H
    )
      choices([
        ["Make it an hour", () => suggest("Actually, make it an hour.")],
      ]);
  } else if (slots.length) {
    offers = slots.map((s, i) => ({
      ...s,
      kind: "offer",
      title: "Option " + (i + 1),
    }));
    if (r.status === "conflict" && r.requested)
      offers.unshift({
        ...r.requested,
        title: "Conflict · " + r.requested.title,
        kind: "conflict",
      });
    choices(
      slots.map((s, i) => [
        date(s.starts_at) + " · " + range(s),
        () => suggest(["First", "Second", "Third"][i] + " one."),
      ]),
    );
    if (r.status === "conflict" && r.requested && !r.requested.id)
      choices([
        [
          "Name the first option Project Discussion",
          () => suggest("Yeah, call it Project Discussion."),
        ],
      ]);
  } else if (
    guestMode() &&
    r.status === "completed" &&
    r.result?.starts_at &&
    !r.result.cancelled
  ) {
    const length =
      (parse(r.result.ends_at) - parse(r.result.starts_at)) / 60000;
    choices(
      [30, 45, 60]
        .filter((n) => n !== length)
        .map((n) => [
          `Change to ${n} min`,
          () => suggest(`Change that to ${n} minutes`),
        ]),
    );
  } else if (r.result?.appointments) {
    for (const e of r.result.appointments.slice(0, 12))
      choices([[e.title + " · " + pretty(e), () => eventDetails(e)]]);
  } else if (r.status === "clarify" && /how long|duration/i.test(r.message)) {
    choices([
      ["30 min", () => suggest("30 minutes")],
      ["45 min", () => suggest("45 minutes")],
    ]);
  }
  if (offers.length || r.result?.starts_at) {
    const t = (offers[0] || r.result).starts_at;
    focus = start(t);
    renderCalendar(true);
    if (!offers.length)
      $("scroll").scrollTop = Math.max(
        0,
        ((parse(t) - focus) / H - 1.5) *
          parseFloat($("grid").style.getPropertyValue("--hour")),
      );
    if (innerWidth <= 900)
      choices([["View calendar", () => $("jump").click()]]);
  } else renderCalendar();
}

async function converse(message, cycle, recovered) {
  if (busy) throw Error();
  const choice = voiceDecision(message, pending, cycle, recovered);
  prompt.value = "";
  if (choice === "missing") return "There is no pending change to confirm.";
  if (choice === "clarify") {
    cycle.proposal = pending;
    return "Nothing changed. Check the proposal and give an explicit decision or correction.";
  }
  const r = await send(
    choice === "reject" ? "Reject proposal" : message,
    choice === "approve" ? pending : null,
    true,
  );
  if (!r)
    return guestMode()
      ? "Check the error in chat before retrying."
      : "I couldn't complete the request. Please check your calendar before trying again.";
  const te = r.language === "te-IN";
  const when = (e) => spokenWhen(e, te);
  if (pending) {
    const a = { ...r.target, ...r.proposal.arguments };
    const edit = guestEditLabel(pending.approval.tool, a);
    const action = {
      book_appointment: "Book",
      cancel_appointment: "Cancel",
      reschedule_appointment: "Reschedule",
      add_member: "Add a guest to",
      remove_member: "Remove a guest from",
    }[r.proposal.tool];
    const people = guests(a).join(", ");
    const repeatNames =
      !a.member_id && a.title === "Meeting with " + guests(a).join(" and ");
    const spokenPeople = repeatNames ? "" : people;
    const guest = a.member_id
      ? " Guest: " + (names[a.member_id] || a.member_id) + "."
      : "";
    const teAction = {
      book_appointment: "పెట్టాలా",
      cancel_appointment: "రద్దు చేయాలా",
      reschedule_appointment: "మార్చాలా",
    }[r.proposal.tool];
    if (!a.starts_at || !a.ends_at)
      return "Please review the full proposal on screen.";
    const description =
      te && teAction
        ? a.title +
          (spokenPeople ? ", " + spokenPeople + " తో" : "") +
          ", " +
          when(a) +
          " " +
          teAction +
          "?"
        : action +
          " " +
          a.title +
          ", " +
          when(a) +
          (spokenPeople ? ", with " + spokenPeople : "") +
          "." +
          guest;
    if (
      !action ||
      !a.title ||
      !a.starts_at ||
      !a.ends_at ||
      description.length > 360
    )
      return "Please review the full proposal on screen before approving.";
    cycle.proposal = pending;
    if (edit && !te)
      return (
        edit +
        ". " +
        a.title +
        (spokenPeople ? ", with " + spokenPeople : "") +
        ", " +
        when(a) +
        ". Shall I proceed?"
      );
    return te && teAction ? description : description + " Shall I proceed?";
  }
  if (slots.length) {
    if (te) return r.message + " " + slots.map(when).join(". ");
    return (
      (r.status === "conflict" ? "That time conflicts. " : "") +
      "Available times. " +
      slots.map((s, i) => "Option " + (i + 1) + ", " + when(s)).join(". ") +
      ". Which one?"
    );
  }
  const list = r.result?.appointments;
  if (Array.isArray(list)) return spokenCalendarSummary(list, te);
  return r.message || "Done.";
}
async function send(raw, approval = null, voice = false) {
  if (!voice) listener.stop();
  let message = raw.trim();
  if (!message || busy) return;
  if (!voice && !approval && !pending && decision(message) === "approve")
    return toast("There is no pending change to confirm.");
  if (!voice && !approval && pending) {
    const choice = decision(message, pending.approval.tool);
    if (choice === "approve") approval = pending;
    if (choice === "reject") message = "Reject proposal";
    if (choice === "clarify")
      return toast("Please confirm or reject the displayed proposal.");
  }
  if (thread.classList.contains("empty")) {
    thread.className = "";
    thread.replaceChildren();
  }
  thread.querySelectorAll(".removable").forEach((b) => b.remove());
  append("bubble user", esc(message));
  const wait = append("bubble", "Checking…");
  activeTurn = [wait.previousElementSibling, wait];
  thread.scrollTop = thread.scrollHeight;
  busy = true;
  prompt.value = "";
  $("reset").disabled = true;
  document.querySelector(".send").disabled = true;
  const t = performance.now();
  const sentWith = token;
  const payload = approval || {
    message,
    session_id: session,
    request_id: crypto.randomUUID(),
  };
  try {
    const r = token
      ? await request(
          guestMode() ? "/review/guest/chat" : "/agent/chat",
          payload,
        )
      : simulate(payload, { events, draft, slots, pending, day: today() });
    if (guestMode() && r.remaining) memoryHint(r.remaining);
    if (saved && r.exchange)
      historyItems = [...historyItems, r.exchange].slice(-100);
    session = r.session_id;
    activeTurn = null;
    wait.remove();
    logs.unshift({
      msg: message,
      state: r.status,
      steps: r.trace || [],
      route: token ? r.planner : "Demo simulation",
      ms: Math.round(performance.now() - t),
      when: time(Date.now()),
    });
    $("counter").hidden = false;
    $("counter").textContent = logs.length;
    thread.querySelectorAll(".removable").forEach((b) => b.remove());
    reply(r, payload.message);
    const b = append("log", "");
    const link = document.createElement("button");
    link.innerHTML =
      icon("pulse") +
      esc(token ? r.planner : "Demo") +
      " · " +
      (r.trace || []).filter((x) => x.tool).length +
      (r.trace?.filter((x) => x.tool).length === 1
        ? " tool step "
        : " tool steps ") +
      icon("right");
    link.onclick = showLog;
    b.append(link);
    if (
      r.status === "completed" ||
      r.status === "conflict" ||
      r.status === "unverified"
    )
      await refresh();
    return r;
  } catch (err) {
    activeTurn = null;
    wait.remove();
    if (
      guestMode() &&
      !approval &&
      message !== "Reject proposal" &&
      !prompt.value
    )
      prompt.value = raw;
    append(
      "bubble error",
      esc(err.message) + " Check the calendar before retrying.",
    );
    if (token !== sentWith || err.reconnectFailed) return;
    if (
      guestMode() &&
      !approval &&
      pending &&
      err.code === "planner_unavailable" &&
      [429, 503].includes(err.status)
    ) {
      // Only a guaranteed pre-execution failure can restore the previous card.
      // A fresh object invalidates the old microphone cycle.
      const old = pending;
      append(
        "bubble",
        "Your edit wasn't applied. This is the previous proposal.",
      );
      reply(
        {
          status: "confirm",
          proposal: old.approval,
          session_id: old.session_id,
          request_id: old.request_id,
        },
        old.message,
      );
      return;
    }
    pending = null;
    // Keep the conversation (and its draft) after a transient provider failure.
    if (!guestMode() && ![429, 503].includes(err.status)) session = null;
    offers = [];
    await refresh();
  } finally {
    busy = false;
    $("reset").disabled = false;
    document.querySelector(".send").disabled = false;
    thread.scrollTop = thread.scrollHeight;
  }
}
$("composer").onsubmit = (e) => {
  e.preventDefault();
  send(prompt.value);
};
prompt.onkeydown = (e) => {
  if (e.key === "Enter" && !e.shiftKey && !e.isComposing) {
    e.preventDefault();
    send(prompt.value);
  }
};
$("voice").onclick = () =>
  voiceDialog({ modal, dlg, content, token, prompt, listener });

let saved = false,
  preferences = {},
  historyItems = [];
function memoryHint(left) {
  $("hint").textContent =
    (saved ? "Saved · 30 days" : "Resets on reload") +
    " · " +
    left.chat +
    " turns · " +
    left.voice +
    " voice inputs left";
}
function describeMemory(item) {
  const e = item.meeting;
  return (
    esc(item.reply) +
    (e?.starts_at
      ? "<br><strong>" +
        esc(e.title) +
        "</strong><br>" +
        esc(pretty(e)) +
        "<br>" +
        esc(guests(e).join(", "))
      : "")
  );
}
function restoreMemory(data) {
  saved = data.memory;
  preferences = data.preferences || {};
  historyItems = data.history || [];
  $("memory").hidden = !data.can_save;
  $("memory").textContent = saved ? "Memory on" : "Memory";
  if (!saved) return;
  $("mode").textContent = "Saved calendar";
  memoryHint(data.remaining);
  session = data.session_id;
  if (!session) return;
  thread.className = "";
  thread.replaceChildren();
  const current = historyItems.filter((h) => h.conversation === session);
  for (const [i, item] of current.entries()) {
    append("bubble user", esc(item.user));
    if (i === current.length - 1 && data.pending) {
      const p = data.pending;
      if (
        p.approval.tool !== "cancel_appointment" &&
        parse(p.approval.arguments.starts_at) <= Date.now()
      )
        append(
          "bubble",
          "That proposed time has passed. Please choose another time.",
        );
      else
        reply(
          {
            status: "confirm",
            proposal: p.approval,
            request_id: p.request_id,
            session_id: session,
          },
          p.message,
        );
    } else append("bubble", describeMemory(item));
  }
  if (data.slots?.length && !data.pending)
    reply(
      {
        status: "completed",
        message: "Available times from your last request",
        result: { slots: data.slots },
      },
      "",
    );
  thread.scrollTop = thread.scrollHeight;
}
$("memory").onclick = () => {
  if (busy) return toast("Wait for the current request to finish.");
  const history = historyItems
    .slice()
    .reverse()
    .map(
      (item) =>
        "<article><small>" +
        esc(
          new Date(item.at).toLocaleString("en-IN", {
            timeZone: "Asia/Kolkata",
          }),
        ) +
        " IST</small><p>" +
        esc(item.user) +
        "</p>" +
        describeMemory(item) +
        "</article>",
    )
    .join("");
  modal(
    saved ? "Saved memory" : "Remember this calendar",
    `
 <p>${saved ? "This browser can reopen your saved calendar." : "Save this calendar, attendees, proposals, settings and up to 100 recent exchanges for 30 days on the server. Anyone using this browser profile can reopen them. Use fictional details only."}</p>
 <p>Relevant context goes to Gemini. Memory does not save audio. Clearing browser cookies removes access. Use Clear memory to delete the saved data.</p>
 <form id="memory-form">
 <label>Default length in minutes · 0 to ask each time<input type="number" id="pref-duration" min="0" max="480" required value="${preferences.minutes ?? 0}"></label>
 <div class="hours"><label>Suggest from (IST)<input required type="number" id="pref-start" min="0" max="23" value="${preferences.start ?? 8}"></label>
 <label>Until (IST, 24h)<input required type="number" id="pref-end" min="1" max="24" value="${preferences.end ?? 21}"></label></div>
 <p id="memory-error" role="alert" class="error"></p>
 <div class="actions"><button class="primary">${saved ? "Save preferences" : "Enable memory"}</button>
 ${saved ? '<button type="button" class="outline" id="forget">Clear memory</button>' : ""}</div>
 </form>
 ${saved ? '<details class="recall"><summary>Recent history (' + historyItems.length + ")</summary>" + (history || "Your next exchange will appear here.") + "</details>" : ""}`,
  );
  const submit = async (action) => {
    if (busy) return;
    busy = true;
    const form = $("memory-form");
    form.querySelectorAll("button").forEach((b) => (b.disabled = true));
    try {
      await request("/review/guest/memory", {
        action,
        minutes: Number($("pref-duration").value),
        start: Number($("pref-start").value),
        end: Number($("pref-end").value),
      });
      location.reload();
    } catch (e) {
      if (form.isConnected) {
        $("memory-error").textContent = e.message;
        form.querySelectorAll("button").forEach((b) => (b.disabled = false));
      } else toast(e.message);
    } finally {
      busy = false;
    }
  };
  $("memory-form").onsubmit = (e) => {
    e.preventDefault();
    submit("save");
  };
  if (saved)
    $("forget").onclick = () => {
      $("memory-error").textContent =
        "Delete this saved calendar, history, preferences and pending changes permanently? Your organizer calendar is unaffected.";
      $("forget").textContent = "Delete saved data";
      $("forget").onclick = () => submit("clear");
    };
};

let activeTurn = null,
  expired = false,
  expiryTimer;
const connection = guestConnection(
  () => token,
  reconnect,
  () => session,
);
setGuestTransport(connection);

function watchExpiry(data) {
  clearTimeout(expiryTimer);
  expired = false;
  expiryTimer = setTimeout(() => {
    if (token !== data.access) return;
    // Avoid generating sessions forever in an idle tab. Keep the editor intact.
    expired = true;
    if (busy) return;
    if ($("memory-form")) dlg.close();
    events = [];
    offers = [];
    pending = null;
    slots = [];
    logs = [];
    historyItems = [];
    $("counter").hidden = true;
    $("memory").hidden = true;
    thread.replaceChildren();
    renderCalendar();
    $("mode").textContent = "Guest session paused";
    $("hint").textContent = "Your next request reconnects automatically.";
    if (document.hasFocus() && prompt.value.trim()) resumeGuest();
  }, data.expires_in * 1000);
}
function resumeGuest() {
  if (expired && guestMode() && !busy)
    connection
      .renew(token)
      .catch(() => toast("We’ll reconnect when you send your request."));
}
window.addEventListener("focus", resumeGuest);
prompt.addEventListener("focus", resumeGuest);
function reconnect(data) {
  const wasSaved = saved;
  const previous = session;
  token = data.access;
  serial++;
  events = data.events;
  offers = [];
  slots = [];
  pending = null;
  session = null;
  logs = [];
  $("counter").hidden = true;
  $("mode").textContent = "Guest calendar";
  thread.className = "";
  thread.replaceChildren();
  restoreMemory(data);
  memoryHint(data.remaining);
  const note = saved
    ? "Reconnected to your saved calendar."
    : "Reconnected to a new guest calendar. Previous temporary meetings have reset.";
  append("bubble", esc(note));
  if (activeTurn) thread.append(...activeTurn);
  renderCalendar();
  watchExpiry(data);
  if (wasSaved !== saved || (saved && previous && previous !== session))
    throw Error("Calendar changed. Review your request before resending.");
}
async function startWorkspace() {
  const controls = [
    prompt,
    $("connect"),
    $("voice"),
    $("reset"),
    document.querySelector(".send"),
  ];
  controls.forEach((c) => (c.disabled = true));
  try {
    const data = await openGuest();
    toggle(data.access, data.events);
    restoreMemory(data);
    watchExpiry(data);
  } catch {
    toggle("", sample(today()));
    $("hint").textContent = "Local only · Reload to retry Gemini and Gnani.";
  } finally {
    controls.forEach((c) => (c.disabled = false));
  }
}
startWorkspace();
