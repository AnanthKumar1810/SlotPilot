"""Short transactions around agent calls. Never hold a row lock during inference."""

from uuid import uuid4

from psycopg.types.json import Jsonb

from .scheduling import Conflict, NotFound


def _lock(conn, actor, session_id):
    row = conn.execute(
        """SELECT state,last_turn FROM chat_sessions
           WHERE actor=%s AND id=%s FOR UPDATE""",
        (actor, session_id),
    ).fetchone()
    if row is None:
        raise NotFound("Session not found")
    return row


def _expire(conn, actor, sid, row):
    # An abandoned turn may have already committed a remote calendar change.
    # Preserve the unknown outcome instead of executing that request again.
    changed = conn.execute(
        """UPDATE chat_turns SET finished_at=clock_timestamp(),
           response=jsonb_build_object('status','unverified','request_id',request_id,
               'session_id',session_id,'trace','[]'::jsonb,
               'message','The turn expired. Check the calendar before making another change.')
           WHERE actor=%s AND session_id=%s AND finished_at IS NULL
             AND lease_until<=clock_timestamp()""",
        (actor, sid),
    )
    if changed.rowcount:
        row["state"] = {}
        conn.execute(
            "UPDATE chat_sessions SET state='{}' WHERE actor=%s AND id=%s", (actor, sid)
        )


def begin(conn, actor, session_id, request_id, message, approval=None, recent=None):
    """Return (session UUID, current state, cached response or None).

    Only the exact latest proposal can advance an existing request. A distinct
    turn preserves the original preview and its audit trace after approval.
    """
    with conn.transaction():
        # Serialize even first submissions that have no session ID yet.
        conn.execute(
            "SELECT pg_advisory_xact_lock(hashtextextended(%s,0))",
            (f"chat:{actor}:{request_id}",),
        )
        prior = conn.execute(
            """SELECT session_id FROM chat_turns
            WHERE actor=%s AND request_id=%s ORDER BY turn_no DESC LIMIT 1""",
            (actor, request_id),
        ).fetchone()
        if prior:
            if session_id and session_id != prior["session_id"]:
                raise Conflict("Request belongs to another session")
            session_id = prior["session_id"]
        if session_id is None:
            if approval is not None:
                raise Conflict("Approval needs the original request ID")
            session_id = uuid4()
            conn.execute(
                "INSERT INTO chat_sessions(actor,id) VALUES (%s,%s)",
                (actor, session_id),
            )
        row = _lock(conn, actor, session_id)
        _expire(conn, actor, session_id, row)
        if prior:
            last = conn.execute(
                """SELECT turn_no,message,approval,response,
                started_at>clock_timestamp()-interval '10 minutes' AS fresh
                FROM chat_turns WHERE actor=%s AND request_id=%s
                ORDER BY turn_no DESC LIMIT 1""",
                (actor, request_id),
            ).fetchone()
            if last["message"] != message:
                raise Conflict("Request ID was used for another message")
            response = last["response"]
            if response is None:
                raise Conflict("Request is already running")
            if approval == last["approval"]:
                return session_id, row["state"], response
            if (
                approval is None
                or response.get("status") != "confirm"
                or response.get("proposal") != approval
                or row["last_turn"] != last["turn_no"]
                or not last["fresh"]
            ):
                raise Conflict("Approval is missing, changed or outdated")
            if response.get("target") is not None:
                row["state"]["approved_target"] = response["target"]
        elif approval is not None:
            raise Conflict("Approval needs the original request ID")
        if conn.execute(
            """SELECT 1 FROM chat_turns WHERE actor=%s AND session_id=%s
                           AND finished_at IS NULL""",
            (actor, session_id),
        ).fetchone():
            raise Conflict("Session has an active turn")
        if not prior:
            row["state"].pop("approved_target", None)
        if recent is not None:
            turns = conn.execute(
                """SELECT message,response,started_at>clock_timestamp()-interval '10 minutes' AS fresh
                FROM chat_turns WHERE actor=%s AND session_id=%s AND finished_at IS NOT NULL
                AND started_at>clock_timestamp()-interval '15 minutes'
                ORDER BY turn_no DESC LIMIT 6""",
                (actor, session_id),
            ).fetchall()
            recent.extend(reversed(turns))
        turn_no = row["last_turn"] + 1
        conn.execute(
            "UPDATE chat_sessions SET last_turn=%s WHERE actor=%s AND id=%s",
            (turn_no, actor, session_id),
        )
        conn.execute(
            """INSERT INTO chat_turns(actor,session_id,turn_no,request_id,message,approval)
            VALUES (%s,%s,%s,%s,%s,%s)""",
            (
                actor,
                session_id,
                turn_no,
                request_id,
                message,
                Jsonb(approval) if approval is not None else None,
            ),
        )
        return session_id, row["state"], None


def finish(conn, actor, session_id, request_id, state, response):
    """Save the response (including trace) and context in one commit."""
    with conn.transaction():
        row = _lock(conn, actor, session_id)
        result = conn.execute(
            """UPDATE chat_turns SET response=%s,finished_at=clock_timestamp()
            WHERE actor=%s AND session_id=%s AND turn_no=%s AND request_id=%s
              AND finished_at IS NULL AND lease_until>clock_timestamp()""",
            (Jsonb(response), actor, session_id, row["last_turn"], request_id),
        )
        if not result.rowcount:
            raise Conflict("This turn no longer owns the session")
        conn.execute(
            "UPDATE chat_sessions SET state=%s WHERE actor=%s AND id=%s",
            (Jsonb(state), actor, session_id),
        )


def session(conn, actor, session_id):
    """Read the latest 100 turns in chronological order, scoped to the caller."""
    with conn.transaction():
        row = _lock(conn, actor, session_id)
        _expire(conn, actor, session_id, row)
        turns = conn.execute(
            """SELECT turn_no,request_id,message,response,started_at,finished_at
            FROM chat_turns WHERE actor=%s AND session_id=%s ORDER BY turn_no DESC LIMIT 100""",
            (actor, session_id),
        ).fetchall()
        return {
            "session_id": session_id,
            "state": row["state"],
            "turns": turns[::-1],
            "total": row["last_turn"],
        }
