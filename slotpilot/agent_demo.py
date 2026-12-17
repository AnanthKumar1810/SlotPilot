"""Run on the host against a clean, seeded local calendar in offline mode."""

import os
from uuid import uuid4

import httpx


def main():
    headers = {"Authorization": "Bearer " + os.environ["API_TOKEN"]}
    with httpx.Client(headers=headers, timeout=50, trust_env=False) as client:

        def ask(message):
            reply = (
                client.post(
                    "http://127.0.0.1:8002/agent/chat",
                    json={"request_id": str(uuid4()), "message": message},
                )
                .raise_for_status()
                .json()
            )
            print(reply["status"], reply["message"], reply["trace"])
            if reply["status"] != "completed":
                raise RuntimeError("Expected the local planner and a free demo slot")
            return reply["result"]

        command = "Book Design review tomorrow at 3 PM for 30 minutes"
        booking = ask(command)
        if "id" not in booking:
            raise RuntimeError("Demo time is already occupied")
        uid = booking["id"]
        path = f"http://127.0.0.1:8000/appointments/{uid}"
        try:
            if client.get(path).raise_for_status().json() != booking:
                raise RuntimeError("REST and chat disagree")
            if not ask(command)["slots"]:
                raise RuntimeError("No free alternatives")
            ask("Cancel " + uid)
            if not client.get(path).raise_for_status().json()["cancelled"]:
                raise RuntimeError("Cancellation not visible through REST")
        finally:
            client.delete(path).raise_for_status()


if __name__ == "__main__":
    main()
