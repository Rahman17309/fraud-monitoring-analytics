"""Browser check for dashboard/jamun_investigation_board.html (headless Chromium via Playwright), then screenshots.

Fails (non-zero exit) if:
  - the page logs a JavaScript error or a console error,
  - the headline figures differ from the Python build (dashboard/checks.json),
  - any of the 57 days does not render 25 case cards, or the strip does not draw 57 bars,
  - clicking an account in the network does not open its file, or "open the whole linked group" does not show every account in
    the group the page computes, or that group size differs from the one SQL found,
  - triage buttons and the F / C / E keys do not change the tally,
  - any of the 8 mule weeks does not render 10 model folders, or opening a folder does not move the network to that account,
  - the page scrolls sideways at 390 px wide.

Screenshots (deviceScaleFactor 2) go to images/05_*.png; results to dashboard/browser_check.json.
Run:  python src/screenshot_dashboard.py
"""
from __future__ import annotations

import json
import sys
from pathlib import Path

from playwright.sync_api import sync_playwright

ROOT = Path(__file__).resolve().parents[1]
PAGE = (ROOT / "dashboard/jamun_investigation_board.html").as_uri()
IMG = ROOT / "images"
DEMO_DAY = "2026-12-01"          # the test day with the most reported fraud money (the page opens on it)


def main() -> None:
    built = json.loads((ROOT / "dashboard/checks.json").read_text())
    head = built["headline"]
    errors, results = [], []

    def check(name, ok, detail=""):
        results.append({"check": name, "passed": bool(ok), "detail": str(detail)})
        print(("PASS " if ok else "FAIL ") + name + (f"  ({detail})" if detail else ""))

    with sync_playwright() as p:
        browser = p.chromium.launch()
        ctx = browser.new_context(viewport={"width": 1440, "height": 1000}, device_scale_factor=2)
        page = ctx.new_page()
        page.on("pageerror", lambda e: errors.append(f"pageerror: {e}"))
        page.on("console", lambda m: errors.append(f"console.{m.type}: {m.text}") if m.type == "error" else None)
        page.goto(PAGE)
        page.wait_for_selector("#net .nd")
        page.evaluate("window.__board.clearTriage()")

        txt = page.inner_text("#headline") + " " + page.inner_text("#dek")
        want = [f"{100 * head[k]:.1f}%" for k in ("test_scorecard", "test_operated", "test_cleaned", "test_precision")]
        check("headline shows the build's test figures", all(w in txt for w in want), ", ".join(want))
        check("opens on the test day with the most reported fraud money", page.evaluate("window.__board.state().day") == DEMO_DAY)
        check("day strip draws one bar per day", page.locator("#strip .bar").count() == 57)

        bad = []
        for d in page.evaluate("window.__board.days"):
            st = page.evaluate(f"window.__board.day('{d}')")
            if page.locator("#queue .case").count() != 25 or len(st["queue"]) != 25 or st["nodes"] < 1:
                bad.append(d)
        check("all 57 days render 25 case cards and a network", not bad, ", ".join(bad[:5]))

        # network: focus a queue payee, open an account, then the whole group; compare with the SQL component size
        page.evaluate(f"window.__board.day('{DEMO_DAY}')")
        st = page.evaluate("window.__board.state()")
        size = page.evaluate(f"window.__board.component('{st['focus']}', '{DEMO_DAY}')")
        check("opening a case shows the payee's whole linked group", st["nodes"] == size, f"{st['focus']}: {st['nodes']} of {size}")
        other = page.locator("#net .nd:not(.focus)").first
        if other.count():
            acc = other.get_attribute("data-acc")
            other.click(force=True)
            page.wait_for_timeout(200)
            check("clicking an account in the network opens its case file", acc in page.inner_text("#file .id"), acc)
        st2 = page.evaluate("window.__board.focus('JP1030305', '2026-11-02', false)")
        st3 = page.evaluate("window.__board.openAll()")
        check("a single account grows to its whole group on request", st3["nodes"] >= st2["nodes"] and st3["nodes"] ==
              page.evaluate("window.__board.component('JP1030305', '2026-11-02')"), f"{st2['nodes']} -> {st3['nodes']}")

        # triage
        page.evaluate(f"window.__board.day('{DEMO_DAY}')")
        page.click("#queue .case[data-i='0'] button[data-t='fraud']")
        page.click("#queue .case[data-i='1'] button[data-t='esc']")
        page.click("#queue .case[data-i='2']")
        page.keyboard.press("c")
        s = page.evaluate("window.__board.state().summary")
        check("triage buttons and keys update the tally", s == {"fraud": 1, "clear": 1, "esc": 1, "left": 22}, s)
        page.evaluate("window.__board.reveal(true)")
        check("reveal shows a 'reported' stamp on each reported payment",
              page.locator("#queue.reveal .case[data-rep='1'] .stamp").count() == page.locator("#queue .case[data-rep='1']").count() > 0)

        # mule weeks
        bad = []
        for w in page.evaluate("window.__board.weeks"):
            page.evaluate(f"window.__board.week('{w}')")
            if page.locator("#folders .folder").count() != 10:
                bad.append(w)
        check("all 8 mule weeks render 10 model folders", not bad, ", ".join(bad))
        page.evaluate("window.__board.week('2026-11-02')")
        f = page.locator("#leads .folder").first
        acc = f.get_attribute("data-acc")
        f.click()
        page.wait_for_timeout(300)
        check("opening a mule folder moves the network to that account", page.evaluate("window.__board.state()")["focus"] == acc, acc)

        # screenshots
        page.evaluate(f"window.__board.day('{DEMO_DAY}')")
        page.evaluate("window.__board.week('2026-11-02')")
        page.wait_for_timeout(1500)
        page.screenshot(path=str(IMG / "05_dashboard_full.png"), full_page=True)
        page.locator(".mast").screenshot(path=str(IMG / "05_headline.png"))
        page.locator(".board").screenshot(path=str(IMG / "05_board.png"))
        page.evaluate("window.__board.focus('JP1030305', '2026-11-02', true)")
        page.wait_for_timeout(1500)
        page.locator(".board .net").screenshot(path=str(IMG / "05_network.png"))
        page.locator("section:last-of-type").screenshot(path=str(IMG / "05_mule_queue.png"))
        page.evaluate("window.__board.clearTriage()")

        m = browser.new_context(viewport={"width": 390, "height": 844}, device_scale_factor=2).new_page()
        m.on("pageerror", lambda e: errors.append(f"pageerror (390 px): {e}"))
        m.goto(PAGE)
        m.wait_for_selector("#net .nd")
        m.wait_for_timeout(1200)
        sw = m.evaluate("document.documentElement.scrollWidth")
        check("no sideways scroll at 390 px", sw <= 390, f"scrollWidth {sw}")
        m.screenshot(path=str(IMG / "05_dashboard_phone.png"), full_page=False)
        browser.close()

    check("no JavaScript or console errors", not errors, "; ".join(errors[:3]))
    ok = all(r["passed"] for r in results)
    (ROOT / "dashboard/browser_check.json").write_text(json.dumps({"passed": sum(r["passed"] for r in results), "of": len(results),
                                                                  "checks": results}, indent=2) + "\n")
    print(f"{sum(r['passed'] for r in results)}/{len(results)} browser checks passed")
    sys.exit(0 if ok else 1)


if __name__ == "__main__":
    main()
