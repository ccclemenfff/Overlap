"""Run the participant page in iPhone-sized WebKit against a real temporary host."""
from pathlib import Path
import socket
from tempfile import TemporaryDirectory
from threading import Thread

import uvicorn
from playwright.sync_api import expect, sync_playwright

from privacy_consent.api import create_app
from privacy_consent.connections import generate
from privacy_consent.store import Store


def visit(browser, url, token):
    context = browser.new_context(viewport={"width":390, "height":844}, has_touch=True, is_mobile=True)
    page = context.new_page()
    page.goto(url)
    page.get_by_label("个人入场凭证").fill(token)
    page.get_by_role("button",name="进入",exact=True).click()
    expect(page.get_by_role("button", name="导入我的材料")).to_be_visible()
    return page


def import_one(page, image):
    page.get_by_role("button",name="导入我的材料").click()
    if image:
        page.locator("#file").set_input_files(Path(__file__).parent / "fixtures/external-profile.png")
        expect(page.get_by_alt_text("本机预览所选图片")).to_be_visible()
        page.locator("#ocr").click()
        expect(page.locator("#material")).not_to_have_value("",timeout=90000)
    page.locator("#material").fill("你会在纸地图上记录散步路线。你想在周末认识新人。")
    page.locator("#preview").click()
    expect(page.locator("#lines input:checked")).to_have_count(0)
    first = page.locator("#lines > div").first
    first.locator("summary").click()
    first.locator("textarea").fill("我会在纸上画当天的散步路线。")
    first.get_by_role("button",name="应用修改到草稿").click()
    expect(first).to_contain_text("我会在纸上画当天的散步路线")
    first.locator("input").check()
    page.locator("#save").click()
    expect(page.locator("#profile")).to_contain_text("我会在纸上画当天的散步路线")
    expect(page.locator("#profile")).not_to_contain_text("周末认识新人")
    line = page.locator("#profile details").first
    line.locator("summary").click()
    line.locator("select").select_option("walking")
    line.get_by_role("button",name="确认此句并允许作为活动依据参与匹配").click()
    expect(line).to_contain_text("已授权匹配")
    line.locator("summary").click()
    line.get_by_role("button",name="查看此句可向对方展示的措辞").click()
    line.get_by_role("button",name="批准展示这句话").click()
    expect(line).to_contain_text("已批准上述措辞")


def choose_activity(page, email):
    page.get_by_text("单独填写本周活动意愿",exact=True).click()
    for index, value in enumerate(("walking","walking","exchange",email)):
        row = page.locator("#choices article").nth(index)
        if index < 3:
            row.locator("select").select_option(value)
        else:
            row.locator("input").fill(value)
        row.locator("button").first.click()
        expect(row).to_contain_text("已授权")


def run():
    expect.set_options(timeout=30000)
    with TemporaryDirectory() as tmp, socket.socket() as sock, sync_playwright() as pw:
        store = Store(Path(tmp) / "pilot.db")
        tokens = [store.create_user()[1] for _ in range(2)]
        sock.bind(("127.0.0.1", 0))
        addr,port = sock.getsockname()
        server = uvicorn.Server(uvicorn.Config(create_app(store),log_level="error"))
        thread = Thread(target=server.run,kwargs={"sockets":[sock]},daemon=True)
        thread.start()
        try:
            browser = pw.webkit.launch()
            a,b = [visit(browser,f"http://{addr}:{port}/pilot/",token) for token in tokens]
            import_one(a,True)
            expect(b.locator("#profile")).not_to_contain_text("散步路线")
            choose_activity(a,"one@example.invalid")
            choose_activity(b,"two@example.invalid")
            assert generate(store) == 1
            for page in (a,b):
                page.locator("#refresh").click()
                expect(page.locator("#cards")).to_contain_text("待决定")
            a.locator("#cards summary").click()
            a.get_by_label("你愿意收到这次提议吗？").select_option("yes")
            a.get_by_label("参与会给原有安排增加多少负担？").select_option("some")
            a.get_by_role("button",name="保存本人反馈").click()
            expect(a.locator("#cards")).to_contain_text("待决定")
            b.locator("#cards summary").click()
            expect(b.get_by_label("你愿意收到这次提议吗？")).to_have_value("")
            a.get_by_role("button",name="愿意认识").click()
            expect(a.locator("#cards")).not_to_contain_text("two@example.invalid")
            b.get_by_role("button",name="愿意认识").click()
            expect(b.locator("#cards")).to_contain_text("one@example.invalid")
            a.locator("#refresh").click()
            expect(a.locator("#cards")).to_contain_text("two@example.invalid")
            a.locator("#cards summary").click()
            expect(a.get_by_label("你愿意收到这次提议吗？")).to_have_value("yes")
            a.get_by_role("button",name="撤回本人反馈").click()
            expect(a.get_by_label("你愿意收到这次提议吗？")).to_have_value("")
            a.get_by_role("button",name="退出账户").click()
            expect(a.locator("#profile")).to_be_empty()
            a.get_by_label("个人入场凭证").fill(tokens[0])
            a.get_by_role("button",name="进入",exact=True).click()
            expect(a.locator("#profile")).to_contain_text("我会在纸上画当天的散步路线")
            print("WebKit: two isolated accounts, screenshot, edited selection, permissions, mutual acceptance, feedback and readback passed.")
        finally:
            server.should_exit = True
            thread.join(10)


if __name__ == "__main__":
    run()
