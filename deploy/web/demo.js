// The sample calendar is isolated in memory. No demo action calls an API.
const H = 3600000;
const team = ["Rahul", "Priya"];
const span = (date, from, hours) => ({
  starts_at: new Date(date + from * H).toISOString(),
  ends_at: new Date(date + (from + hours) * H).toISOString(),
});
export function sample(day) {
  const data = [
    [
      -1,
      9,
      1.5,
      "Sprint planning",
      "sky",
      ["Anika Shah", "Rahul", "Dev Kumar"],
    ],
    [-1, 12, 1, "Lunch break", "peach"],
    [-1, 14.5, 1.5, "Design review", "", ["Priya", "Dev Kumar"]],
    [0, 9.5, 1, "Team sync", "mint"],
    [0, 11, 1.5, "Product review", "", team],
    [0, 15.5, 1, "1:1 with Rahul", "sky", ["Rahul"]],
    [1, 10, 1.5, "Focus time", "peach"],
    [1, 14, 1, "Client call", "sky"],
    [1, 16, 1.5, "Weekly review", "mint", ["Priya", "Anika Shah"]],
    [2, 9, 1, "Standup", ""],
    [2, 11.5, 1.5, "UX workshop", "rose", ["Nikhil Rao", "Priya", "Rahul"]],
    [2, 15, 1, "Deep work", "peach"],
    [3, 10, 1.5, "Roadmap", "mint", ["Rahul", "Priya"]],
    [3, 13.5, 1, "Team lunch", "peach"],
    [3, 16, 1, "Retro", ""],
    [4, 11, 1.5, "Planning", "sky"],
    [5, 14, 1, "Team catch-up", "mint"],
  ];
  return data.map(([d, h, n, title, shade, member_ids = []], i) => ({
    id: "sample-" + i,
    title,
    shade,
    member_ids,
    ...span(day + d * 24 * H, h, n),
  }));
}
export function simulate(p, { events, draft, slots, pending, day }) {
  const text = p.message.toLowerCase(),
    tomorrow = day + 24 * H;
  const steps = [];
  const step = (tool) => steps.push({ tool, outcome: "simulated" });
  const done = (status, message, extra = {}) => ({
    status,
    message,
    request_id: p.request_id,
    session_id: "sample",
    trace: steps,
    ...extra,
  });
  const clarify = (msg) => done("clarify", msg);
  function busy(s, ignore) {
    return events.some(
      (e) =>
        e.id !== ignore && e.starts_at < s.ends_at && e.ends_at > s.starts_at,
    );
  }
  function options(args, start, duration, conflict = false) {
    step("suggest_slots");
    const slots = [];
    for (let t = start; t + duration <= start + 24 * H && slots.length < 3;) {
      const s = span(t, 0, duration / H);
      if (!busy(s, args.id)) {
        slots.push(s);
        t += duration;
      } else t += 15 * 60000;
    }
    draft.base = args;
    return done(
      conflict ? "conflict" : "completed",
      conflict
        ? "That time overlaps an existing meeting. Try one of these alternatives."
        : "These times are open in the sample calendar. Choose a slot to review.",
      { requested: args, result: { slots } },
    );
  }
  function propose(args, tool = "book_appointment") {
    if (tool !== "cancel_appointment") {
      step("check_availability");
      const start = Date.parse(args.starts_at);
      if (busy(args, args.id))
        return options(args, start, Date.parse(args.ends_at) - start, true);
    }
    return done("confirm", "Review this change", {
      proposal: { tool, arguments: args },
    });
  }
  if (p.approval && pending) {
    const { arguments: a, tool } = pending.approval;
    const item = { ...a, id: a.id || crypto.randomUUID() };
    step(tool);
    const i = events.findIndex((e) => e.id === item.id);
    if (i >= 0) events.splice(i, 1);
    if (tool !== "cancel_appointment") events.push(item);
    return done(
      "completed",
      (tool === "cancel_appointment"
        ? "Cancelled "
        : i >= 0
          ? "Moved "
          : "Booked ") +
        a.title +
        " in the sample calendar.",
      { result: item },
    );
  }
  if (text === "reject proposal" || text === "no")
    return done("completed", "Proposal discarded. No changes made.");
  if (/^(show|list|what)/.test(text)) {
    step("list_appointments");
    return done("completed", "Here are your sample meetings.", {
      result: { appointments: events },
    });
  }
  if (text.startsWith("cancel ")) {
    const e = events.find((e) => e.title.toLowerCase() === text.slice(7));
    return e
      ? propose(e, "cancel_appointment")
      : clarify("Select a meeting on the calendar to cancel it.");
  }
  // Hold the guest and time across the same short spoken turns as live chat.
  const clean = text
    .trim()
    .replace(/[.?!]+$/, "")
    .replace(/^(?:can you|could you|i want to|i need to|please) /, "")
    .replace(/^(book|schedule|arrange|set up) (?:a )?phone call/, "$1 a call")
    .replace(/a\.m\b/g, "am")
    .replace(/p\.m\b/g, "pm")
    .replace(/\b([ap]) m\b/g, "$1m")
    .replace(
      /\b(one|two|three|four|five|six|seven|eight|nine|ten|eleven|twelve) (?=[ap]m\b)/g,
      (_, word) =>
        String(
          1 +
            "one two three four five six seven eight nine ten eleven twelve"
              .split(" ")
              .indexOf(word),
        ) + " ",
    );
  const meeting = clean.match(
    /^(?:please )?(?:schedule|set up|book|arrange) (?:a )?(?:meeting|call) with (rahul|priya)(?: and (rahul|priya))?(?= |$)/,
  );
  const guest = clean.match(
    /^(?:(?:i said|i meant|with|no|actually)[, ]+)*(rahul|priya)$/,
  );
  if (
    !meeting &&
    /^(?:schedule|set up|book|arrange) (?:a )?(?:meeting|call)(?: with\b.*)?$/.test(
      clean,
    )
  ) {
    draft.meeting = { people: [] };
  }
  if (guest && draft.meeting)
    draft.meeting.people = [guest[1] === "rahul" ? "Rahul" : "Priya"];
  if (meeting || draft.meeting) {
    if (meeting)
      draft.meeting = {
        people: [meeting[1], meeting[2]]
          .filter(Boolean)
          .map((n) => (n === "rahul" ? "Rahul" : "Priya")),
      };
    const info = draft.meeting;
    if (/\btomorrow\b/.test(clean)) info.day = tomorrow;
    if (/\btoday\b/.test(clean)) info.day = day;
    const clock = clean.match(/\b(1[0-2]|[1-9])(?::([0-5]\d))?\s*(am|pm)\b/);
    if (clock)
      info.hour =
        (Number(clock[1]) % 12) +
        (clock[3] === "pm" ? 12 : 0) +
        Number(clock[2] || 0) / 60;
    if (/\b(morning|afternoon|evening)\b/.test(clean))
      info.window = clean.includes("morning")
        ? 9
        : clean.includes("afternoon")
          ? 12
          : 17;
    const duration = clean.match(
      /\b(\d+|thirty|fifteen|forty five|sixty)\s*[- ]?minutes?\b/,
    );
    if (duration)
      info.minutes =
        Number(duration[1]) ||
        { thirty: 30, fifteen: 15, "forty five": 45, sixty: 60 }[duration[1]];
    if (/half (?:an )?hour/.test(clean)) info.minutes = 30;
    else if (/(?:an|one|1) hour/.test(clean)) info.minutes = 60;
    if (!info.people.length)
      return clarify("I missed the name. Who should I invite, Rahul or Priya?");
    const who = info.people.join(" and ");
    if (!info.day)
      return clarify(
        "When should I schedule the meeting with " +
          who +
          "? Tell me the day, start time and duration.",
      );
    if (info.hour == null && !info.window)
      return clarify("What time should I look for?");
    if (!info.minutes || info.minutes > 240)
      return clarify("How long should the meeting with " + who + " be?");
    delete draft.meeting;
    const base = { title: "Meeting with " + who, member_ids: info.people };
    if (info.hour == null)
      return options(base, info.day + info.window * H, info.minutes * 60000);
    return propose({
      ...base,
      ...span(info.day, info.hour, info.minutes / 60),
    });
  }
  if (text.includes("repu")) {
    draft.waiting = true;
    return clarify("How long should the meeting with Rahul be?");
  }
  if (draft.waiting || text.startsWith("find ")) {
    draft.waiting = false;
    const mins = Number(text.match(/(\d+)[ -]min/)?.[1] || 30);
    if (mins < 1 || mins > 240)
      return clarify("Choose between 1 and 240 minutes.");
    return options(
      {
        title: "Team meeting",
        member_ids: text.includes("priya") ? team : ["Rahul"],
      },
      tomorrow + 12 * H,
      mins * 60000,
    );
  }
  if (pending && text.includes("make it an hour")) {
    const a = pending.approval.arguments;
    return propose(
      { ...a, ...span(Date.parse(a.starts_at), 0, 1) },
      pending.approval.tool,
    );
  }
  if (slots.length) {
    const i = text.includes("second")
      ? 1
      : text.includes("third")
        ? 2
        : /first|call it/.test(text)
          ? 0
          : -1;
    if (slots[i])
      return propose(
        {
          ...draft.base,
          ...slots[i],
          ...(text.includes("call it") ? { title: "Project Discussion" } : {}),
        },
        draft.base.id ? "reschedule_appointment" : "book_appointment",
      );
  }
  const match = p.message.match(
    /^(book|move) (.+?) (?:to )?(today|tomorrow) at (\d{1,2})(?::(\d\d))? ?(am|pm)(?: for (\d+) minutes?)?$/i,
  );
  if (match) {
    const [, verb, title, when, h, m, period, len] = match;
    const old =
      verb.toLowerCase() === "move" &&
      events.find((e) => e.title.toLowerCase() === title.toLowerCase());
    if (!old && verb.toLowerCase() === "move")
      return clarify("Check the meeting title.");
    if (
      +h < 1 ||
      +h > 12 ||
      +(m || 0) > 59 ||
      (len && (+len < 1 || +len > 1440))
    )
      return clarify("Check the time and duration.");
    const hour =
      (+h % 12) +
      (period.toLowerCase() === "pm" ? 12 : 0) +
      Number(m || 0) / 60;
    return propose(
      {
        title,
        member_ids: [],
        ...old,
        ...span(
          when.toLowerCase() === "today" ? day : tomorrow,
          hour,
          old
            ? (Date.parse(old.ends_at) - Date.parse(old.starts_at)) / H
            : Number(len || 30) / 60,
        ),
      },
      old ? "reschedule_appointment" : "book_appointment",
    );
  }
  return clarify(
    "I missed that request. Would you like to book a meeting or list your meetings?",
  );
}
