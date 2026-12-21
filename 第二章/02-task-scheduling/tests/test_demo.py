"""只比较这一轮里谁先执行。机器快慢、微秒数相同都不影响判断。"""

import asyncio

import pytest

from demo import main
from timeline import Entry


# 等待条件写错时让测试及时失败。这个超时只防止挂起，不是性能指标。
def run_case(case: str) -> list[Entry]:
    async def run() -> list[Entry]:
        async with asyncio.timeout(3):
            timeline = await main(case)
            return timeline.entries

    return asyncio.run(run())


# 这三轮的订单号和 pong 完全一样，只有一轮测到了等待期间的 ping()。
@pytest.mark.parametrize("case", ["serial", "pending", "ready"])
def test_same_results(case: str) -> None:
    entries = run_case(case)
    assert entries[-1].message == "收到 A1024 和 pong"
    assert entries[0].chat_state == "CORO_CREATED"
    assert entries[-1].chat_state == "CORO_CLOSED"


# 反例一。甲确实停过，但主任务直到甲结束后才调用 ping()。
def test_serial_starts_ping_too_late() -> None:
    entries = run_case("serial")
    steps = [entry.message for entry in entries]
    notice = entries[steps.index("已执行 ready.set()")]
    ping = entries[steps.index("进入 ping()")]
    assert notice.chat_state == "CORO_SUSPENDED"
    assert steps.index("拿到订单 A1024") < steps.index("进入 ping()")
    assert ping.source == "主"
    assert ping.chat_state == "CORO_CLOSED"


# 正例。把乙的第一行放在甲的两行之间，防止回归成两个顺序调用。
def test_ping_during_lookup() -> None:
    entries = run_case("pending")
    steps = [entry.message for entry in entries]
    start = steps.index("开始查订单")
    ping = steps.index("进入 ping()")
    end = steps.index("拿到订单 A1024")
    assert start < ping < end
    assert entries[start].source == "甲"
    assert entries[ping].source == "乙"
    assert entries[ping].chat_state == "CORO_SUSPENDED"


# 同一个 chat() 从暂停到恢复。通知回调执行完 set() 时，甲还没接着跑。
def test_notification_does_not_run_chat_inline() -> None:
    entries = run_case("pending")
    steps = [entry.message for entry in entries]
    notify = steps.index("已执行 ready.set()")
    resume = steps.index("wait() 返回")
    assert steps.index("进入 ping()") < notify < resume
    assert entries[notify].source == "回调"
    assert entries[notify].chat_state == "CORO_SUSPENDED"
    assert entries[resume].chat_state == "CORO_RUNNING"
    assert entries[resume].source == "甲"
    assert steps.count("开始查订单") == 1


# 反例二。乙已经排好，甲也执行了 wait()，但这次等的是已有的结果。
def test_ready_order_returns_without_suspending() -> None:
    entries = run_case("ready")
    steps = [entry.message for entry in entries]
    assert "调用 wait() 前 ready=True" in steps
    assert "已执行 ready.set()" not in steps  # 无需再安排订单返回的回调
    assert steps.index("wait() 返回") < steps.index("拿到订单 A1024")
    assert steps.index("拿到订单 A1024") < steps.index("进入 ping()")
    assert entries[steps.index("进入 ping()")].source == "乙"


# 加上模型等待以后，只看谁先结束就分不清乙到底在哪一段得到了机会。
def test_ping_during_model_wait_only() -> None:
    entries = run_case("mixed")
    steps = [entry.message for entry in entries]
    order = steps.index("拿到订单 A1024")
    model = steps.index("开始等模型")
    ping = steps.index("进入 ping()")
    reply = steps.index("拿到模型回答")
    assert order < model < ping < reply
    assert entries[ping].chat_state == "CORO_SUSPENDED"
    assert entries[-1].message == "收到 A1024 的模拟回答 和 pong"
