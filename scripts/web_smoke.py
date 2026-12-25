"""Optional real Chromium smoke test against a running Phase 7 web app.
Install playwright separately and its Chromium browser, or pass --chromium
with an installed Chromium executable. Creates fresh demo/test accounts only.
All orders are simulated. Uses the actual frontend, API and SSE stream.
"""
import argparse
from uuid import uuid4
from playwright.sync_api import sync_playwright, expect

def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--base-url",default="http://127.0.0.1:8000")
    parser.add_argument("--chromium")
    args=parser.parse_args()
    with sync_playwright() as p:
        browser=p.chromium.launch(headless=True,**({"executable_path":args.chromium} if args.chromium else {}))
        page=browser.new_page(viewport={"width":1440,"height":900})
        page.set_default_timeout(30000)
        errors=[]
        page.on("pageerror",lambda e:errors.append(str(e)))
        page.goto(args.base_url)
        expect(page.get_by_role("heading",name="Welcome back")).to_be_visible()
        page.get_by_role("button",name="Try a fresh demo account").click()
        expect(page.get_by_role("heading",name="What are you craving?")).to_be_visible()
        print("Demo auth and initial chat: passed")
        def send(text):
            page.get_by_role("textbox",name="Message Genie").fill(text)
            page.get_by_role("button",name="Send message").click()
        send("order something spicy under 300 that arrives in 30 minutes, no peanuts, I am vegetarian")
        confirm=page.get_by_role("button",name="Confirm simulated order",exact=False)
        expect(confirm).to_be_enabled(timeout=120000)
        expect(page.get_by_text("Tool activity",exact=False).first).to_be_visible()
        expect(page.get_by_text("No orders yet.",exact=False)).to_be_visible()
        expect(page.get_by_role("region",name="Live cart")).to_contain_text("₹")
        print("Streaming trace and cart preview, no prior order: passed")
        confirm.click()
        expect(page.get_by_text("Order placed!",exact=False)).to_be_visible()
        expect(page.get_by_text("Your cart is empty",exact=True)).to_be_visible()
        expect(page.get_by_role("region",name="Order history")).not_to_contain_text("No orders yet.")
        print("Explicit confirmation and order activity: passed")
        page.get_by_role("button",name="Preferences",exact=True).click()
        dialog=page.get_by_role("dialog",name="Your preferences")
        expect(dialog).to_be_visible()
        dialog.get_by_label("Default budget (₹)").fill("5000")
        dialog.get_by_role("button",name="Save preferences").click()
        expect(dialog).not_to_be_visible()
        expect(page.get_by_text("₹5,000 budget",exact=True)).to_be_visible()
        page.get_by_role("button",name="New chat",exact=False).click()
        expect(page.get_by_role("heading",name="What are you craving?")).to_be_visible()
        send("order D2114")
        expect(page.get_by_role("button",name="Confirm simulated order",exact=False)).to_be_enabled()
        page.get_by_role("button",name="Increase quantity").click()
        expect(page.get_by_role("button",name="Confirm simulated order · ₹544")).to_be_enabled()
        send("make it eight")
        spending=page.get_by_role("button",name="Approve spending",exact=False)
        expect(spending).to_be_enabled()
        expect(spending).to_contain_text("₹2,176")
        spending.click()
        expect(page.get_by_role("button",name="Confirm simulated order · ₹2,176")).to_be_enabled()
        print("Quantity edit and separate spending approval: passed")
        # Refresh before final confirmation. It must restore pending preview, not place.
        page.reload()
        expect(page.get_by_role("button",name="Confirm simulated order · ₹2,176")).to_be_enabled()
        page.get_by_role("button",name="Not now",exact=True).click()
        expect(page.get_by_text("No order was placed",exact=False)).to_be_visible()
        expect(page.get_by_role("button",name="Review cart",exact=True)).to_be_enabled()
        print("Refresh restores chat and pending state; decline clears approval: passed")
        page.set_viewport_size({"width":390,"height":844})
        nav=page.get_by_role("navigation",name="Workspace navigation")
        nav.get_by_role("button",name="Cart",exact=False).click()
        expect(page.get_by_role("region",name="Live cart")).to_be_visible()
        nav.get_by_role("button",name="Orders",exact=True).click()
        expect(page.get_by_role("region",name="Order history")).to_be_visible()
        nav.get_by_role("button",name="Chats",exact=True).click()
        page.get_by_role("button",name="Sign out").click()
        expect(page.get_by_role("heading",name="Welcome back")).to_be_visible()
        print("Responsive navigation and logout: passed")
        # Normal sign-up and subsequent password login, independent of demo account.
        page.set_viewport_size({"width":1440,"height":900})
        page.get_by_role("button",name="Sign up",exact=True).click()
        email=f"web-smoke-{uuid4().hex}@example.test"
        password="Phase7Smoke-pass!"
        page.get_by_label("Email",exact=True).fill(email)
        page.get_by_label("Password",exact=True).fill(password)
        page.get_by_label("Delivery address").fill("Test address, Bengaluru")
        page.get_by_role("button",name="Create account").click()
        expect(page.get_by_role("heading",name="What are you craving?")).to_be_visible()
        page.get_by_role("button",name="Sign out").click()
        expect(page.get_by_role("heading",name="Welcome back")).to_be_visible()
        page.get_by_label("Email",exact=True).fill(email)
        page.get_by_label("Password",exact=True).fill(password)
        page.get_by_role("button",name="Sign in",exact=True).last.click()
        expect(page.get_by_role("heading",name="What are you craving?")).to_be_visible()
        print("Normal signup, password login and per-user workspace: passed")
        assert not errors, errors
        browser.close()
    print("Genie web browser smoke verification passed.")

if __name__=="__main__":
    main()
