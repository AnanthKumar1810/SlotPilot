"""Run on a disposable empty loopback gateway with model mode and demo aliases enabled.

Install playwright and run python -m playwright install chromium, or point
CHROMIUM_PATH to a local Chromium binary. Supply API_TOKEN privately.
Run python evaluation/reviewer_ui.py. This books and cancels a test meeting.
"""

import io
import os
import wave

from playwright.sync_api import expect, sync_playwright

with sync_playwright() as w:
    b = w.chromium.launch(
        executable_path=os.environ.get("CHROMIUM_PATH"),
        args=["--use-fake-device-for-media-stream", "--use-fake-ui-for-media-stream"],
    )
    p = b.new_page(viewport={"width": 1440, "height": 900})
    p.set_default_timeout(5000)
    errors = []
    p.on("pageerror", lambda e: errors.append(str(e)))
    p.route("**/review/guest", lambda r: r.fulfill(status=503, body=""))
    p.goto("http://127.0.0.1:10000", wait_until="networkidle")

    def click(sel):
        p.locator(sel).first.click()

    def btn(name):
        p.get_by_role("button", name=name, exact=True).first.click()

    def last(txt):
        expect(p.locator("#thread")).to_contain_text(txt)

    def ask(txt):
        p.fill("#prompt", txt)
        p.press("#prompt", "Enter")

    def count(n):
        expect(p.locator(".event:not(.offer):not(.conflict)")).to_have_count(n)

    try:
        for width, height in [(1280, 720), (345, 740), (390, 844)]:
            p.set_viewport_size({"width": width, "height": height})
            p.wait_for_timeout(200)
            assert p.evaluate("document.documentElement.scrollWidth <= innerWidth")
        btn("Find time with Rahul & Priya")
        click(".chip")
        last("Approval required")
        btn("Reject")
        last("discarded")
        click("#reset")
        btn("Resolve a scheduling conflict")
        last("overlaps")
        expect(p.locator(".conflict")).to_have_count(1)
        click(".chip")
        btn("Approve")
        last("Booked")
        click("#activity")
        expect(p.locator("#content")).to_contain_text("book_appointment")
        click("#close")
        click("#reset")
        btn("Try a Telugu-English request")
        btn("30 min + Priya")
        click(".chip")
        btn("Make it an hour")
        btn("Approve")
        last("Booked")
        click("#voice")
        p.fill("#dialog textarea", "List my meetings")
        btn("Insert into chat")
        expect(p.locator("#prompt")).to_have_value("List my meetings")
        p.press("#prompt", "Enter")
        last("sample meetings")
        click("#reset")
        ask("<img src=x onerror=alert(1)>")
        assert not p.locator("#thread img").count()
        p.reload(wait_until="networkidle")
        p.set_viewport_size({"width": 1366, "height": 768})
        p.select_option("#view", "5")
        btn("Resolve a scheduling conflict")
        click(".chip")
        btn("Approve")
        last("Booked")
        click('.event:has-text("Design sync")')
        btn("Reschedule")
        p.press("#prompt", "Enter")
        click(".chip")
        last("Reschedule meeting")
        btn("Approve")
        last("Moved")
        click('.event:has-text("Design sync")')
        btn("Cancel meeting")
        btn("Approve")
        last("Cancelled")
        print(
            "Sample scenarios, mobile, activity, transcript editing, XSS text display, meeting changes passed",
            flush=True,
        )
        click("#next")
        click("#prev")
        click("#today")
        click("#connect")
        p.fill("#token", "bad")
        btn("Connect calendar")
        expect(p.locator("#auth-error")).to_contain_text("token")
        p.fill("#token", os.environ["API_TOKEN"])
        btn("Connect calendar")
        expect(p.locator("#mode")).to_have_text("Live mode")
        count(0)
        btn("Find time with Rahul & Priya")
        click(".chip")
        last("Approval required")
        btn("Reject")
        last("discarded")
        count(0)
        click("#reset")
        btn("Find time with Rahul & Priya")
        click(".chip")
        last("Approval required")
        btn("Approve")
        last("Booked")
        count(1)
        click("#activity")
        expect(p.locator("#content")).to_contain_text("book_appointment")
        click("#close")
        click(".event")
        btn("Reschedule")
        p.press("#prompt", "Enter")
        last("Reschedule meeting")
        btn("Approve")
        last("Rescheduled")
        count(1)
        click(".event")
        btn("Cancel meeting")
        btn("Approve")
        last("Cancelled")
        count(0)
        uploads = []

        def mock_speech(route):
            request = route.request
            assert (
                request.headers["authorization"] == "Bearer " + os.environ["API_TOKEN"]
            )
            with wave.open(io.BytesIO(request.post_data_buffer)) as clip:
                assert clip.getframerate() == 16000 and clip.getnchannels() == 1
                assert 0 < clip.getnframes() <= 25 * 16000
            uploads.append(True)
            route.fulfill(json={"text": "List my meetings"})

        p.route("**/review/voice", mock_speech)
        click("#voice")
        click("#content summary")
        btn("Record clip")
        expect(p.locator("#capture")).to_have_text("Stop recording")
        p.wait_for_timeout(1000)
        btn("Stop recording")
        expect(p.locator("#preview")).to_be_visible()
        assert not uploads
        btn("Transcribe")
        expect(p.locator("#content textarea")).to_have_value("List my meetings")
        assert uploads == [True]
        p.fill("#content textarea", "List my meetings today")
        btn("Insert into chat")
        expect(p.locator("#prompt")).to_have_value("List my meetings today")
        print("Microphone capture, WAV encoding, mock transcription and review passed")
        assert p.evaluate("localStorage.length===0 && sessionStorage.length===0")
        click("#connect")
        expect(p.locator("#mode")).to_have_text("Local demo")
        assert not errors, errors
        print(
            "Live mode passed with local MCP + PostgreSQL: auth, search, reject, book, trace, move, cancel, disconnect"
        )
    finally:
        b.close()
