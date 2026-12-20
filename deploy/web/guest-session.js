// Only renew on a server-confirmed, pre-execution expiry. An ambiguous
// network failure (especially during approval) must never replay a write.
export async function openGuest() {
  const response = await fetch("/review/guest", {
    method: "POST",
    headers: { "X-SlotPilot": "guest" },
    redirect: "error",
    cache: "no-store",
    signal: AbortSignal.timeout(45000),
  });
  if (!response.ok) throw Error("Guest service unavailable");
  const data = await response.json();
  if (
    !data.access?.startsWith("guest.") ||
    !Array.isArray(data.events) ||
    !Number.isFinite(data.expires_in) ||
    data.expires_in <= 0
  )
    throw Error("Invalid guest session");
  return data;
}

export function guestConnection(
  current,
  install,
  currentSession,
  open = openGuest,
) {
  let flight;
  function renew(old) {
    if (!current().startsWith("guest.")) throw Error("Calendar changed.");
    if (current() !== old) return Promise.resolve();
    if (!flight) {
      flight = open()
        .then((data) => {
          if (current() !== old) throw Error("Calendar changed.");
          install(data);
        })
        .finally(() => {
          flight = null;
        });
    }
    return flight;
  }
  async function send(path, options) {
    if (!options.headers.Authorization?.startsWith("Bearer guest."))
      return fetch(path, options);
    const key = current();
    if (!key.startsWith("guest.")) throw Error("Calendar changed.");
    const attempt = (access, body) =>
      fetch(path, {
        ...options,
        body,
        headers: { ...options.headers, Authorization: "Bearer " + access },
      });
    const response = await attempt(key, options.body);
    if (response.status !== 401) return response;
    const reason = await response
      .clone()
      .json()
      .catch(() => null);
    if (reason?.code !== "guest_expired") return response;
    try {
      await renew(key);
    } catch {
      const error = Error(
        current() === key
          ? "Couldn’t reconnect. Your message is still here. Try again."
          : "Calendar changed. Review your request before resending.",
      );
      error.reconnectFailed = true;
      throw error;
    }
    options.signal?.throwIfAborted();
    let body = options.body;
    if (path === "/review/guest/chat") {
      const turn = JSON.parse(body);
      if (turn.approval || turn.message === "Reject proposal")
        throw Error(
          "Reconnected. No decision was sent. Review the meeting again.",
        );
      // Reuse the request ID but never send an expired conversation ID.
      turn.session_id = turn.session_id ? currentSession() : null;
      body = JSON.stringify(turn);
    } else if (
      !["/review/guest/calendar", "/review/voice", "/review/speak"].includes(
        path,
      )
    ) {
      throw Error("Reconnected. Review your settings and try again.");
    }
    const next = current();
    if (!next.startsWith("guest.")) throw Error("Calendar changed.");
    return attempt(next, body);
  }
  return { renew, send };
}

// Voice capture and playback can outlive the credential they started with.
let transport;
export function setGuestTransport(connection) {
  transport = connection;
}
export function voiceFetch(path, options) {
  return transport ? transport.send(path, options) : fetch(path, options);
}
