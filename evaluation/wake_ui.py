"""Exercise the actual web UI with controlled browser speech events and clock."""

from pathlib import Path
import os

from playwright.sync_api import sync_playwright

web = Path(__file__).resolve().parents[1] / "deploy" / "web"
with sync_playwright() as w:
    browser = w.chromium.launch(executable_path=os.getenv("CHROMIUM_PATH"))
    page = browser.new_page(viewport={"width": 360, "height": 800})
    page.set_default_timeout(3500)
    errors = []
    page.on("pageerror", lambda e: errors.append(str(e)))
    page.route("https://review.test/**", lambda r: r.fulfill(
        path=web / (r.request.url.split("/")[-1] or "index.html")
    ))
    page.add_init_script("""
      window.starts = 0;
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
    page.click("#hands-free")
    page.clock.pause_at(page.evaluate("new Date(Date.now()+1000).toISOString()"))
    run = page.evaluate
    draft = page.locator("#prompt").input_value
    label = page.locator("#wake-label").inner_text
    assert "Standby" in label()
    run("say('background talking')")
    assert not draft()
    run("say('Hey, Slot Pilot, meet Priya')")
    assert draft() == "meet Priya"
    page.clock.fast_forward(19000)
    run("say('tomor', false)")
    assert draft() == "meet Priya"
    page.clock.fast_forward(3000)
    run("say('tomorrow')")
    assert draft() == "meet Priya tomorrow"
    run("current.onend()")
    page.clock.fast_forward(400)
    assert run("starts") == 2
    page.clock.fast_forward(19599)
    assert "Listening" in label()
    page.clock.fast_forward(1)
    run("say('ignore me')")
    assert draft() == "meet Priya tomorrow"
    page.clock.fast_forward(250)
    assert "Standby" in label()
    run("say('Hey'); say('SlotPilot'); say('at noon')")
    assert draft() == "meet Priya tomorrow at noon"
    assert run("document.documentElement.scrollWidth <= innerWidth")
    run("document.getElementById('wake-stop').click()")
    run("say('late result')")
    assert draft() == "meet Priya tomorrow at noon"
    assert not run("current.running")
    page.clock.resume()
    page.click("#voice")
    page.click("#hands-free")
    run("current.onerror({error:'not-allowed'})")
    assert page.locator("#wake-bar").is_hidden()
    assert run("starts") == 3
    page.click("#voice")
    page.select_option("#language", "te-IN")
    page.click("#hands-free")
    assert run("current.lang") == "te-IN"
    run("say('హే స్లాట్ పైలట్ రేపు')")
    assert draft().endswith("రేపు")
    run("current.onerror({error:'no-speech'}); current.onend()")
    page.click("#wake-stop")
    page.wait_for_timeout(450)
    assert run("starts") == 4
    assert not errors, errors
    browser.close()
    print("Wake, silence, extension, restart, mobile layout, stop and permissions passed.")
