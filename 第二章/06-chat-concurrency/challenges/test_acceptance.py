"""只考排队和名额归还，不需要启动演示页面。"""

import asyncio

import pytest

from challenges.submission import ask


# 模拟一次正常回答。
async def answer() -> str:
    return "你好"


# 只有一个名额。用完后应该恰好还能再借一次。
async def check_one_slot(slots: asyncio.Semaphore) -> None:
    async with asyncio.timeout(0.5), slots:
        assert slots.locked()


# 01 占着唯一名额，02 等到超时也不能去请求模型。03 仍能正常提问。
def test_waiting_too_long() -> None:
    async def check() -> None:
        calls: list[str] = []
        slots = asyncio.Semaphore(1)

        async def late_call() -> str:
            calls.append("02")
            return "迟到的回答"

        async with asyncio.timeout(1):
            async with slots:
                with pytest.raises(TimeoutError):
                    await ask(slots, late_call, 0.03)
                assert not calls and slots.locked()
            assert await ask(slots, answer, 0.1) == "你好"
            await check_one_slot(slots)

    asyncio.run(check())


# 已经拿到名额，回答时间可以长于允许排队的时间。
def test_slow_answer_after_admission() -> None:
    async def check() -> None:
        slots = asyncio.Semaphore(1)

        async def slow() -> str:
            await asyncio.sleep(0.06)
            assert slots.locked()
            return "完整回答"

        async with asyncio.timeout(1):
            assert await ask(slots, slow, 0.02) == "完整回答"
            await check_one_slot(slots)

    asyncio.run(check())


# 模型自己报错时，调用方仍然要能看到原来的错误。
def test_upstream_failure() -> None:
    async def check() -> None:
        slots = asyncio.Semaphore(1)

        async def fail() -> str:
            raise ValueError("回答格式错误")

        async with asyncio.timeout(1):
            with pytest.raises(ValueError, match="回答格式错误"):
                await ask(slots, fail, 0.1)
            await check_one_slot(slots)

    asyncio.run(check())


# 模型已经收到提问，随后调用方取消了任务。
def test_cancel_in_flight() -> None:
    async def check() -> None:
        slots = asyncio.Semaphore(1)
        started = asyncio.Event()

        async def hold() -> str:
            started.set()
            await asyncio.Event().wait()
            return "不会读到这里"

        async with asyncio.timeout(1):
            task = asyncio.create_task(ask(slots, hold, 0.1))
            try:
                await asyncio.wait_for(started.wait(), 0.5)
            finally:
                task.cancel()
                with pytest.raises(asyncio.CancelledError):
                    await task
            await check_one_slot(slots)

    asyncio.run(check())
