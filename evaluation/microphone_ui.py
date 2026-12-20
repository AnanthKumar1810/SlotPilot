"""Opt-in Chromium audio test. Requires Playwright and ffmpeg with flite.

Run python evaluation/microphone_ui.py against the public sample calendar.
No tokens or recognition mocks. Fixture interrupts the first spoken reply.
"""

import os
import subprocess
import tempfile
from pathlib import Path

from playwright.sync_api import sync_playwright


def run():
    with tempfile.TemporaryDirectory() as folder, sync_playwright() as playwright:
        audio = Path(folder) / "conversation.wav"
        subprocess.run(
            [
                "ffmpeg",
                "-v",
                "error",
                "-f",
                "lavfi",
                "-i",
                "flite=text='Hey Slot Pilot. Schedule a meeting with Rahul.':voice=slt",
                "-f",
                "lavfi",
                "-i",
                "flite=text='Tomorrow at three P M for thirty minutes.':voice=slt",
                "-filter_complex",
                "[0:a]apad=pad_dur=4[a];[a][1:a]concat=n=2:v=0:a=1,apad=pad_dur=3",
                "-ar",
                "16000",
                str(audio),
            ],
            check=True,
        )
        browser = playwright.chromium.launch(
            executable_path=os.getenv("CHROMIUM_PATH"),
            args=[
                "--use-fake-device-for-media-stream",
                "--use-fake-ui-for-media-stream",
                f"--use-file-for-fake-audio-capture={audio}%noloop",
            ],
        )
        page = browser.new_page()
        page.add_init_script("""
        window.played = [];
        window.words = new Set();
        const start = AudioBufferSourceNode.prototype.start;
        AudioBufferSourceNode.prototype.start=function(...args){
          const result=start.apply(this,args);
          const item={start:performance.now(), duration:this.buffer.duration};
          this.addEventListener('ended',()=>item.elapsed=(performance.now()-item.start)/1000);
          played.push(item);
          return result;
        };
        setInterval(()=>{const value=document.querySelector('#prompt')?.value;if(value)words.add(value)},40);
        """)
        page.route("**/review/guest", lambda r: r.fulfill(status=503, body=""))
        page.goto(
            os.getenv("SLOTPILOT_UI_URL", "https://slotpilot-review-5ysi.onrender.com/")
        )
        page.click("#voice")
        page.click("#hands-free")
        page.locator("#thread").get_by_text(
            "Meeting with Rahul", exact=True
        ).first.wait_for(timeout=125000)
        for _ in range(300):
            if page.evaluate("played.length===2 && played[1].elapsed>0"):
                break
            page.wait_for_timeout(100)
        else:
            raise AssertionError("Second spoken reply did not finish")
        turns = page.evaluate("played")
        words = page.evaluate("[...words]")
        print(words, turns)
        assert "schedule a meeting with rahul" in words
        assert any(w.startswith("tomorrow") and "minutes" not in w for w in words)
        assert turns[0]["elapsed"] < turns[0]["duration"] - 0.2
        assert "3:30 PM" in page.inner_text("#thread")
        page.locator("#wake-label").filter(has_text="Standby").wait_for(timeout=24000)
        page.click("#wake-stop")
        browser.close()


if __name__ == "__main__":
    run()
