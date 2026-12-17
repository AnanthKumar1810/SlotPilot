"""Exercise a local demo server. Creates a cancelled appointment in demo history."""

import json
import os
from urllib.error import HTTPError
from urllib.request import Request, urlopen


def call(method, path, expected, data=None):
    request = Request(
        "http://127.0.0.1:8000" + path,
        method=method,
        headers={
            "Content-Type": "application/json",
            "Authorization": "Bearer " + os.environ["API_TOKEN"],
        },
        data=json.dumps(data).encode() if data is not None else None,
    )
    try:
        response = urlopen(request, timeout=10)
    except HTTPError as exc:
        response = exc
    with response:
        print(method, path, response.status)
        if response.status != expected:
            raise RuntimeError(f"Expected {expected}, received {response.status}")
        return json.load(response)


if __name__ == "__main__":
    call("GET", "/ready", 200)
    data = {
        "title": "Review",
        "starts_at": "2035-05-01T15:00:00+05:30",
        "ends_at": "2035-05-01T15:45:00+05:30",
        "member_ids": ["00000000-0000-0000-0000-000000000002"],
    }
    target = "/appointments/" + call("POST", "/appointments", 201, data)["id"]
    try:
        call("GET", target, 200)
        call("POST", "/appointments", 409, data)
        call(
            "PATCH",
            target,
            200,
            {
                "starts_at": "2035-05-01T16:00:00+05:30",
                "ends_at": "2035-05-01T16:45:00+05:30",
            },
        )
    finally:
        call("DELETE", target, 200)
