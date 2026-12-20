import test from "node:test";
import assert from "node:assert/strict";
import { guestConnection } from "./guest-session.js";

const chat = "/review/guest/chat";
const options = (body) => ({
  headers: { Authorization: "Bearer guest.old" },
  body: JSON.stringify(body),
});
function setup(t, fail = false) {
  let key = "guest.old",
    opens = 0;
  const calls = [];
  const connection = guestConnection(
    () => key,
    (data) => {
      key = data.access;
    },
    () => null,
    async () => {
      opens++;
      if (fail) throw Error("offline");
      return { access: "guest.new" };
    },
  );
  t.mock.method(globalThis, "fetch", async (path, init) => {
    calls.push(init);
    return init.headers.Authorization === "Bearer guest.new"
      ? Response.json({})
      : Response.json({ code: "guest_expired" }, { status: 401 });
  });
  return { calls, send: connection.send, opens: () => opens };
}
test("reconnect reuses the exact request and drops the expired session", async (t) => {
  const { calls, send } = setup(t);
  const turn = {
    message: "రేపు Rahul meeting",
    request_id: "id",
    session_id: "stale",
  };
  assert.equal((await send(chat, options(turn))).status, 200);
  assert.deepEqual(JSON.parse(calls[1].body), { ...turn, session_id: null });
});
test("refresh and voice share a single renewal, including later speech", async (t) => {
  const { calls, send, opens } = setup(t);
  const clip = new Blob(["recording"]);
  await Promise.all([
    send("/review/guest/calendar", options()),
    send("/review/voice", { ...options(), body: clip }),
  ]);
  assert.equal(opens(), 1);
  assert.equal(calls.filter((x) => x.body === clip).length, 2);
  await send("/review/speak", options("hello"));
  assert.equal(calls.length, 5);
});
test("do not replay decisions or memory writes", async (t) => {
  for (const [path, body] of [
    [chat, { approval: {} }],
    [chat, { message: "Reject proposal" }],
    ["/review/guest/memory", { action: "clear" }],
  ]) {
    const { send, calls } = setup(t);
    await assert.rejects(send(path, options(body)), /Reconnected/);
    assert.equal(calls.length, 1);
    t.mock.restoreAll();
  }
});
test("failed reconnect is bounded", async (t) => {
  const { send, calls, opens } = setup(t, true);
  await assert.rejects(send(chat, options({ message: "hello" })), /reconnect/);
  assert.equal(calls.length, 1);
  assert.equal(opens(), 1);
});
test("organizer errors, quota and identity failures do not start new guests", async (t) => {
  const { send, opens } = setup(t);
  await send("/agent/chat", { headers: { Authorization: "Bearer organizer" } });
  for (const status of [401, 429, 503]) {
    t.mock.method(globalThis, "fetch", async () =>
      Response.json({ detail: "error" }, { status }),
    );
    assert.equal((await send(chat, options({}))).status, status);
  }
  assert.equal(opens(), 0);
});
