"""只在 verify.py 分配的三个独立服务上执行。普通 pytest 保留轻量入口。"""

import asyncio
import json
import os
from uuid import uuid4

import httpx
import pytest

import showcase
from ai_hub.mock import FIRST, SECOND
from hub import billing, knowledge, leases
from hub.db import Row, one, rows, stores
from hub.routing import Chat, Router
from hub.service import Operation
from showcase import platform_server

# 集成用例统一标记：只在 verify.py 创建的临时项目里运行。
isolated = pytest.mark.skipif(
    not os.getenv("HUB_TEST", "").startswith("hub-test-"), reason="请运行 verify.py"
)
PATH = "/v1/chat/completions"


# 默认用客服应用 support，可指定应用名和幂等键。
def headers(app: str = "support", key: str = "") -> dict[str, str]:
    return {
        "Authorization": "Bearer demo-" + app,
        "Idempotency-Key": key or uuid4().hex,
    }


# 固定首段延迟 2ms、段间默认 10ms；调用方可用关键字覆盖其他字段。
def ask(**settings: object) -> Row:
    return dict(
        model="smart-chat",
        messages=[dict(role="user", content="E17")],
        mock_ttft_ms=2,
        mock_chunk_ms=settings.pop("mock_chunk_ms", 10),
        **settings,
    )


# 用响应头里的业务编号查平台详情，顺便断言业务接口成功。
async def trace(
    user: httpx.AsyncClient, r: httpx.Response, app: str = "support"
) -> Row:
    r.raise_for_status()
    reply = await user.get(
        "/v1/requests/" + r.headers["X-Operation-ID"], headers=headers(app)
    )
    reply.raise_for_status()
    return reply.json()


# 两个独立连接池代表两个网关。手动推进冷却截止时间，不必等待八秒。
@isolated
def test_probe() -> None:
    async def check() -> None:
        async with stores() as first, stores() as second:
            # 用临时健康键，不碰真实路由的熔断状态；两个连接池模拟两台网关。
            key = "health:test:" + uuid4().hex
            # 连续上报 3 次失败，达到阈值 3 后熔断 8 秒。
            for _ in range(3):
                await first.command(
                    "EVAL", leases.REPORT, 1, key, 0, "r", "fail", 3, 8, 23
                )
            # 另一台网关探测得到 -1，表示还在冷却期。
            assert await second.command("EVAL", leases.PROBE, 1, key, "other") == -1
            # 把冷却截止时间改到过去，模拟冷却结束。
            await first.command("HSET", key, "until", 1)
            # 冷却结束后只允许一台网关拿到探测资格，返回当前代次 1。
            assert await second.command("EVAL", leases.PROBE, 1, key, "owner") == 1
            # 其他网关再探测仍返回 -1，避免同时放大量探测请求。
            assert await first.command("EVAL", leases.PROBE, 1, key, "r") == -1
            # 代次不匹配的上报会被忽略，探测锁仍归 owner。
            await first.command("EVAL", leases.REPORT, 1, key, 0, "r", "ok", 3, 8, 23)
            assert await first.command("GET", key + ":probe") == "owner"
            # 持有者带正确代次上报成功，冷却时间清零。
            await second.command(
                "EVAL", leases.REPORT, 1, key, 1, "owner", "ok", 3, 8, 23
            )
            assert await first.command("HGET", key, "until") == "0"

    asyncio.run(check())


# 主模型拒绝时自动换备用且只结算一次；同键重放沿用业务编号但入站编号不同。
@isolated
def test_route_and_replay() -> None:
    async def check() -> None:
        async with (
            platform_server() as url,
            httpx.AsyncClient(base_url=url, trust_env=False) as user,
        ):
            # 用同一幂等键和请求体发一笔主模型 500 故障请求。
            h = headers()
            body = ask(stream=True, mock_fault="500")
            r = await user.post(PATH, json=body, headers=h)
            item = await trace(user, r)
            # 两次尝试：primary 拒绝、backup 完成，按备用单价共 64 积分并结算。
            assert [a["model"] for a in item["attempts"]] == ["primary", "backup"]
            assert item["cost"] == 64 and item["state"] == "settled"
            # 同键重放：业务编号不变，但入站请求编号是新的。
            replay = await user.post(PATH, json=body, headers=h)
            assert replay.headers["X-Operation-ID"] == item["rid"]
            assert replay.headers["X-Request-ID"] != r.headers["X-Request-ID"]
            # 同键换内容 409；不带凭据 401；普通凭据访问管理接口 403。
            assert (await user.post(PATH, json=ask(), headers=h)).status_code == 409
            assert (await user.post(PATH, json=body)).status_code == 401
            assert (await user.get("/lab/overview")).status_code == 403
            # 同企业另一应用按编号查不到这笔业务，返回 404。
            assert (
                await user.get("/v1/requests/" + item["rid"], headers=headers("sales"))
            ).status_code == 404
            # 两家企业可以独立使用相同业务键。
            other = headers("service", h["Idempotency-Key"])
            r2 = await user.post(PATH, json=ask(), headers=other)
            assert r2.status_code == 200 and r2.headers["X-Operation-ID"] != item["rid"]
            # 流中断：没有 [DONE]、只有一次尝试，缺用量进入待核对。
            half = await user.post(
                PATH, headers=headers(), json=ask(stream=True, mock_fault="interrupt")
            )
            bad = await trace(user, half)
            assert "data: [DONE]" not in half.text and len(bad["attempts"]) == 1
            assert bad["state"] == "pending_reconcile" and bad["tokens"] is None
            # 连续核对两次，只按回执结算一次 18 积分并标记用量来源。
            async with stores() as db:
                await billing.reconcile_pending(db)
                await billing.reconcile_pending(db)
                final = await trace(user, half)
                assert final["cost"] == 18 and final["usage_source"] == "receipt"

    asyncio.run(check())


# 从网关响应逐条取正文，验证拆字发生在浏览器收到消息之前。
@isolated
def test_character_stream() -> None:
    def pieces(response: httpx.Response) -> list[str]:
        result: list[str] = []
        for line in response.raise_for_status().text.splitlines():
            if line.startswith("data: {"):
                for choice in json.loads(line[6:]).get("choices", []):
                    if "content" in choice["delta"]:
                        result.append(choice["delta"]["content"])
        return result

    async def check() -> None:
        async with (
            platform_server() as url,
            httpx.AsyncClient(base_url=url, trust_env=False) as user,
        ):
            normal = await user.post(PATH, headers=headers(), json=ask(stream=True))
            assert pieces(normal) == [FIRST, SECOND]
            # 逐字发送保留所有空格和换行，记账用量不随消息条数变化。
            body = ask(stream=True, mock_char_ms=2)
            slow = await user.post(PATH, headers=headers(), json=body)
            assert pieces(slow) == list(FIRST + SECOND)
            assert slow.text.endswith("data: [DONE]\n\n")
            item = await trace(user, slow)
            assert item["tokens"] == 32 and item["answer"] == FIRST + SECOND

            # 「第一句后中断」仍要把整句发完，不能只发第一个字。
            half = await user.post(
                PATH, headers=headers(), json=body | {"mock_fault": "interrupt"}
            )
            assert pieces(half) == list(FIRST)
            assert "[DONE]" not in half.text and "upstream_error" in half.text
            # 中断后按模拟供应商的回执核对，释放这笔测试预留的额度。
            async with stores() as db:
                await billing.reconcile_pending(db)
            assert (await trace(user, half))["cost"] == 18

    asyncio.run(check())


# 两家应用共享企业余额：只剩 256 时只能放行一笔，结算后冻结释放回余额。
@isolated
def test_shared_balance() -> None:
    async def check() -> None:
        async with (
            platform_server() as url,
            stores() as db,
            httpx.AsyncClient(base_url=url, trust_env=False) as user,
        ):
            # 把企业 A 的余额压到只够一笔预留（256）。
            async with db.bill.begin() as c:
                await rows(c, "UPDATE quota_accounts SET balance=256 WHERE tenant='a'")
            # support 和 sales 并发各要预留 256，只能成功一笔，另一笔 402。
            pair = await asyncio.gather(
                *(
                    user.post(PATH, headers=headers(name), json=ask(mock_chunk_ms=300))
                    for name in ("support", "sales")
                )
            )
            assert sorted(r.status_code for r in pair) == [200, 402]
            async with db.bill.begin() as c:
                wallet = await one(
                    c,
                    """SELECT balance,held FROM quota_accounts
                    WHERE tenant='a'""",
                )
                # 成功那笔按 32 积分结算，余额 224，冻结归零。
                assert wallet == {"balance": 224, "held": 0}
                # 恢复余额，避免影响其他测试。
                await rows(
                    c, "UPDATE quota_accounts SET balance=100000 WHERE tenant='a'"
                )

    asyncio.run(check())


# 名额只有 1 个时，断开第一条连接应立即释放名额，不等到 6 秒，并记为客户端中止。
@isolated
def test_abort_releases_only_slot() -> None:
    async def check() -> None:
        async with (
            platform_server(slots=1) as url,
            httpx.AsyncClient(base_url=url, trust_env=False) as user,
        ):
            async with user.stream(
                "POST",
                PATH,
                headers=headers(),
                json=ask(stream=True, mock_chunk_ms=6000),
            ) as r:
                # 保存迭代器，避免读完一行就被回收，提前关闭了 HTTP 响应。
                lines = r.aiter_lines()
                assert "您好" in await anext(lines)
                # 第一位拿到名额后，让第二位来排队；关闭连接前它不应完成。
                waiting = asyncio.create_task(
                    user.post(PATH, headers=headers("sales"), json=ask())
                )
                await asyncio.sleep(0.12)
                assert not waiting.done()
            # 关闭第一条响应上下文后，第二位很快拿到 200，不必等 6 秒。
            assert (await asyncio.wait_for(waiting, 2)).status_code == 200
            # 轮询业务详情直到它离开 processing。
            for _ in range(20):
                detail = await trace(user, r)
                if detail["state"] != "processing":
                    break
                await asyncio.sleep(0.05)
            # 客户端主动断开记成 client_aborted。
            assert (await trace(user, r))["end_reason"] == "client_aborted"

    asyncio.run(check())


# 缓存按企业和版本隔离：试用不泄露给正式读者，全量后换版并绕过旧缓存。
@isolated
def test_isolation_cache_and_publish() -> None:
    async def check() -> None:
        async with (
            platform_server() as url,
            stores() as db,
            httpx.AsyncClient(base_url=url, trust_env=False) as user,
        ):
            # 打开知识库和缓存问 E17，返回业务详情。
            async def read(name: str) -> Row:
                r = await user.post(
                    PATH,
                    headers=headers(name),
                    json=ask(knowledge=True, use_cache=True),
                )
                return await trace(user, r, name)

            # 企业 A 和企业 B 各自检索手册，同一企业重复提问命中缓存，状态 free。
            a, b = await read("support"), await read("service")
            assert "型号" in a["answer"] and "批次" in b["answer"]
            assert (await read("support"))["state"] == "free"
            # 销售没有手册读权限，检索接口直接 403。
            assert (
                await user.post(
                    "/v1/retrieve", headers=headers("sales"), json={"query": "E17"}
                )
            ).status_code == 403
            # 为企业 A 上传新版；发布前客服仍读旧版并命中旧缓存。
            new = await knowledge.upload(db, "a", "E17 新版操作")
            assert (await read("support"))["version"] == a["version"]
            # 连续切片两次：第二次版本已就绪，直接返回不重复写。
            await knowledge.ingest(db, new, False)
            await knowledge.ingest(db, new, False)
            # 设为试用版（不限名单）；主管读到新版，客服仍读旧版。
            await knowledge.publish(db, "a", new, True)
            assert (await read("trainer"))["version"] == new
            assert (await read("support"))["version"] == a["version"]
            # 全量发布后客服换新版本：缓存不命中，回答包含新版字样。
            await knowledge.publish(db, "a", new)
            revised = await read("support")
            assert not revised["cache_hit"] and "新版" in revised["answer"]
            assert (await read("service"))["version"] == b["version"]

    asyncio.run(check())


# 审计事件重复投递不会写两条：重置后重投两次，审计和会话各只有一条。
@isolated
def test_outbox_repeated_delivery() -> None:
    async def check() -> None:
        async with (
            platform_server() as url,
            stores() as db,
            httpx.AsyncClient(base_url=url, trust_env=False) as user,
        ):
            # 发一笔带 thread 且审计延迟的请求：结算成功，但事件还没投递。
            r = await user.post(
                PATH, json=ask(thread="case", mock_fault="audit"), headers=headers()
            )
            item = await trace(user, r)
            assert item["state"] == "settled" and not item["audit"][0]["delivered"]
            # 手动把事件改回未投递并立即投递，连续做两次。
            for _ in range(2):
                async with db.bill.begin() as c:
                    await rows(
                        c,
                        """UPDATE outbox_events SET delivered=0,available=NOW()
                        WHERE rid=:r""",
                        r=item["rid"],
                    )
                await billing.deliver(db)
            # 审计表按事件号去重，只保留一条；会话消息也只有一条。
            async with db.pg.connect() as c:
                found = await rows(
                    c, "SELECT * FROM audit_logs WHERE rid=:r", r=item["rid"]
                )
                assert len(found) == 1
            assert (
                len((await user.get("/v1/threads/case", headers=headers())).json()) == 1
            )

    asyncio.run(check())


@isolated
def test_singleflight_and_usage() -> None:
    async def check() -> None:
        async with (
            platform_server() as url,
            httpx.AsyncClient(base_url=url, trust_env=False) as user,
        ):
            # 三个业务键同时发同一问题并开缓存：一个回源，另外两个等结果复用。
            replies = await asyncio.gather(
                *(
                    user.post(PATH, json=ask(use_cache=True), headers=headers())
                    for _ in range(3)
                )
            )
            # 两次缓存命中，集合里只有一笔结算、一次模型尝试。
            results = [await trace(user, r) for r in replies]
            assert sum(r["cache_hit"] for r in results) == 2
            assert sum(r["settlements"] for r in results) == 1
            assert sum(len(r["attempts"]) for r in results) == 1
            # 文本完整与用量可信是两项独立判断。
            r = await user.post(
                PATH, json=ask(mock_fault="no_usage"), headers=headers()
            )
            missing = await trace(user, r)
            assert missing["end_reason"] == "completed"
            assert missing["tokens"] is None and missing["state"] == "pending_reconcile"

    asyncio.run(check())


# 同一把销售助手密钥下，对照请求模型校验、业务校验和实际发往模型的请求。
@isolated
def test_chat_input(monkeypatch: pytest.MonkeyPatch) -> None:
    token = uuid4().hex
    monkeypatch.setenv("HUB_ADMIN_TOKEN", token)
    # 观察变量：prepare 执行过的业务编号、发往模型的温度、共享客户端和响应。
    prepared: list[str] = []
    sent: list[float] = []
    clients: list[httpx.AsyncClient] = []
    replies: list[httpx.Response] = []
    prepare = Operation.prepare

    # chat() 创建操作后才会调 prepare。记下编号，继续执行原来的业务检查。
    async def observe_prepare(op: Operation, key: str) -> None:
        prepared.append(op.rid)
        await prepare(op, key)

    # 只观察网关访问模拟模型的客户端，不统计应用向网关发出的请求。
    def observe_router(client: httpx.AsyncClient, slots: int) -> Router:
        # HTTPX 即将发送时读取序列化后的温度，不打印凭据和消息正文。
        async def sending(request: httpx.Request) -> None:
            sent.append(json.loads(request.content)["temperature"])
            clients.append(client)

        # 只保留响应引用。让网关自己读流、关闭响应，稍后再检查状态。
        async def received(response: httpx.Response) -> None:
            replies.append(response)

        client.event_hooks["request"].append(sending)
        client.event_hooks["response"].append(received)
        return Router(client, slots)

    # 包住真实实现只加记录，不改变业务行为。
    monkeypatch.setattr(Operation, "prepare", observe_prepare)
    monkeypatch.setattr(showcase, "Router", observe_router)

    async def check() -> None:
        async with (
            platform_server() as url,
            httpx.AsyncClient(base_url=url, trust_env=False) as user,
        ):
            # 发一笔请求并校验：有 expected 要求正常出流，否则要求 422。
            async def send(body: Row, expected: float | None) -> None:
                role = body["messages"][-1]["role"]
                values = {
                    k: body[k] for k in ("temperature", "temprature") if k in body
                }
                print(f"\n末条消息 {role}  {values}")
                start = len(sent)
                r = await user.post(PATH, json=body, headers=headers("sales"))
                rid = r.headers["X-Request-ID"]
                print(f"HTTP {r.status_code}  prepare 执行 {prepared.count(rid)} 次")
                print(f"发往模型 {len(sent) - start} 次")
                if expected is not None:
                    # 正常路径：prepare 只执行一次、模型只调一次，温度按请求体传给模型；
                    # 上游响应已关闭，但共享客户端仍保持打开供后续复用。
                    print("发出的温度", sent[start:])
                    assert r.status_code == 200 and "data: [DONE]" in r.text
                    assert prepared.count(rid) == 1 and sent[start:] == [expected]
                    assert replies[-1].is_closed and not clients[-1].is_closed
                    return

                # 两类 422 都有入站记录。用业务检查的调用次数区分拒绝位置。
                assert r.status_code == 422 and "X-Operation-ID" not in r.headers
                assert len(sent) == start
                record = await user.get(
                    "/lab/record/" + rid, headers={"X-Console": token}
                )
                entry = record.raise_for_status().json()["inbound"]
                assert entry["status"] == 422 and entry["outcome"] == "rejected"
                assert entry["app"] == "sales" and entry["rid"] == ""
                print(r.json()["detail"])
                print(
                    f"app={entry['app']}  outcome={entry['outcome']}  "
                    f"rid={entry['rid']!r}"
                )
                # assistant 能通过模型校验，但在业务校验被拒；其他字段错误更早被拒。
                if role == "assistant":
                    assert prepared.count(rid) == 1
                    assert r.json()["detail"] == "最后一条应为用户消息"
                else:
                    assert rid not in prepared
                    assert r.json()["detail"] == "请检查字段、类型和范围"

            base = ask(stream=True)
            base["messages"] = [
                dict(role="user", content="客户说机器显示 E17，帮我写两句话。")
            ]
            correct = base | {"temperature": 0.2}
            typo = base | {"temprature": 0.2}
            # 选一个不同于默认值 0.7 的温度，才能发现拼错字段后参数被丢弃。
            await send(base, 0.7)
            await send(correct, 0.2)
            await send(base | {"temperature": "0.2"}, None)
            await send(typo, None)
            # 只在这次本地校验中忽略多余字段：温度会悄悄退回默认 0.7，所以必须严格校验。
            loose = Chat.model_validate(typo, extra="ignore")
            print("单独忽略未知字段后", loose.temperature)
            assert loose.temperature == 0.7
            await send(correct, 0.2)
            # assistant 角色本身合法，但放在最后一条会触发业务规则被拒。
            message = base["messages"][0] | {"role": "assistant"}
            await send(correct | {"messages": [message]}, None)
            # 所有请求都复用同一个共享客户端实例。
            assert all(client is clients[0] for client in clients)

        # 只有退出网关上下文后，共享客户端才真正关闭。
        assert clients[0].is_closed

    asyncio.run(check())


# 参数校验发生在限流之前：无效请求不能消耗每分钟 1 次的调用额度。
@isolated
def test_quota_and_validation() -> None:
    async def check() -> None:
        async with (
            platform_server() as url,
            stores() as db,
            httpx.AsyncClient(base_url=url, trust_env=False) as user,
        ):
            # 把 trainer2 的每分钟请求上限压低到 1。
            async with db.bill.begin() as c:
                await rows(c, "UPDATE api_keys SET rpm=1 WHERE app='trainer2'")
            h = headers("trainer2")
            # 温度传字符串、多传 tenant 字段都在参数校验阶段 422，不消耗额度。
            for invalid in (ask(temperature="0.7"), ask(tenant="b")):
                assert (
                    await user.post(PATH, json=invalid, headers=h)
                ).status_code == 422
            # 第一笔合法请求用完这 1 次额度，第二笔 429。
            assert (await user.post(PATH, json=ask(), headers=h)).status_code == 200
            second = await user.post(PATH, json=ask(), headers=headers("trainer2"))
            assert second.status_code == 429

    asyncio.run(check())


# 管理接口全流程：企业、应用策略、成员权限、试用检索、费用核对、轮换和账务恢复。
@isolated
def test_control(monkeypatch: pytest.MonkeyPatch) -> None:
    token = uuid4().hex
    monkeypatch.setenv("HUB_ADMIN_TOKEN", token)

    async def check() -> None:
        async with (
            platform_server() as url,
            stores() as db,
            httpx.AsyncClient(
                base_url=url, trust_env=False, headers={"X-Console": token}
            ) as client,
        ):
            # 配了正式管理员令牌时，页面里不下发令牌。
            assert token not in (await client.get("/console")).text
            # 健康、总览和路由列表都能正常读取。
            status = await client.get("/lab/health")
            assert "reconcile" in status.raise_for_status().json()["queues"]
            assert (await client.get("/lab/overview")).raise_for_status().json()["apps"]
            assert (await client.get("/lab/routes")).raise_for_status().json()["routes"]
            # 新建企业 store 和应用 portal，密钥只在创建响应里返回一次。
            team = "/lab/tenants/store"
            (await client.post(team + "?title=store&credits=90000")).raise_for_status()
            base = "/lab/apps/store"
            created = (
                (await client.post(base + "?title=portal")).raise_for_status().json()
            )
            aid = created["app"]
            base += "/" + aid
            cred = {"Authorization": "Bearer " + created["key"]}
            # 设定策略：强制成员凭据、可用 quick 路由、资料库 manual 和 tech。
            policy = dict(
                can_read=True,
                libraries="manual,tech",
                require_member=True,
                routes="quick",
                budget=4000,
            )
            (await client.post(base + "/policy", json=policy)).raise_for_status()
            # 新建自定义路由 quick，积分单价和采购成本都非零。
            (
                await client.post(
                    "/lab/routes",
                    json=dict(
                        name="quick",
                        targets=[
                            dict(
                                provider="mock",
                                model="primary",
                                input_rate=2,
                                output_rate=4,
                                input_cost=10,
                                output_cost=15,
                            )
                        ],
                    ),
                )
            ).raise_for_status()
            # 应用要求成员凭据，只带应用密钥访问被 403。
            assert (
                await client.post(PATH, headers=cred, json=ask())
            ).status_code == 403
            for role in ("admin", "trainer"):
                result = (
                    (
                        await client.post(
                            "/lab/members/store",
                            json=dict(title=role, role=role, libraries="tech"),
                        )
                    )
                    .raise_for_status()
                    .json()
                )
                if role == "admin":
                    # 企业管理员跨企业建应用被 403，总览也只看到本企业的应用。
                    scoped = {"X-Console": result["key"]}
                    forbidden = await client.post("/lab/apps/a?title=x", headers=scoped)
                    assert forbidden.status_code == 403
                    overview = await client.get("/lab/overview", headers=scoped)
                    assert len(overview.json()["apps"]) == 1
                else:
                    # 主管密钥放进 X-Member-Key，后续请求带成员身份。
                    cred["X-Member-Key"] = result["key"]
            # 主管成员只有 tech 库权限：访问 tech 可以，换 manual 库被 403。
            body = ask() | dict(model="quick", knowledge=True, library="tech")
            forbidden = await client.post(
                PATH, headers=cred, json=body | dict(library="manual")
            )
            assert forbidden.status_code == 403
            sample = knowledge.MANUALS["a"]
            # 上传预览把两行手册解析成两片。
            preview = await client.post(
                "/lab/preview", files={"file": ("x.md", sample)}
            )
            assert preview.json()["total"] == 2
            # 直接通过内部函数上传 store/tech 手册并发布为试用版（不限名单）。
            version = await knowledge.upload(db, "store/tech", sample)
            await knowledge.ingest(db, version, False)
            await knowledge.publish(db, "store/tech", version, True)
            # 五条检索的预期条数：复合问题 2 条，无依据或跨领域 0 条，问型号 1 条。
            for q, n in [
                ("E17 和 E26 各怎么处理", 2),
                ("这台洗衣机的保修期是多久？", 0),
                ("出差的住宿费怎么报销？", 0),
                ("E99", 0),
                ("设备型号", 1),
            ]:
                result = await client.post(
                    "/v1/retrieve",
                    headers=cred,
                    json=dict(query=q, library="tech", debug=True),
                )
                assert len(result.raise_for_status().json()["data"]) == n
            # 同一幂等键连发两次：两次入站、一次模型尝试，费用 104 积分、
            # 采购成本 420 微元，两次查询结果一致。
            h = cred | {"Idempotency-Key": uuid4().hex}
            item: Row = {}
            for _ in range(2):
                response = await client.post(PATH, headers=h, json=body)
                response.raise_for_status()
                rid = response.headers["X-Request-ID"]
                detail = await client.get("/lab/record/" + rid)
                item = detail.raise_for_status().json()
                assert item["cost"] == 104 and item["supplier_micro"] == 420
            assert len(item["requests"]) == 2 and len(item["attempts"]) == 1
            # 总览统计按这个应用过滤：只算这一笔，费用 104。
            stats = (await client.get("/lab/overview?days=1&app=" + aid)).json()[
                "stats"
            ]
            assert int(stats["cost"]) == 104 and stats["total"] == 1
            # 轮换密钥后旧密钥立即 401。
            (await client.post(base + "/rotate")).raise_for_status()
            assert (await client.post(PATH, headers=h, json=body)).status_code == 401
            # 直接造两笔 200 积分预留：一笔未发出、一笔已标记发出，再让它们超期恢复。
            for started in (False, True):
                ident = uuid4().hex
                held = dict(rid=ident, app=aid, tenant="store", cache_hit=False, rate=1)
                await billing.reserve(db, held, ident, ident, 200)
                if started:
                    await billing.mark_sent(db, held)
                async with db.bill.begin() as c:
                    await rows(
                        c,
                        "UPDATE billing_ledgers SET deadline=UTC_TIMESTAMP() "
                        "WHERE rid=:r",
                        r=ident,
                    )
                await billing.recover(db)
                # 未发出的释放为 released；已发出的转 pending_reconcile 等待核对。
                state = (await client.get("/lab/record/" + ident)).json()["state"]
                assert state == ("pending_reconcile" if started else "released")
                # 人工核对 7 积分成功；重复核对第二次返回 409。
                if started:
                    adjust = "/lab/adjust/" + ident
                    note = dict(amount=7, note="供应商核对凭证")
                    (await client.post(adjust, json=note)).raise_for_status()
                    assert (await client.post(adjust, json=note)).status_code == 409
            async with db.bill.connect() as c:
                balance = await one(
                    c, "SELECT balance,held FROM quota_accounts WHERE tenant='store'"
                )
                # 最终余额对上：初始 90000 减 104 减 7 等于 89889，冻结归零。
                assert balance == dict(balance=89889, held=0)

    asyncio.run(check())


@isolated
def test_real_wire_offline(monkeypatch: pytest.MonkeyPatch) -> None:
    """从 FastAPI 发到本地 HTTPX 替身。禁止对真实模型发请求。"""
    from demo import serve
    from hub.api import application
    from hub.routing import Router

    # 用内存传输替身扮演供应商：不产生真实网络请求，只校验发出去的格式。
    token = uuid4().hex
    seen: list[str] = []

    # 所有请求都要带密钥、只打 chat/completions，且不带模拟参数、要 include_usage。
    # DeepSeek 按访问次数分别模拟连接错误、500 和连接超时，GLM 始终正常返回带用量的流。
    def provider(request: httpx.Request) -> httpx.Response:
        assert request.headers["Authorization"] == "Bearer " + token
        assert request.url.path.endswith("/chat/completions")
        assert b"mock_" not in request.content and b"include_usage" in request.content
        seen.append(request.url.host)
        if request.url.host == "api.deepseek.com":
            if len(seen) == 1:
                raise httpx.ConnectError("离线模拟未建立连接", request=request)
            if len(seen) > 3:
                raise httpx.ConnectTimeout("模拟建连超时", request=request)
            return httpx.Response(500)
        assert request.url.host == "open.bigmodel.cn"
        return httpx.Response(
            200,
            text=(
                'data: {"choices":[{"delta":{"content":"ok"}}]}\n\n'
                'data: {"choices":[],"usage":{"prompt_tokens":7,'
                '"completion_tokens":3,"total_tokens":10}}\n\n'
                "data: [DONE]\n\n"
            ),
        )

    async def check() -> None:
        async with stores() as db:
            await db.setup()
            # 先以 mock 模式建库，再切 real 调用 setup 应被拒绝，防两种模式共用库。
            monkeypatch.setenv("LLM_MODE", "real")
            monkeypatch.setenv("HUB_ADMIN_TOKEN", token)
            monkeypatch.setenv("HUB_LLM_DEEPSEEK", token)
            monkeypatch.setenv("HUB_LLM_GLM", token)
            with pytest.raises(ValueError):
                await db.setup()
            async with (
                httpx.AsyncClient(transport=httpx.MockTransport(provider)) as transport,
                serve(application(db, Router(transport))) as url,
                httpx.AsyncClient(
                    base_url=url, trust_env=False, headers={"X-Console": token}
                ) as client,
            ):
                # 在 real 模式下新建应用，配置 deepseek 主上游和 glm 备用上游。
                created = await client.post("/lab/apps/b?title=offline")
                cred = {
                    "Authorization": "Bearer "
                    + created.raise_for_status().json()["key"]
                }
                route = dict(
                    name="smart-chat",
                    targets=[
                        dict(provider="deepseek", model="model1"),
                        dict(
                            provider="glm", model="model2", input_rate=1, output_rate=2
                        ),
                    ],
                )
                (await client.post("/lab/routes", json=route)).raise_for_status()
                # 真实模式下不能启用模拟发字，校验失败前没有发起供应商请求。
                invalid = await client.post(
                    PATH, headers=cred, json=ask(mock_char_ms=200)
                )
                assert invalid.status_code == 422 and not seen
                # 演示应用 support 没有 real 模式密钥，访问被 403。
                assert (
                    await client.post(PATH, headers=headers(), json=ask())
                ).status_code == 403
                # 主上游连接失败后备用 GLM 完成，usage 上报 10 Token。
                good = await client.post(PATH, headers=cred, json=ask())
                assert good.raise_for_status().json()["usage"]["total_tokens"] == 10
                detail = await client.get(
                    "/v1/requests/" + good.headers["X-Operation-ID"], headers=cred
                )
                result = detail.json()
                # 两次尝试都记录；按 GLM 单价 1 和 2 算出 7+6=13 积分，密钥不能泄露。
                assert len(result["attempts"]) == 2 and result["cost"] == 13
                assert token not in detail.text
                # 另一笔在主上游 500 后缺用量，返回 502，账务转待核对。
                bad = await client.post(PATH, headers=cred, json=ask())
                assert bad.status_code == 502
                lookup = await client.get(
                    "/v1/requests/" + bad.headers["X-Operation-ID"], headers=cred
                )
                assert lookup.json()["state"] == "pending_reconcile"
                # 请求序列：DeepSeek 连接失败、GLM 成功、DeepSeek 500。
                assert seen == [
                    "api.deepseek.com",
                    "open.bigmodel.cn",
                    "api.deepseek.com",
                ]
                # 改成只留主上游且不重试；连接超时返回 504，未发出的预留被释放。
                primary_only = route | dict(retries=0)
                (await client.post("/lab/routes", json=primary_only)).raise_for_status()
                timed = await client.post(PATH, headers=cred, json=ask())
                assert timed.status_code == 504
                assert timed.json()["error"]["code"] == "connect_timeout"
                audit = await client.get(
                    "/v1/requests/" + timed.headers["X-Operation-ID"], headers=cred
                )
                assert audit.json()["state"] == "released"
                assert len(seen) == 4

    asyncio.run(check())


# 投递失败后可以重新派发，晚到的死信不覆盖已经修复成功的版本。
@isolated
def test_deferred_delivery(monkeypatch: pytest.MonkeyPatch) -> None:
    from hub import jobs

    async def check() -> None:
        async with stores() as db:
            await db.setup()
            # 上传一个手册版本，状态 building 等待派发。
            v = await knowledge.upload(db, "a/dispatch", "E17 补发")

            def unavailable(**kwargs: object) -> None:
                raise ConnectionError

            # 第一次让 apply_async 抛异常：派发计数已加一，但消息没发出。
            monkeypatch.setattr(jobs.build, "apply_async", unavailable)
            assert await jobs.dispatch(db, v) == 1
            sent: list[object] = []

            def capture(**kwargs: object) -> None:
                sent.append(kwargs["args"])

            # 第二次派发成功；还在 90 秒租期内，下一次派发领不到任务。
            monkeypatch.setattr(jobs.build, "apply_async", capture)
            assert await jobs.dispatch(db, v) == 1
            assert await jobs.dispatch(db, v) == 0
            assert sent == [(v, 0, 2)]
            # 晚到的死信用旧投递次数 1 归档，此时投递次数已是 2，应被忽略。
            await jobs.archive(db, v, 1)
            await knowledge.ingest(db, v, False)
            async with db.pg.connect() as c:
                doc = await one(
                    c, "SELECT status FROM document_versions WHERE version=:v", v=v
                )
            assert doc["status"] == "ready"

    asyncio.run(check())


# 名额按到达顺序分配：后到的 a 不能插队挤掉先排队的 z，心跳过期的等待者会被清理。
@isolated
def test_fifo_queue() -> None:
    async def check() -> None:
        async with stores() as db:
            k = "slots:" + uuid4().hex
            keys = (k, k + ":waiting", k + ":alive")

            # 用租约脚本尝试领取唯一名额。
            async def take(rid: str) -> bool:
                return bool(await db.command("EVAL", leases.CLAIM, 3, *keys, rid, 1))

            # owner 先拿到名额；z 和 a 依次排队。
            assert await take("owner")
            assert not await take("z")
            assert not await take("a")
            # 释放名额后应该给先排队的 z，而不是后到的 a。
            await db.command("EVAL", leases.RELEASE, 3, *keys, "owner")
            assert not await take("a")
            assert await take("z")
            await db.command("EVAL", leases.RELEASE, 3, *keys, "z")
            # 把 a 的心跳设为过期时间，新来的 new 可以越过已失效的 a。
            await db.command("ZADD", k + ":alive", 0, "a")
            assert await take("new")

    asyncio.run(check())


# 在途请求按开始时的路由版本计价：执行中改单价不影响已开始那笔，重放也保留原版本。
@isolated
def test_price_snapshot(monkeypatch: pytest.MonkeyPatch) -> None:
    token = uuid4().hex
    monkeypatch.setenv("HUB_ADMIN_TOKEN", token)

    async def check() -> None:
        async with (
            platform_server() as url,
            httpx.AsyncClient(
                base_url=url, trust_env=False, headers={"X-Console": token}
            ) as c,
        ):
            # 发布新 smart-chat 路由，指定主模型单价，返回版本号。
            async def price(rate: int) -> int:
                target = dict(
                    provider="mock", model="primary", input_rate=rate, output_rate=rate
                )
                response = await c.post(
                    "/lab/routes", json=dict(name="smart-chat", targets=[target])
                )
                return int(response.raise_for_status().json()["version"])

            # 先以单价 1 发布一个版本，然后开一笔慢流。
            first = await price(1)
            key = headers()
            body = ask(stream=True, mock_chunk_ms=350)
            async with c.stream("POST", PATH, headers=key, json=body) as response:
                response.raise_for_status()
                # 流进行中把单价改成 3，已开始的请求仍按旧版本计价。
                second = await price(3)
                await response.aread()
                old = await trace(c, response)
            repeated = await trace(c, await c.post(PATH, headers=key, json=body))
            current = await trace(c, await c.post(PATH, headers=headers(), json=ask()))
            # 旧请求和重放都按版本 1 算 32 积分；新请求按版本 2 算 96。
            assert old["cost"] == repeated["cost"] == 32
            assert old["route_version"] == repeated["route_version"] == first
            assert current["cost"] == 96 and current["route_version"] == second

    asyncio.run(check())


# 真实语义向量存储的离线验证：用假向量函数代表 embedding 服务，确认按语义命中。
@isolated
def test_semantic_storage_offline(monkeypatch: pytest.MonkeyPatch) -> None:
    # 含「订单」的片段映射到 [0,1]，其他片段映射到 [1,0]。
    async def fake_vectors(parts: list[str]) -> list[list[float]]:
        return [[0.0, 1.0] if "订单" in x else [1.0, 0.0] for x in parts]

    async def check() -> None:
        async with stores() as db:
            # 以 real 模式配置 embedding-3 编码器，替换向量函数避免外呼。
            await db.setup()
            monkeypatch.setenv("LLM_MODE", "real")
            monkeypatch.setenv("HUB_EMBEDDING", "embedding-3")
            monkeypatch.setattr(knowledge, "vectors", fake_vectors)
            # 上传两行文档并切片，走真实向量存储路径。
            v = await knowledge.upload(db, "a/offline", "订单信息\n拍照取证")
            await knowledge.ingest(db, v, False)
            # 查询向量与「拍照取证」更近，应命中它而不是「订单信息」。
            result = await knowledge.inspect(db, "a/offline", v, "如何留存凭证")
            assert result["encoder"] == "embedding-3"
            assert [x["content"] for x in result["data"]] == ["拍照取证"]

    asyncio.run(check())


# 两条完全相同的提问并发进来：一条正常、一条中途中断，用 X-Request-ID 追查对应记录。
@isolated
def test_concurrent_trace(monkeypatch: pytest.MonkeyPatch) -> None:
    import structlog

    from hub import service

    token = uuid4().hex
    monkeypatch.setenv("HUB_ADMIN_TOKEN", token)
    question = "客户说机器显示 E17，帮我写两句话。"
    # 捕获 service.py 收尾日志，观察两笔并发请求各自的 request_finished 记录。
    capture = structlog.testing.LogCapture()
    monkeypatch.setattr(
        service, "logger", structlog.wrap_logger(None, processors=[capture])
    )

    async def check() -> None:
        async with (
            platform_server() as url,
            httpx.AsyncClient(base_url=url, trust_env=False) as user,
        ):
            # 两条消息正文完全一样，靠不同的模拟故障区分成功与中断。
            good_body = ask(stream=True, mock_chunk_ms=40) | {"mock_ttft_ms": 40}
            good_body["messages"] = [dict(role="user", content=question)]
            bad_body = ask(stream=True, mock_fault="interrupt", mock_chunk_ms=20) | {
                "mock_ttft_ms": 10
            }
            bad_body["messages"] = [dict(role="user", content=question)]

            good_resp, bad_resp = await asyncio.gather(
                user.post(PATH, json=good_body, headers=headers()),
                user.post(PATH, json=bad_body, headers=headers()),
            )
            # 流式接口在发完响应头时就已经确定 HTTP 200，但内容结果完全不同。
            good_rid = good_resp.headers["X-Request-ID"]
            bad_rid = bad_resp.headers["X-Request-ID"]
            assert good_resp.status_code == 200 and bad_resp.status_code == 200
            assert good_rid != bad_rid
            assert "data: [DONE]" in good_resp.text
            assert (
                "data: [DONE]" not in bad_resp.text
                and "upstream_error" in bad_resp.text
            )

            print(
                f"\n[并发响应 A] HTTP={good_resp.status_code} "
                f"X-Request-ID={good_rid} "
                f"X-Operation-ID={good_resp.headers['X-Operation-ID']} "
                f"has_done={('data: [DONE]' in good_resp.text)}"
            )
            print(
                f"[并发响应 B] HTTP={bad_resp.status_code} "
                f"X-Request-ID={bad_rid} "
                f"X-Operation-ID={bad_resp.headers['X-Operation-ID']} "
                f"has_done={('data: [DONE]' in bad_resp.text)}"
            )

            # 用失败响应的 X-Request-ID 反查管理记录，与正常请求互不混淆。
            admin = {"X-Console": token}
            bad_item = (
                (await user.get("/lab/record/" + bad_rid, headers=admin))
                .raise_for_status()
                .json()
            )
            good_item = (
                (await user.get("/lab/record/" + good_rid, headers=admin))
                .raise_for_status()
                .json()
            )
            assert bad_item["requests"][0]["status"] == 200
            assert bad_item["requests"][0]["outcome"] == "accepted"
            assert bad_item["end_reason"] == "upstream_error"
            assert bad_item["state"] == "pending_reconcile"
            assert bad_item["attempts"][0]["result"] == "流中断"
            assert good_item["end_reason"] == "completed"
            assert good_item["state"] == "settled"
            print(
                f"[查失败记录 {bad_rid}] "
                f"inbound={bad_item['requests'][0]['outcome']}/"
                f"{bad_item['requests'][0]['status']} "
                f"attempt={bad_item['attempts'][0]['model']}:"
                f"{bad_item['attempts'][0]['result']} "
                f"end_reason={bad_item['end_reason']} state={bad_item['state']}"
            )

            # 验证收尾日志里的 request_id 各自独立，不串号。
            finished = [
                e for e in capture.entries if e.get("event") == "request_finished"
            ]
            by_id = {e["request_id"]: e for e in finished}
            assert by_id[good_rid]["end_reason"] == "completed"
            assert by_id[bad_rid]["end_reason"] == "upstream_error"
            for entry in finished:
                print(
                    f"[收尾日志] event={entry['event']} "
                    f"request_id={entry['request_id']} "
                    f"end_reason={entry['end_reason']} state={entry['state']}"
                )

            # 对照 3.2 的拼错字段 422：入口有编号和入站记录，但无业务编号和收尾日志。
            typo = dict(good_body, temprature=0.2)
            rejected = await user.post(PATH, json=typo, headers=headers())
            rejected_rid = rejected.headers["X-Request-ID"]
            assert (
                rejected.status_code == 422 and "X-Operation-ID" not in rejected.headers
            )
            rejected_entry = (
                (await user.get("/lab/record/" + rejected_rid, headers=admin))
                .raise_for_status()
                .json()["inbound"]
            )
            assert rejected_entry["status"] == 422
            assert rejected_entry["outcome"] == "rejected"
            assert rejected_entry["rid"] == ""
            assert rejected_rid not in {e.get("request_id") for e in capture.entries}
            print(
                f"[入口 422] X-Request-ID={rejected_rid} "
                f"has_operation_id={('X-Operation-ID' in rejected.headers)} "
                f"inbound_outcome={rejected_entry['outcome']} "
                f"inbound_rid={rejected_entry['rid']!r}"
            )

    asyncio.run(check())


# 用内存传输替身强证明：带手机号或测试密钥的请求在出站前就被 422 拦下，模型一次没收到。
@isolated
def test_sensitive_interception(monkeypatch: pytest.MonkeyPatch) -> None:
    from demo import serve
    from hub.api import application
    from hub.knowledge import seed
    from hub.routing import Router

    token = uuid4().hex
    monkeypatch.setenv("HUB_ADMIN_TOKEN", token)
    outbound: list[str] = []
    phone_sample = "13800138000"
    secret_sample = "sk-test-1234567890"

    # 内存替身拦截所有发向模型的请求，记录到达次数并断言不含敏感原文。
    def upstream_double(request: httpx.Request) -> httpx.Response:
        raw = request.content.decode("utf-8")
        assert phone_sample not in raw and secret_sample not in raw
        outbound.append(str(request.url))
        return httpx.Response(
            200,
            text=(
                'data: {"choices":[{"delta":{"content":"收到，"}}]}\n\n'
                'data: {"choices":[{"delta":{"content":"请核对设备编号。"}}]}\n\n'
                'data: {"choices":[],"usage":{"prompt_tokens":10,'
                '"completion_tokens":8,"total_tokens":18}}\n\n'
                "data: [DONE]\n\n"
            ),
        )

    async def check() -> None:
        async with stores() as db:
            await db.setup()
            await seed(db)
            async with (
                httpx.AsyncClient(
                    base_url="http://mock.local",
                    transport=httpx.MockTransport(upstream_double),
                ) as transport,
                serve(application(db, Router(transport))) as url,
                httpx.AsyncClient(
                    base_url=url, trust_env=False, headers={"X-Console": token}
                ) as user,
            ):

                async def send_msg(label: str, text: str) -> httpx.Response:
                    body = ask(stream=True)
                    body["messages"] = [dict(role="user", content=text)]
                    before = len(outbound)
                    resp = await user.post(PATH, json=body, headers=headers("support"))
                    rid = resp.headers["X-Request-ID"]
                    print(
                        f"\n[{label}] HTTP={resp.status_code} "
                        f"X-Request-ID={rid} "
                        f"X-Operation-ID={resp.headers.get('X-Operation-ID', '无')} "
                        f"模型收件增量={len(outbound) - before}"
                    )
                    return resp

                # 1. 含虚构手机号：prepare() 在预留和调模型之前直接返回 422。
                r_phone = await send_msg(
                    "含手机号",
                    f"客户留了手机号 {phone_sample}，说机器报 E17，帮我回复。",
                )
                assert r_phone.status_code == 422
                assert r_phone.json()["detail"] == "请先去掉手机号码或密钥"
                assert "X-Operation-ID" not in r_phone.headers
                assert len(outbound) == 0
                rec_phone = await user.get(
                    "/lab/record/" + r_phone.headers["X-Request-ID"]
                )
                assert rec_phone.status_code == 200
                assert (
                    phone_sample not in rec_phone.text
                    and "demo-support" not in rec_phone.text
                )
                inbound_phone = rec_phone.json()["inbound"]
                assert inbound_phone["status"] == 422
                assert inbound_phone["outcome"] == "rejected"
                assert inbound_phone["reason"] == "请先去掉手机号码或密钥"
                assert inbound_phone["rid"] == ""

                # 2. 含测试密钥：同样被拦截在网关内，模型 0 次收件，记录不含密钥原文。
                r_key = await send_msg(
                    "含测试密钥",
                    f"排查日志发现测试密钥 {secret_sample}，帮我看下怎么处理。",
                )
                assert r_key.status_code == 422
                assert "X-Operation-ID" not in r_key.headers
                assert len(outbound) == 0
                rec_key = await user.get("/lab/record/" + r_key.headers["X-Request-ID"])
                assert rec_key.status_code == 200
                assert (
                    secret_sample not in rec_key.text
                    and "demo-support" not in rec_key.text
                )
                assert rec_key.json()["inbound"]["outcome"] == "rejected"

                # 3. 去掉敏感字段后复验：正常通过校验并向模型替身发出 1 次请求。
                r_ok = await send_msg(
                    "去掉敏感字段", "客户反馈机器报 E17，帮我写两句回复。"
                )
                assert r_ok.status_code == 200 and "data: [DONE]" in r_ok.text
                assert "X-Operation-ID" in r_ok.headers
                assert len(outbound) == 1

    asyncio.run(check())
