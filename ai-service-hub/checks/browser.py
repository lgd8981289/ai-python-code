"""仅由 verify.py 在隔离环境调用，独立浏览器上下文不读取本机用户草稿。"""

import os
import re

from playwright.sync_api import expect, sync_playwright

# 只接受 verify.py 创建的临时项目名，避免误操作课堂环境。
if not re.fullmatch(r"hub-test-[a-f0-9]{10}", os.getenv("HUB_TEST", "")):
    raise SystemExit("请运行 verify.py --browser")

with sync_playwright() as p:
    # 用无头 Chromium 打开页面；HUB_CHROMIUM 可指定本机浏览器路径。
    b = p.chromium.launch(executable_path=os.getenv("HUB_CHROMIUM"))
    # 默认按桌面宽度 1360 打开，手机宽度在后面的循环里单独切换。
    t = b.new_page(viewport={"width": 1360, "height": 900})
    # 单个元素最多等 6.5 秒，超时按失败处理。
    t.set_default_timeout(6500)
    # 收集页面 JS 异常和 4xx/5xx 响应，每轮操作后统一断言为空。
    problems = []
    t.on("pageerror", lambda e: problems.append(str(e)))
    t.on(
        "response",
        lambda r: problems.append((r.status, r.url)) if r.status >= 400 else None,
    )
    # 端口由 verify.py 临时分配，通过 HUB_PORT 传进来。
    base = "http://127.0.0.1:" + os.environ["HUB_PORT"]

    def ui(cmd):
        # 页面按钮统一带 data-cmd 标记，点击后由页面脚本分发到对应接口。
        t.click('[data-cmd="' + cmd + '"]')

    def ok():
        # 操作后等页面刷新，再确认没有报错、没有错误提示、没有横向溢出。
        t.wait_for_timeout(200)
        assert not problems, problems
        assert not t.inner_text("#notice"), t.inner_text("#notice")
        assert t.evaluate("document.body.scrollWidth") <= t.viewport_size["width"]

    try:
        # 售后工作台：生成草稿、重新生成、确认后刷新、再问一个复合问题。
        t.goto(base + "/desk")
        t.wait_for_selector("#list button")
        t.click("#generate")
        t.wait_for_selector(".source")
        r = t.inner_text("#operation")
        t.click("#confirm")
        # 再生成一次会新建业务，编号必须和刚才那笔不同。
        t.click("#generate")
        t.wait_for_selector(".source")
        assert t.inner_text("#operation") != r
        expect(t.locator("#confirm")).to_be_enabled()
        r = t.inner_text("#operation")
        t.click("#confirm")
        # 刷新后确认结果还在，按钮变成不可再点。
        t.reload()
        expect(t.locator("#operation")).to_have_text(r)
        expect(t.locator("#status")).to_have_text("草稿已确认")
        expect(t.locator("#confirm")).to_be_disabled()
        # 「退货 + 退款进度」涉及两段手册，引用区应给出两条依据。
        t.click("#edit")
        t.fill("#question", "我想退货，要带什么？退款进度怎么看？")
        t.click("#generate")
        expect(t.locator(".source")).to_have_count(2)
        print("二次确认与复合问答通过", flush=True)
        # 控制台默认按段发送。切到逐字模式后，第一句话没写完时就能停止。
        t.goto(base + "/console")
        t.wait_for_selector("#model option", state="attached")
        t.uncheck("#knowledge")
        t.click("#timing summary")
        expect(t.locator("#byChar")).not_to_be_checked()
        t.fill("#gap", "750")
        t.check("#byChar")
        expect(t.locator("#charGap")).to_have_value("200")
        expect(t.locator("#gap")).to_be_hidden()
        expect(t.locator("#cache")).to_be_disabled()
        with t.expect_request("**/v1/chat/completions") as sent:
            t.click("#send")
        assert sent.value.post_data_json["mock_char_ms"] == 200
        expect(t.locator("#answer")).to_have_text(re.compile(r"^您[^？]{0,10}$"))
        t.click("#stop")
        expect(t.locator("#time")).to_contain_text("已停止")
        expect(t.locator("#send")).to_be_enabled()
        # 改动每字间隔后重新提问，检查发往网关的参数和两句完整的回答。
        t.fill("#charGap", "30")
        with t.expect_request("**/v1/chat/completions") as sent:
            t.click("#send")
        assert sent.value.post_data_json["mock_char_ms"] == 30
        expect(t.locator("#time")).to_contain_text("完成")
        expect(t.locator("#answer")).to_contain_text("照片发给我。")
        t.uncheck("#byChar")
        expect(t.locator("#gap")).to_have_value("750")
        expect(t.locator("#cache")).to_be_enabled()
        ok()
        print("逐字发送、停止与间隔切换通过", flush=True)
        # 控制台 Agent 任务：正常执行、预算不足、运行中取消。
        t.goto(base + "/console#runs")
        t.wait_for_selector("#runBudget")
        ok()
        ui("startRun")
        expect(t.locator("#other")).to_contain_text("签收 30 天", timeout=14000)
        ok()
        # 预算设为 256 时，每笔预留 256，第二步就会被拦下。
        t.select_option("#runBudget", "256")
        ui("startRun")
        expect(t.locator("#other")).to_contain_text("任务剩余积分不足", timeout=8500)
        ui("startRun")
        # 启动后立刻取消，页面提示已取消，后台仍会核对已发出的请求。
        t.locator('[data-cmd^="cancelRun/"]').first.click()
        expect(t.locator("#other")).to_contain_text("已取消", timeout=5000)
        t.wait_for_timeout(1600)
        ok()
        print("Agent 正常、预算不足、取消通过", flush=True)
        # 桌面和手机宽度各走一遍主要页面，检查布局与交互。
        for width in [1360, 390]:
            t.set_viewport_size({"width": width, "height": 860})
            # 故障工单：展开一条线索，提交正确答案。
            t.goto(base + "/console#incidents")
            t.wait_for_selector('[data-cmd="incident/INC-001"]')
            ok()
            ui("incident/INC-001")
            t.locator("details.clue summary").first.click()
            t.check('[name="answer"][value="1"]')
            ui("judge/INC-001")
            expect(t.locator("#judgement")).to_contain_text("判断正确")
            ok()
            # 调用记录页：等待延迟统计渲染完成。
            ui("tab/7")
            t.wait_for_selector(".latency")
            ok()
            # 知识库页：三位主管可选，复制当前版后可以对比两版手册。
            ui("tab/4")
            t.wait_for_selector("#candidate")
            assert t.locator('[name="reader"]').count() == 3
            ui("copyCurrent")
            expect(t.locator("#manual")).to_have_value(re.compile(".*E17.*"))
            ui("compareBook")
            expect(t.locator("#comparison")).to_contain_text("20 / 20")
            ok()
            # Agent 任务页加载正常；再逐个打开其余标签页确认无报错。
            ui("tab/8")
            t.wait_for_selector("#runBudget")
            ok()
            for i in [0, 1, 2, 3, 5, 6]:
                ui("tab/" + str(i))
                ok()
            print("UI OK", width, flush=True)
    finally:
        # 结束时打印收集到的问题，再关闭浏览器。
        print("problems", problems)
        b.close()
