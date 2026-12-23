"""真实 TCP 请求，只验证事件顺序和业务结果，不固定延迟或线程编号。"""

import logging

import pytest

from app import Mode
from demo import run
from local_servers import Upstream
from trace_log import Trace


# 把模拟服务的延迟缩短。两次请求依然由对应上游的收件事件来触发。
def replay(mode: Mode, debug: bool = True) -> Trace:
    return run(mode, debug=debug, upstream=Upstream(0.5, 0.5), offset=0.05)


# 这组输入刻意让模型也要等。即使乙先拿到 pong，订单阶段仍然可能卡住。
def test_before_blocks_only_the_first_probe(caplog: pytest.LogCaptureFixture) -> None:
    with caplog.at_level(logging.WARNING, logger="asyncio"):
        trace = replay("before")
    steps = list(trace.marks)
    assert steps.index("first.send") < steps.index("order.end")
    assert steps.index("model.start") < steps.index("first.enter")
    assert steps.index("first.done") < steps.index("model.end")
    assert steps.index("second.done") < steps.index("model.end")
    assert trace.marks["sdk.start"].thread == trace.marks["order.start"].thread
    # asyncio 指向的是聊天任务。进一步用同一时段的调用栈找业务方法。
    assert any("chat-A1024" in msg and "took" in msg for msg in caplog.messages)
    assert any("return order_sdk.get_order(order_id)" in row for row in trace.stack)


# 两种修法都要在订单返回前处理第一条 ping，而且后台要给甲返回相同的内容。
@pytest.mark.parametrize("mode", ["thread", "async"])
def test_both_fixes_allow_ping(mode: Mode) -> None:
    trace = replay(mode)
    steps = list(trace.marks)
    assert steps.index("first.send") < steps.index("first.enter")
    assert steps.index("first.done") < steps.index("order.sending")
    assert steps.index("second.send") < steps.index("second.enter")
    assert steps.index("second.done") < steps.index("model.sending")
    assert steps.index("model.end") < steps.index("chat.done")
    loop = trace.marks["order.start"]
    for key in ("first.enter", "second.enter", "model.end"):
        assert trace.marks[key].pid == loop.pid
        assert trace.marks[key].thread == loop.thread
    if mode == "thread":
        assert trace.marks["sdk.start"].thread != loop.thread
    else:
        assert "sdk.start" not in trace.marks


# 关闭调试也能复现，排除日志或调用栈采样本身导致顺序变化。
def test_before_without_debug() -> None:
    trace = replay("before", debug=False)
    steps = list(trace.marks)
    assert steps.index("order.end") < steps.index("first.enter")
    assert steps.index("first.done") < steps.index("chat.done")
    assert trace.stack == []
