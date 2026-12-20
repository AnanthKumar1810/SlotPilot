"""Opt-in live provider test. Uses guest quota and fictional data only.

Run python evaluation/guest_voice_ui.py opening.wav followup.wav approval.wav
with synthetic speech. Only the microphone stream is substituted. The page
executes recognition, provider requests, playback and calendar operations.
"""

import base64
import os
import sys
import time
from pathlib import Path

from playwright.sync_api import expect, sync_playwright

AUDIO = """
const start=AudioBufferSourceNode.prototype.start;
window.played=[];
AudioBufferSourceNode.prototype.start=function(...args){
  const item={start:performance.now(),duration:this.buffer.duration};
  if(!this.fixture){
    played.push(item);
    this.addEventListener('ended',()=>item.elapsed=(performance.now()-item.start)/1000)
  }
  return start.apply(this,args)
};
navigator.mediaDevices.getUserMedia=async()=>{
  window.ctx=new AudioContext({sampleRate:16000});
  await ctx.resume();
  window.out=ctx.createMediaStreamDestination();
  return out.stream
};
window.feed=async(data)=>{
  const a=ctx.createBufferSource();
  a.fixture=true;
  a.buffer=await ctx.decodeAudioData(Uint8Array.from(atob(data),c=>c.charCodeAt(0)).buffer);
  a.connect(out);
  a.start()
};
"""


def run(opening, followup, approval):
    with sync_playwright() as w:
        browser = w.chromium.launch(executable_path=os.getenv("CHROMIUM_PATH"))
        p, other = [browser.new_page() for _ in range(2)]
        p.add_init_script(AUDIO)
        responses = []
        p.on(
            "response",
            lambda r: (
                responses.append((r.url.split("/")[-1], r.status))
                if "/review/" in r.url
                else None
            ),
        )

        def feed(path):
            p.evaluate(
                "data=>feed(data)", base64.b64encode(Path(path).read_bytes()).decode()
            )

        def until(expr, seconds=60):
            end = time.monotonic() + seconds
            while time.monotonic() < end:
                if p.evaluate("()=>" + expr):
                    return
                p.wait_for_timeout(150)
            raise AssertionError(
                (expr, responses, p.locator("#wake-label").inner_text())
            )

        for page in (p, other):
            page.goto(
                os.getenv(
                    "SLOTPILOT_UI_URL", "https://slotpilot-review-5ysi.onrender.com/"
                ),
                timeout=90000,
            )
            expect(page.locator("#mode")).to_have_text("Guest calendar", timeout=50000)
        p.click("#voice")
        assert not p.locator("#voice-token").count()
        p.click("#hands-free")
        until(
            "document.querySelector('#wake-label').innerText.includes('Standby')", 110
        )
        feed(opening)
        until("played.length>=1")
        print("Opening", p.locator(".bubble.user").first.inner_text(), flush=True)
        p.wait_for_timeout(650)
        feed(followup)
        until("played.length>=2")
        print("Proposal", p.locator("#thread").inner_text()[-330:], flush=True)
        assert p.evaluate("played[0].elapsed < played[0].duration - 0.1")
        expect(p.locator("#thread .actionbox")).to_contain_text("Rahul")
        expect(p.locator("#thread .actionbox")).to_contain_text("3:30 PM")
        assert (
            "pilot" not in p.locator("#thread .actionbox strong").inner_text().lower()
        )
        until("played[1].elapsed>0")
        feed(approval)
        until("played.length>=3")
        expect(p.locator("#thread")).to_contain_text("Booked")
        with p.expect_response("**/review/guest/calendar", timeout=60000) as events:
            p.click("#refresh")
        with other.expect_response("**/review/guest/calendar") as peer:
            other.click("#refresh")
        assert len(events.value.json()) == len(peer.value.json()) + 1
        assert not {x["id"] for x in events.value.json()}.intersection(
            x["id"] for x in peer.value.json()
        )
        until("played[2].elapsed>0")
        until("document.querySelector('#wake-label').innerText.includes('Standby')", 26)
        feed(opening)
        until("played.length>=4")
        for path in ["voice", "chat", "speak"]:
            assert responses.count((path, 200)) >= 4, responses
        print(
            "Verified guest voice, interruption, approval, isolation, standby and reactivation.",
            responses,
            flush=True,
        )
        browser.close()


if __name__ == "__main__":
    run(*sys.argv[1:])
