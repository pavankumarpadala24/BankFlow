"""Run only against a newly seeded, disposable Phase 4 instance."""
from playwright.sync_api import sync_playwright, expect
import os

with sync_playwright() as pw:
    browser=pw.chromium.launch(executable_path=os.environ.get("CHROMIUM_PATH"))
    page=browser.new_page(viewport={"width":1250,"height":775})
    page.set_default_timeout(8000)
    errors=[]
    page.on('pageerror',lambda e: errors.append(str(e)))
    page.goto("http://127.0.0.1:8083")
    def login(user):
        page.fill('[name=username]',user)
        page.fill('[name=password]',os.environ['MAKER_PASSWORD' if user=='maya' else 'CHECKER_PASSWORD'])
        page.get_by_role("button",name="Sign in").click()
        expect(page.locator("article b")).to_have_count(3)
    login('maya')
    def button(label):
        return page.get_by_role("button",name=label,exact=True)
    def balances(): return page.locator("article b").all_text_contents()
    expect(page.locator("article b")).to_have_count(3)
    page.screenshot(path="desktop.png")
    before=balances()
    page.get_by_role("button",name="New transfer").click()
    page.fill("[name=amount]","-1")
    page.fill("[name=memo]","Test <fund> & check")
    button("Submit for review").click()
    expect(page.locator(".error")).to_be_visible()
    page.fill("[name=amount]","1234.56")
    button("Submit for review").click()
    expect(page.locator("tbody tr")).to_have_count(3)
    assert balances()==before
    page.locator(".link").first.click()
    expect(page.get_by_role("dialog")).to_be_visible()
    assert button("Approve transfer").count()==0
    page.keyboard.press("Escape")
    button("Sign out").click()
    login("ravi")
    page.locator(".link").first.click()
    button("Approve transfer").click()
    expect(page.locator("mark.POSTED")).to_have_count(1)
    assert '3,23,765.44' in balances()[0] and '1,85,734.56' in balances()[1]
    posted=balances()
    button("Flagged").click()
    page.locator(".link").first.click()
    for size in [(700,760),(375,700),(1250,775)]:
        page.set_viewport_size({"width":size[0],"height":size[1]})
        assert page.evaluate("""() => {
            const z = el => Number(getComputedStyle(document.querySelector(el)).zIndex);
            const panel = document.querySelector('.modal').getBoundingClientRect();
            return z('.shade') > z('.allowance') && panel.left>=0 && panel.right<=innerWidth
                && getComputedStyle(document.querySelector('.cards')).isolation==='isolate';
        }""")
    expect(button("Reject")).to_be_disabled()
    expect(button("Approve transfer")).to_be_disabled()
    page.fill("[name=note]","Awaiting signed allocation")
    button("Reject").click()
    expect(page.locator("mark.REJECTED")).to_have_count(1)
    assert posted==balances()
    button("Analytics").click()
    expect(page.get_by_test_id("volume")).to_contain_text("1,234.56")
    button("All time").click()
    page.set_viewport_size({"width":375,"height":790})
    assert page.evaluate("document.body.scrollWidth <= innerWidth")
    button("Audit log").click()
    expect(page.locator("tbody tr")).to_have_count(5)
    expect(page.get_by_text("Awaiting signed allocation")).to_be_visible()
    assert page.locator('mark.REJECTED').count()==1 and page.locator('mark.POSTED').count()==1
    page.reload()
    login("ravi")
    page.set_viewport_size({"width":375,"height":790})
    expect(page.locator("article b")).to_have_count(3)
    assert balances()==posted
    page.screenshot(path="mobile.png")
    assert page.evaluate("document.body.scrollWidth <= innerWidth")
    assert not errors,errors
    print("Transfer, rejection, audit, validation, reload and mobile checks passed")
    browser.close()
