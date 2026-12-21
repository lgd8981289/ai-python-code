"""对照三种写法的执行顺序，不把一次运行的微秒数写进断言。"""

import asyncio

from compare import main


# 复用正文入口，只保留日志的文字部分。
def messages(case: str) -> list[str]:
    return [message for _, message in asyncio.run(main(case))]


# 两个协程都已创建，直接 await 时仍由主任务依次执行。
def test_direct_await() -> None:
    assert messages("direct") == ["准备等 A", "A 开始", "A 结束", "B 开始", "B 结束"]


# 即使最后才 await b，B 也能在 A 等定时器时开始。
def test_independent_tasks() -> None:
    steps = messages("tasks")
    assert steps[:3] == ["准备等 A", "A 开始", "B 开始"]
    assert sorted(steps[3:]) == ["A 结束", "B 结束"]


# 同样创建了两个任务，但读内存不会挂起，A 直接执行到函数末尾。
def test_cache_hit() -> None:
    assert messages("ready") == ["准备等 A", "A 开始", "A 结束", "B 开始", "B 结束"]
