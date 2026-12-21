import test from "node:test";
import assert from "node:assert/strict";
import { decision, voiceDecision } from "./decision.js";
const card = { approval: { tool: "book_appointment" } };
const cycle = { proposal: card };
test("spoken affirmative applies only to the active card", () => {
  for (const phrase of [
    "Yes!",
    "approve",
    "Approve it.",
    "Please approve the change",
    "yes, confirm",
    "go ahead",
    "book it",
    "avunu",
    "అవును",
    "marpunu amodinchu",
    "approve cheyyi",
  ])
    assert.equal(voiceDecision(phrase, card, cycle, false), "approve", phrase);
});
test("rejection and negation discard only the proposal", () => {
  for (const phrase of [
    "No.",
    "reject",
    "reject it",
    "no thanks",
    "cancel that",
    "don't approve it",
    "vaddu",
    "vaddudu",
    "వద్దు",
  ])
    assert.equal(voiceDecision(phrase, card, cycle, false), "reject", phrase);
});
test("unrelated, ambiguous, partial and stale speech cannot authorize a change", () => {
  for (const phrase of [
    "yes but make it an hour",
    "do not approve",
    "I am not sure",
    "approve if free",
    "yesterday",
    "no, make it 5",
    "never mind",
    "okay",
    "should I approve it?",
  ])
    assert.notEqual(
      voiceDecision(phrase, card, cycle, false),
      "approve",
      phrase,
    );
  assert.equal(voiceDecision("approve", null, cycle, false), "missing");
  assert.equal(voiceDecision("approve", { ...card }, cycle, false), "clarify");
  assert.equal(voiceDecision("yes", card, cycle, true), "clarify");
  const cancel = { approval: { tool: "cancel_appointment" } };
  for (const phrase of ["book it", "cancel it"])
    assert.equal(
      voiceDecision(phrase, cancel, { proposal: cancel }, false),
      "clarify",
    );
});

test("natural decisions are bound to the reviewed proposal", () => {
  for (const phrase of [
    "I am approving",
    "I’m approving it.",
    "I accept",
    "Amodistunnanu",
    "నేను ఆమోదిస్తున్నాను",
    "Nenu aamodisthunnanu.",
    "I confirm",
    "ఆమోదిస్తున్నాను",
    "అంగీకరిస్తున్నాను",
  ]) {
    assert.equal(voiceDecision(phrase, card, cycle, false), "approve", phrase);
    assert.equal(voiceDecision(phrase, null, cycle, false), "missing");
    assert.equal(voiceDecision(phrase, { ...card }, cycle, false), "clarify");
    assert.equal(voiceDecision(phrase, card, cycle, true), "clarify");
  }
  for (const phrase of [
    "Accepted?",
    "Amodistunnanu?",
    "Nenu amodistunnanu if free",
    "Amodinchavaddu",
    "ఆమోదిస్తున్నాను?",
    "Proceed?",
    "yep?",
    "అంగీకరిస్తున్నాను?",
    "I am approving?",
    "not accepted",
    "I am not approving",
    "Approved if available",
    "Accepted but make it an hour",
    "Rahul accepted",
    "I approve, wait",
    "I'm approving only if Priya accepts",
  ])
    assert.notEqual(
      voiceDecision(phrase, card, cycle, false),
      "approve",
      phrase,
    );
});

test("natural confirmations and interrupted edits remain distinct", () => {
  for (const text of [
    "I agree to the proposal",
    "Go ahead with it",
    "sare cheyyi",
    "ఆమోదించండి",
  ])
    assert.equal(voiceDecision(text, card, cycle, false), "approve");
  for (const text of [
    "Go ahead with it?",
    "Wait, I agree to it but change the time",
    "Go ahead with it unless Rahul is busy",
    "Yes but",
  ])
    assert.notEqual(voiceDecision(text, card, cycle, false), "approve");
});

test("ambiguous Gnani transcripts ask for a fresh explicit decision", () => {
  for (const text of [
    "Accepted", "Accepted?", "Accepted.", "Accepted!", "Accepted…", "Approved!", "Confirmed", "Angikarinchara?", "Sare che", "Amodinsevadu", "khali ga unte ameodisthanu",
  ]) assert.equal(voiceDecision(text, card, cycle, false), "clarify");
  assert.equal(decision("Accepted.", "book_appointment"), "approve");
  for (const text of ["Angikaristhunnanu", "Nenu amodisthunnanu", "I approve"]) {
    assert.equal(voiceDecision(text, card, cycle, false), "approve");
    assert.equal(voiceDecision(text, card, cycle, true), "clarify");
  }
});

test("Telugu yes-but edits are passed through without approving", () => {
  const text = "Avunu kani oka ganta cheyyi";
  assert.equal(voiceDecision(text, card, cycle, false), null);
  assert.equal(voiceDecision(text, card, cycle, true), "clarify");
});
