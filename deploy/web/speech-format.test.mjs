// node --test deploy/web/speech-format.test.mjs
import test from "node:test";
import assert from "node:assert/strict";
import { isDangling, endOfTurnDelay, spokenCalendarSummary, spokenWhen } from "./speech-format.js";

test("unfinished utterances are held open", () => {
  for (const t of [
    "Schedule a meeting tomorrow at",
    "Book a call with",
    "Move the client call to, um",
    "Book a meeting tomorrow, actually",
    "hey slot pilot book a meeting on",
  ])
    assert.equal(isDangling(t), true, t);
});

test("complete utterances are not held", () => {
  for (const t of [
    "Book a meeting with Rahul tomorrow at 3 PM for 30 minutes.",
    "Approve the change",
    "What meetings do I have tomorrow?",
    "Repu sayantram naalu gantalaku meeting pettu.",
  ])
    assert.equal(isDangling(t), false, t);
});

test("end-of-turn delay", () => {
  assert.equal(endOfTurnDelay("Schedule a meeting tomorrow at", true), 3000);
  assert.equal(endOfTurnDelay("Book it for 3 PM", true), 300);
});

test("spoken time has no abbreviations or symbols", () => {
  const s = spokenWhen({
    starts_at: "2026-12-21T15:00:00+05:30",
    ends_at: "2026-12-21T15:30:00+05:30",
  });
  assert.equal(s, "Monday, December 21, from 3 to 3:30 PM");
  const x = spokenWhen({
    starts_at: "2026-12-21T11:30:00+05:30",
    ends_at: "2026-12-21T12:30:00+05:30",
  });
  assert.equal(x, "Monday, December 21, from 11:30 AM to 12:30 PM");
  assert.doesNotMatch(s + x, /IST|Dec |Mon,|·|–/);
});

test("Telugu time and overnight dates are spoken", () => {
  const event = {starts_at:"2026-12-21T23:30:00+05:30", ends_at:"2026-12-22T00:30:00+05:30"};
  assert.match(spokenWhen(event,true),/నుండి.*వరకు/);
  assert.match(spokenWhen(event),/Monday.*Tuesday/);
});

test("wait for corrections or an unfinished guest addition in both languages", () => {
  for (const text of ["yes but", "wait, add", "Priya kuda", "ప్రియ కూడా"])
    assert.equal(endOfTurnDelay(text,true),3000);
});

test("ten long entries produce a concise, complete English or Telugu reply", () => {
  for (const te of [false, true]) {
    const first = te ? "మొదటి సమావేశం " : "First meeting ";
    const list = Array.from({ length: 10 }, (_, i) => ({
      title: i === 0 ? first + (te ? "పరీక్ష ".repeat(18) : "Planning ".repeat(15)) : "UNSPOKEN " + i,
      starts_at: "2026-12-21T15:00:00+05:30",
    }));
    const reply = spokenCalendarSummary(list, te);
    assert.ok(reply.length < 200);
    assert.match(reply, /^10 /);
    assert.ok(reply.includes(first.trim()));
    assert.doesNotMatch(reply, /UNSPOKEN/);
    assert.match(reply, te ? /మిగతావి తెరపై చూడండి\.$/u : /See the rest on screen\.$/);
  }
});

test("zero or one calendar entry never references other meetings", () => {
  for (const te of [false, true]) {
    const tail = /rest on screen|మిగతావి/u;
    assert.doesNotMatch(spokenCalendarSummary([], te), tail);
    assert.doesNotMatch(spokenCalendarSummary([{title: "Review"}], te), tail);
    assert.match(spokenCalendarSummary([{title: "Review"}], te), /Review/);
  }
});
