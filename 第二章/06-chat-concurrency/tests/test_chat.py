"""通过真实的本机 HTTP 接口检查三轮实验。缩短等待，保留事件顺序。"""

import asyncio

import httpx
import pytest

from demo import experiment
from records import ChatRound, Turn


# 结束后再同时借 3 个名额。漏还一个就会等到超时，多还也会被发现。
async def check_slots(slots: asyncio.Semaphore) -> None:
    async with asyncio.timeout(1), slots, slots, slots:
        assert slots.locked()


# 实际启动两台本地服务。每个测试独立运行，使用操作系统分配的端口。
async def play(number: int) -> ChatRound:
    async with experiment(delay=0.25, call_timeout=0.4) as runner:
        run = runner.start(number)
        assert runner.task is not None
        await runner.task
        assert not run.error
        assert len(run.turns) == 10

        # /ping 发出时，第一批提问已经到达模型，尚无人拿到回答。
        assert run.ping_start is not None and run.ping_end is not None
        first = 10 if number == 1 else 3
        for t in run.turns[:first]:
            assert t.received is not None and t.received <= run.ping_start
        for t in run.turns:
            assert t.ended is not None and run.ping_end < t.ended
            assert t.started is not None and t.received is not None
            assert t.headers is not None and t.closed is not None
            assert t.entered <= t.started <= t.received <= t.headers
            assert t.headers <= t.closed <= t.ended
        if run.slots is not None:
            await check_slots(run.slots)
        return run


# 全部 10 个请求都到了模型，再看有没有人已经退出调用。
def test_ten_calls_overlap() -> None:
    run = asyncio.run(play(1))
    assert run.peak() == 10
    assert all(t.status == 200 for t in run.turns)


# 第一批结束之前，另外 7 人已经进入 /chat，尚未开始调用模型。
def test_seven_are_waiting_before_httpx() -> None:
    run = asyncio.run(play(2))
    assert run.peak() == 3
    assert all(t.status == 200 for t in run.turns)
    first_end = min(t.ended for t in run.turns if t.ended is not None)
    for t in run.turns[3:]:
        assert t.started is not None
        assert t.entered < first_end <= t.started


# 01 没有读到完整回答。04 和 05 仍在等待时，06 应该已经能发出请求。
def test_timeout_returns_slot_to_sixth_user() -> None:
    run = asyncio.run(play(3))
    one, _, _, four, five, six = run.turns[:6]
    assert run.peak() == 3
    assert one.status == 504 and one.reason == "模型调用超时"
    assert all(t.status == 200 for t in run.turns[1:])
    assert one.closed is not None and one.ended is not None
    assert six.started is not None and six.received is not None
    assert one.closed <= one.ended <= six.started
    for t in (four, five):
        assert t.started is not None and t.ended is not None
        assert t.started < one.closed <= six.received < t.ended


# 把 3 个名额全借走。即使一次模型请求都没发，总期限也应该生效。
def test_total_timeout_includes_waiting() -> None:
    async def check() -> None:
        async with experiment(total_timeout=0.05) as runner:
            run = ChatRound(2)
            runner.service.current = run
            assert run.slots is not None
            params = {"batch": str(run.origin), "message": "你好"}
            async with httpx.AsyncClient(
                base_url=runner.base_url, trust_env=False
            ) as user:
                async with run.slots, run.slots, run.slots:
                    response = await user.post("/chat", params=params)
                    assert response.status_code == 504
                    assert response.json()["detail"] == "请求总超时"
                    assert run.turns[0].started is None
                    assert run.turns[0].received is None
                    assert run.slots.locked()
                await check_slots(run.slots)

    asyncio.run(check())


# 从网页使用的接口启动，再模拟另一个标签页同时点「运行本轮」。
def test_page_cannot_mix_two_runs() -> None:
    async def check() -> None:
        async with (
            experiment(delay=0.15) as runner,
            httpx.AsyncClient(base_url=runner.base_url, trust_env=False) as user,
        ):
            assert (await user.get("/")).status_code == 200
            assert (await user.post("/runs/4")).status_code == 404
            assert (await user.post("/runs/1")).status_code == 200
            assert (await user.post("/runs/2")).status_code == 409
            assert runner.task is not None
            await runner.task
            state = (await user.get("/state")).json()
            assert state["done"] and state["number"] == 1 and state["peak"] == 10

    asyncio.run(check())


# 主动取消一个已拿到名额的任务。取消应继续往外传，同时归还名额。
def test_cancel_closes_response_and_releases_slot() -> None:
    async def check() -> None:
        async with experiment() as runner:
            run = ChatRound(3)
            runner.service.current = run
            assert run.slots is not None

            turn = Turn(1, run.now())
            run.turns.append(turn)
            task = asyncio.create_task(runner.service.ask(run, turn, "你好"))
            async with asyncio.timeout(1):
                while turn.headers is None:
                    await asyncio.sleep(0.005)
            task.cancel()
            with pytest.raises(asyncio.CancelledError):
                await task
            assert turn.closed is not None
            await check_slots(run.slots)

    asyncio.run(check())
