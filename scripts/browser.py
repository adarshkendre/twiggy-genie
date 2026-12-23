"""Manual browser smoke test against a running local server, using Chrome."""

from playwright.sync_api import sync_playwright

with sync_playwright() as pw:
    browser = pw.chromium.launch(channel="chrome")
    for width, height in [(1440, 900), (390, 844)]:
        page = browser.new_page(viewport={"width": width, "height": height})
        page.set_default_timeout(45000)
        page.on("pageerror", lambda e: print("Error", e))
        page.on("response", lambda r: print(r.status, r.url) if r.status >= 400 else None)
        page.goto("http://127.0.0.1:8000")
        page.wait_for_selector("#tags span", state="attached")
        page.click("#account")
        page.wait_for_selector('select[name="diet"]')
        page.click("#close")
        page.screenshot(path=f"home-{width}.png")
        page.click("#explore")
        page.locator(".card button").first.click()
        page.wait_for_selector("#content .card")
        page.click("#close")
        page.click("#genie")
        page.locator("#ideas button").first.click()
        page.wait_for_selector(".preview")
        page.wait_for_selector("#messages .primary")
        page.screenshot(path=f"chat-{width}.png")
        page.locator("#messages .primary").last.click()
        page.get_by_text("Order placed.", exact=False).wait_for()
        page.click("#orders")
        page.wait_for_selector("#receipts .card")
        page.close()
        print(width, "passed")
    browser.close()
