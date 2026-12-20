"""Bounded scheduling loop. Only MCP can read or change the calendar."""

import asyncio
import json
import os
import re
from datetime import datetime, timedelta
from uuid import UUID
from zoneinfo import ZoneInfo

from jsonschema import Draft202012Validator, FormatChecker

from . import access, explicit, planner, reviewer
from .schemas import Appointment, Interval

WRITES = {
    "book_appointment": "Booked",
    "reschedule_appointment": "Rescheduled",
    "cancel_appointment": "Cancelled",
    "add_member": "Added guest to",
    "remove_member": "Removed guest from",
}
READS = {"get_appointment", "list_appointments", "check_availability", "suggest_slots"}
MAX_STEPS = 5


def contradicts_request(message, name):
    """Veto obvious intent mismatches before presenting a model-selected write."""
    text = " ".join(message.casefold().replace("’", "'").split())
    text = re.sub(r"^(?:(?:can|could|would) you |please )+", "", text)
    if explicit.negated_write(text):
        return True
    if re.match(r"^(?:show|list|get|display|read|look up|check|what|when|who)\b", text):
        return True
    expected = {
        "cancel_appointment": r"(?:cancel|delete|call off)",
        "reschedule_appointment": r"(?:move|reschedule|shift)",
        "book_appointment": r"(?:book|schedule|create)",
        "add_member": r"(?:add|invite)",
        "remove_member": r"remove",
    }
    return any(
        tool != name and re.match(verb + r"\b", text) for tool, verb in expected.items()
    )


def preview_message(name, args, target):
    """Display the actual operation, even if a client only renders message."""
    action = {
        "book_appointment": "Book",
        "cancel_appointment": "Cancel",
        "reschedule_appointment": "Reschedule",
        "remove_member": "Remove guest",
        "add_member": "Add guest",
    }[name]
    title = json.dumps((target or args).get("title", ""), ensure_ascii=False)
    when = args if "starts_at" in args else target or {}
    guests = (
        args.get("member_ids", [])
        if name == "book_appointment"
        else [args["member_id"]]
        if "member_id" in args
        else []
    )
    people = " Guest IDs: " + ", ".join(guests) + "." if guests else ""
    return f"{action} {title} ({when.get('starts_at')} to {when.get('ends_at')})?{people} Review before confirming."


def approved_tool(tool):
    # Annotations are an additional check, never a source of authorization.
    policy = tool.annotations
    if not policy or policy.openWorldHint is not False:
        return False
    if tool.name in READS:
        return policy.readOnlyHint is True
    destructive = tool.name in {
        "cancel_appointment",
        "reschedule_appointment",
        "remove_member",
    }
    return (
        tool.name in WRITES
        and policy.readOnlyHint is False
        and policy.destructiveHint is destructive
    )


def verified(name, args, receipt, record):
    try:
        saved = Appointment.model_validate(receipt)
        current = Appointment.model_validate(record)
        if current != saved or current.id != UUID(
            args.get("appointment_id", str(current.id))
        ):
            return False
        if name == "cancel_appointment":
            return current.cancelled
        if current.cancelled:
            return False
        if name in {"book_appointment", "reschedule_appointment"}:
            times = Interval.model_validate(
                {k: args[k] for k in ("starts_at", "ends_at")}
            )
            if (times.starts_at, times.ends_at) != (current.starts_at, current.ends_at):
                return False
            return name == "reschedule_appointment" or (
                current.title == args["title"].strip()
                and set(current.member_ids)
                == {UUID(uid) for uid in args.get("member_ids", [])}
            )
        present = UUID(args["member_id"]) in current.member_ids
        return present if name == "add_member" else not present
    except (KeyError, ValueError, TypeError):
        return False


def summarize(result):
    if "appointments" in result:
        return f"Found {len(result['appointments'])} meeting(s) on this page."
    if "slots" in result:
        lead = (
            "The window is free."
            if result["available"]
            else "The full window is unavailable."
        )
        return f"{lead} Found {len(result['slots'])} suggested slot(s)."
    return (
        f"{result['title']} starts at {result['starts_at']}."
        if not result["cancelled"]
        else "This appointment was cancelled."
    )


def grounded(message, args, history, state=None):
    """Guest IDs must be explicit. Resolve a meeting by one matching title only."""
    text = message.casefold()
    ids = set(re.findall(r"\b[0-9a-f]{8}-(?:[0-9a-f]{4}-){3}[0-9a-f]{12}\b", text))
    guests = list(args.get("member_ids", []))
    if "member_id" in args:
        guests.append(args["member_id"])
    state = state or {}
    draft = state.get("draft", {}).get("proposal", {}).get("arguments", {})
    active = state.get("active", {})
    allowed = set(ids)
    for fields in [draft, active, state.get("pending", {})]:
        allowed.update(fields.get("member_ids", []))
        if fields.get("member_id"):
            allowed.add(fields["member_id"])
    if os.getenv("SLOTPILOT_DEMO_NAMES") == "1":
        allowed.update(reviewer.DEMO.values())
    if any(uid.lower() not in allowed for uid in guests):
        return False
    target = args.get("appointment_id", "").lower()
    if not target:
        return True
    # A resolved follow-up already contains the appointment UUID. Never let a
    # generated title override an explicit ID or confuse a guest with the target.
    explicit = ids - {uid.lower() for uid in guests}
    if explicit:
        return explicit == {target}
    if target in ids:
        return False

    # Only a whole title in a direct request can identify a meeting implicitly.
    # More complex requests need an explicit UUID to avoid inferring intent.
    text = re.sub(
        r"^(?:(?:can|could|would) you )?(?:please )?",
        "",
        " ".join(text.split()).rstrip(".!?"),
    )
    command = re.fullmatch(r"(?:get|show|cancel|delete|call off) (.+)", text)
    move = re.fullmatch(r"(?:move|reschedule|shift) (.+?) (?:to|for) (.+)", text)
    if not command and not move:
        return target == draft.get("appointment_id") and text.startswith(
            ("actually ", "actually, ", "make it ")
        )
    title = (command or move)[1].strip()
    if title in {"it", "that meeting", "this meeting"}:
        return target == (draft.get("appointment_id") or active.get("id"))
    if move and re.search(r"\b(cancel|delete|move|reschedule|book)\b", move[2]):
        return False
    if len(title) >= 2 and title[0] in {"'", '"'} and title[-1] == title[0]:
        title = title[1:-1].strip()
    if len(title) < 3 or re.fullmatch(
        r"(?:it|this|that|them|one|all|everything|(?:my |the |this |that |a |an )?"
        r"(?:meetings?|appointments?|events?|one))",
        title.removesuffix("."),
    ):
        return False

    # A full page may hide a duplicate on the next page. Only an untruncated
    # list starting at zero proves uniqueness for this snapshot.
    for item in reversed(history):
        if item["tool"] != "list_appointments":
            continue
        options = item["arguments"]
        rows = item["result"]["appointments"]
        if options.get("offset", 0) or len(rows) >= options.get("limit", 50):
            return False
        matches = [
            row["id"].lower()
            for row in rows
            if not row["cancelled"] and row["title"].strip().casefold() == title
        ]
        return matches == [target]
    return False


class Run:
    def __init__(self, request):
        self.request = request
        self.trace = []
        self.state = {}
        self.recent = []
        self.actor = None
        self.pending = False
        self.previous = None
        self.model = bool(
            os.getenv("AGENT_MODEL", "").strip()
            and os.getenv("AGENT_MODEL_URL", "").strip()
        )

        self.route = (
            "approval" if request.approval else ("model" if self.model else "local")
        )

    def answer(self, status, message, **extra):
        return {
            "request_id": str(self.request.request_id),
            "status": status,
            "message": message,
            "planner": self.route,
            "trace": self.trace,
            **extra,
        }

    def unknown(self):
        return self.answer(
            "unverified",
            "The change may have committed. Check the calendar before retrying with the same request ID.",
        )

    async def invoke(self, session, name, args, *, purpose):
        for attempt in (1, 2):
            step = {
                "tool": name,
                "purpose": purpose,
                "attempt": attempt,
                "outcome": "pending",
            }
            self.trace.append(step)
            try:
                result = await asyncio.wait_for(
                    session.call_tool(name, args), timeout=6
                )
            except TimeoutError:
                step["outcome"] = "timeout"
                if attempt == 1:
                    continue
                raise
            data = result.structuredContent or {}
            if not result.isError:
                step["outcome"] = "ok"
                return data, None
            code = data.get("status", 502)
            step["outcome"] = code
            if code != 503 or attempt == 2:
                return None, code

    async def run(self, session):
        catalog = await session.list_tools()
        tools = {
            t.name: {"description": t.description, "inputSchema": t.inputSchema}
            for t in catalog.tools
            if approved_tool(t)
        }
        self.trace.append({"discovered": len(tools)})
        if not self.request.approval:
            search = reviewer.search(
                self.request.message,
                datetime.now(ZoneInfo("Asia/Kolkata")),
                os.getenv("SLOTPILOT_DEMO_NAMES") == "1",
            )
            if search:
                self.route = "deterministic"
            if isinstance(search, dict):
                return self.answer("clarify", search["clarify"])
            if search:
                window, choice = search
                if "suggest_slots" not in tools:
                    return self.answer("failed", "Slot search unavailable.")
                result, error = await self.invoke(
                    session, "suggest_slots", window, purpose="find_shared_slots"
                )
                if error:
                    return self.answer(
                        "failed", "Could not verify shared availability.", code=error
                    )
                if not choice:
                    return self.answer(
                        "completed",
                        summarize(result),
                        result=result,
                        search_window=window,
                    )
                index = ("first", "second", "third").index(choice)
                if (
                    index >= len(result["slots"])
                    or not self.model
                    or "book_appointment" not in tools
                ):
                    return self.answer(
                        "clarify",
                        "No reservation made. Select an available interval explicitly.",
                        result=result,
                    )
                slot = result["slots"][index]
                proposal = {
                    "tool": "book_appointment",
                    "arguments": {
                        "title": "Team meeting",
                        "member_ids": window["member_ids"],
                        "starts_at": slot["starts_at"],
                        "ends_at": slot["ends_at"],
                    },
                }
                return self.answer(
                    "confirm",
                    preview_message("book_appointment", proposal["arguments"], None),
                    proposal=proposal,
                    result=result,
                )
        history = []
        seen = set()
        now = datetime.now(ZoneInfo("Asia/Kolkata"))
        for _ in range(MAX_STEPS):
            try:
                # memory.begin has already matched any approval to the stored turn.
                decision = self.request.approval or await planner.plan(
                    self.request.message,
                    tools,
                    history,
                    now,
                    context=planner.context_for(self.state, self.recent)
                    if self.model
                    else None,
                )
                if decision.get("route") in {"explicit_routed", "deterministic"}:
                    self.route = decision["route"]
                    decision = {k: v for k, v in decision.items() if k != "route"}
            except ValueError:
                return self.answer(
                    "failed", "Planner unavailable or returned an invalid decision."
                )
            if decision.get("clarify"):
                if decision.get("awaiting_duration"):
                    return self.answer(
                        "clarify",
                        decision["clarify"],
                        awaiting_duration=decision["awaiting_duration"],
                    )
                return self.answer("clarify", decision["clarify"])
            if decision.get("finish") and history:
                result = history[-1]["result"]
                if re.search(
                    r"\b(book|schedule|cancel|add|invite|move|reschedule|remove|create|change|delete)\b",
                    self.request.message,
                    re.IGNORECASE,
                ):
                    return self.answer(
                        "clarify",
                        "No change made. Specify the exact action and target.",
                        result=result,
                    )
                return self.answer("completed", summarize(result), result=result)
            name = decision.get("tool")
            args = decision.get("arguments")
            if name not in tools or not isinstance(args, dict):
                return self.answer("failed", "No supported tool was selected.")
            schema = tools[name]["inputSchema"] | {"additionalProperties": False}
            if {"idempotency_key", "expected_version"}.intersection(
                args
            ) or not Draft202012Validator(
                schema, format_checker=FormatChecker()
            ).is_valid(args):
                return self.answer(
                    "clarify",
                    "Please check the meeting ID, participants and timestamps.",
                )
            if (
                self.model
                and not self.request.approval
                and name in WRITES
                and contradicts_request(self.request.message, name)
            ):
                return self.answer(
                    "clarify",
                    "The suggested action conflicts with your request. No changes made. Which action do you want?",
                )
            if not self.request.approval and not grounded(
                self.request.message, args, history, self.state
            ):
                return self.answer(
                    "clarify", "Please provide the exact meeting and guest UUIDs."
                )
            signature = json.dumps([name, args], sort_keys=True)
            if signature in seen:
                return self.answer(
                    "stopped",
                    "Repeated scheduling step. Please specify the exact request.",
                )
            seen.add(signature)
            if name in WRITES:
                if "get_appointment" not in tools:
                    return self.answer(
                        "failed", "Cannot verify changes with this server."
                    )
                if self.model and name == "book_appointment":
                    window = {
                        k: args[k]
                        for k in ("starts_at", "ends_at", "member_ids")
                        if k in args
                    }
                    if "check_availability" not in tools:
                        return self.answer("failed", "Preflight tool unavailable.")
                    check, error = await self.invoke(
                        session,
                        "check_availability",
                        window,
                        purpose="preflight_availability",
                    )
                    if error:
                        return self.answer(
                            "failed", "Unable to check the requested time.", code=error
                        )
                    if not check["available"]:
                        if "suggest_slots" not in tools:
                            return self.answer(
                                "conflict", "The selected time is unavailable."
                            )
                        start = datetime.fromisoformat(window["starts_at"])
                        elapsed = datetime.fromisoformat(window["ends_at"]) - start
                        minutes, seconds = divmod(elapsed, timedelta(minutes=1))
                        if seconds or not 1 <= minutes <= 1440 or start.year == 9999:
                            return self.answer(
                                "conflict",
                                "Choose a new time and whole-minute duration.",
                            )
                        slots, error = await self.invoke(
                            session,
                            "suggest_slots",
                            window
                            | {
                                "ends_at": (start + timedelta(days=1)).isoformat(),
                                "duration_minutes": minutes,
                                "limit": 3,
                            },
                            purpose="suggest_alternatives",
                        )
                        if error:
                            return self.answer(
                                "failed", "No suggestions available.", code=error
                            )
                        return self.answer(
                            "conflict",
                            (
                                "The requested time was taken. Use the first alternative at "
                                + slots["slots"][0]["starts_at"]
                                + "?"
                            )
                            if slots["slots"]
                            else "No free slots. Choose another time.",
                            result=slots,
                            requested=args,
                        )
                if self.model and name != "book_appointment":
                    target, error = await self.invoke(
                        session,
                        "get_appointment",
                        {"appointment_id": args["appointment_id"]},
                        purpose="verify_target",
                    )
                    if error:
                        return self.answer(
                            "failed", "Could not verify the target.", code=error
                        )
                    if (
                        self.actor
                        and target.get("organizer_id") != self.actor
                        and not (
                            name == "remove_member" and args["member_id"] == self.actor
                        )
                    ):
                        return self.answer(
                            "failed",
                            "Only the organizer can change this meeting.",
                            code=404,
                        )
                    if target.get("cancelled"):
                        return self.answer(
                            "conflict", "The appointment is unavailable."
                        )
                    if self.request.approval and target != self.previous:
                        return self.answer(
                            "conflict",
                            "The appointment changed. Review it again before editing.",
                        )
                    self.previous = target
                if self.model and self.request.approval != decision:
                    return self.answer(
                        "confirm",
                        preview_message(name, args, self.previous),
                        proposal=decision,
                        target=self.previous,
                    )
                if self.previous:
                    args = args | {"expected_version": access.version(self.previous)}
                self.pending = True
                args = args | {"idempotency_key": f"agent-{self.request.request_id}"}
            purpose = "read_calendar"
            if name in WRITES:
                purpose = "execute_approved_change" if self.model else "execute_change"
            elif name == "check_availability":
                purpose = "check_availability"
            elif name == "suggest_slots":
                purpose = "suggest_alternatives"
            result, error = await self.invoke(session, name, args, purpose=purpose)
            if error:
                if self.pending and error not in (404, 409, 422):
                    return self.unknown()
                self.pending = False
                return self.answer(
                    "conflict" if error == 409 else "failed",
                    {
                        404: "Appointment or guest unavailable.",
                        409: "Scheduling or retry conflict. Check availability and request ID.",
                        422: "Invalid scheduling details.",
                    }.get(error, "Tool unavailable."),
                    code=error,
                )
            if (
                name == "remove_member"
                and self.actor
                and args.get("member_id") == self.actor
            ):
                _, error = await self.invoke(
                    session,
                    "get_appointment",
                    {"appointment_id": args["appointment_id"]},
                    purpose="verify_departure",
                )
                if error != 404 or not verified(name, args, result, result):
                    return self.unknown()
                self.pending = False
                return self.answer(
                    "completed", "You left the meeting.", result=result, left=True
                )
            if name in WRITES:
                current, error = await self.invoke(
                    session,
                    "get_appointment",
                    {"appointment_id": result["id"]},
                    purpose="read_back",
                )
                if error or not verified(name, args, result, current):
                    return self.unknown()
                self.pending = False
                return self.answer(
                    "completed", f"{WRITES[name]} {current['title']}.", result=current
                )
            if self.model and name == "suggest_slots":
                return self.answer(
                    "completed",
                    summarize(result),
                    result=result,
                    search_window={
                        "member_ids": args.get("member_ids", []),
                        "duration_minutes": args.get("duration_minutes", 30),
                    },
                )
            history.append({"tool": name, "arguments": args, "result": result})
            if (
                self.model
                and name == "list_appointments"
                and re.fullmatch(
                    r"list my (?:meetings|appointments)[.!]?",
                    self.request.message,
                    re.IGNORECASE,
                )
            ):
                return self.answer("completed", summarize(result), result=result)
            if not self.model and (
                name != "check_availability"
                or not self.request.message.lower().startswith("book")
            ):
                return self.answer("completed", summarize(result), result=result)
        return self.answer("stopped", "Planning limit reached. Narrow the request.")
