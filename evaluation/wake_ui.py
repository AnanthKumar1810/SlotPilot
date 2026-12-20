"""Exercise the actual web UI with controlled browser speech events and clock."""

import os
from pathlib import Path

from playwright.sync_api import sync_playwright

web = Path(__file__).resolve().parents[1] / "deploy" / "web"
with sync_playwright() as w:
    browser = w.chromium.launch(executable_path=os.getenv("CHROMIUM_PATH"))
    page = browser.new_page(viewport={"width": 360, "height": 800})
    page.set_default_timeout(3500)
    errors = []
    page.on("pageerror", lambda e: errors.append(str(e)))
    page.route(
        "https://review.test/**",
        lambda r: r.fulfill(path=web / (r.request.url.split("/")[-1] or "index.html")),
    )
    page.route(
        "https://review.test/review/guest", lambda r: r.fulfill(status=503, body="")
    )
    page.add_init_script("""
      window.starts = 0;
      window.replies = [];
      window.SpeechSynthesisUtterance = class { constructor(text){this.text=text;} };
      Object.defineProperty(window,"speechSynthesis",{value:{
        speak(u){window.playing=u; replies.push(u.text);},cancel(){window.cancelled=(window.cancelled||0)+1;}
      }});
      window.SpeechRecognition = class {
        start() { window.current = this; starts++; this.running = true; }
        abort() { this.running = false; this.onend?.(); }
      };
      window.say = (text, final=true) => {
        if (!current.results) current.results = [];
        const r = current.results;
        if (r.length && !r.at(-1).isFinal) r.pop();
        r.push(Object.assign([{transcript:text}], {isFinal:final}));
        current.onresult({resultIndex:r.length-1, results:r});
      };
    """)
    page.clock.install()
    page.goto("https://review.test/")
    page.click("#voice")
    assert page.locator("#voice-token").is_editable()
    assert page.locator("input[type=file]").is_disabled()
    page.select_option("#engine", "browser")
    page.click("#hands-free")
    page.clock.pause_at(page.evaluate("new Date(Date.now()+1000).toISOString()"))
    run = page.evaluate
    draft = page.locator("#prompt").input_value
    label = page.locator("#wake-label").inner_text
    tick = page.clock.fast_forward
    assert "Standby" in label()
    run("say('Hey SlotPilot')")
    for noise in (
        "right",
        "try",
        "right became eating a drop it",
        "right what the book",
        "right the a meeting look am eating withdrawal",
    ):
        run("(text)=>say(text)", noise)
        tick(1800)
        assert not draft() and not run("replies.length"), (
            noise,
            draft(),
            run("replies"),
        )
    tick(21000)
    assert "Standby" in label()
    run("say('background talking')")
    assert not draft()
    run("say('background words',false)")
    assert not draft()
    run("say('Hey SlotPilot list',false)")
    assert draft() == "list"
    run("say('actually just background')")
    assert not draft()
    run("say('Hey, Slot Pilot, find a time',false)")
    assert draft() == "find a time"
    assert run("document.querySelector('#wake-bar').classList.contains('hearing')")
    tick(1800)
    assert run("replies.length") == 0
    run("say('Hey, Slot Pilot, find time with Priya')")
    assert draft() == "find time with Priya"
    tick(1100)
    run("say('tomor',false)")
    assert draft() == "find time with Priya tomor"
    run("say('tomorrow morning',false)")
    assert draft() == "find time with Priya tomorrow morning"
    tick(2200)
    assert run("replies.length") == 0
    run("say('tomorrow')")
    tick(1300)
    assert (
        page.locator(".bubble.user").first.inner_text()
        == "find time with Priya tomorrow"
    )
    assert "Option 1" in run("replies[0]"), run("replies")
    assert run("current.running")
    run("say(replies[0])")
    assert not draft()
    tick(24000)
    assert "Speaking" in label()

    def resume():
        run("playing.onend()")
        tick(350)
        assert run("current.running")

    run("window.first=playing; current.onspeechstart()")
    assert run("cancelled") == 1
    assert "Listening" in label()
    run("say('second', false)")
    assert draft() == "second"
    run("first.onend(); say('second one')")
    assert draft() == "second one"
    tick(1300)
    assert "approve the change" in run("replies[1]")
    resume()
    run("say('yes')")
    tick(1300)
    assert "Please say" in run("replies[2]")
    resume()
    run("say('Approve change.')")
    tick(1300)
    assert "Booked" in run("replies[3]"), run("replies")
    resume()
    run("current.onend()")
    tick(400)
    assert run("starts") == 6
    tick(19249)
    assert "Listening" in label()
    tick(1)
    run("say('ignore me')")
    assert not draft()
    tick(250)
    assert "Standby" in label()
    for _ in range(3):
        run("say('Hey SlotPilot list',false)")
        assert draft() == "list"
        run("say('Hey SlotPilot list meetings')")
        tick(1300)
        resume()
        tick(20250)
        assert "Standby" in label()
    run("say('Hey SlotPilot list meetings',false);current.onend()")
    tick(1300)
    assert run("replies.length") == 8
    resume()
    run("current.stop=()=>current.onresult({results:[]});say('list meetings',false)")
    tick(2600)
    tick(650)
    assert run("replies.length") == 9
    resume()
    run("say('list meetings');current.onspeechstart()")
    tick(3000)
    assert run("replies.length") == 10
    resume()
    run("say('approve change',false)")
    tick(2600)
    assert "clear confirmation" in run("replies[10]")
    resume()
    run("""window.hideForTest = (value) => {
        Object.defineProperty(document, 'hidden', {configurable:true,value});
        document.dispatchEvent(new Event('visibilitychange'));
    }; say('Hey SlotPilot do not send'); hideForTest(true)""")
    tick(2000)
    assert not run("current.running") and not draft()
    run("hideForTest(false)")
    assert run("current.running") and "Standby" in label()
    run("say('Hey');say('SlotPilot');say('list meetings')")
    assert draft() == "list meetings"
    assert run("document.documentElement.scrollWidth <= innerWidth")
    run("document.getElementById('wake-stop').click()")
    tick(2000)
    assert run("replies.length") == 11
    assert not run("current.running")
    page.clock.resume()
    page.fill("#prompt", "")
    page.click("#voice")
    page.select_option("#engine", "browser")
    page.click("#hands-free")
    page.wait_for_timeout(150)
    run("say('Hey SlotPilot book a meeting with rocket')")
    page.wait_for_timeout(1500)
    assert "missed the name" in run("replies.at(-1)")
    run("playing.onend(); say('I meant Rahul')")
    page.wait_for_timeout(1500)
    assert "meeting with Rahul" in run("replies.at(-1)")
    run("current.onerror({error:'not-allowed'})")
    assert page.locator("#wake-bar").is_hidden()
    assert not errors, errors
    browser.close()
    print(
        "Interruption, stalled recognition, follow-ups, approval, sleep and stop passed."
    )
