"""LLM_MODE=mock。比较事件顺序和资源状态，避免把机器速度写进断言。"""

import asyncio

import pytest

from app import answer
from demo import Result, run
from probe import check_slots
from trace_log import Trace


# 计时读数受系统调度影响。用日志记录的先后关系判断谁先完成。
def events(trace: Trace) -> list[str]:
    return [message for _, message in trace.events]


# 客户端已经拿到正确的换货答复，还要检查原池复查的两份响应。
def check_recovery(result: Result) -> None:
    assert result.checks[:4] == ["1 进入", "2 进入", "1 退出", "3 进入"]
    assert result.retry.closed == {"订单": True, "库存": True}
    assert all(result.retry.done)
    assert "订单读到 蓝衬衫 M 码，已签收，可换码" in events(result.retry)
    assert "库存读到 蓝衬衫 L 码，有货" in events(result.retry)


# 两项查询都成功。看库存开始的时点，再用上游同时处理数交叉验证。
def test_serial_and_parallel() -> None:
    serial = asyncio.run(run("serial"))
    parallel = asyncio.run(run("parallel"))
    shirt = "订单读到 蓝衬衫 M 码，已签收，可换码"
    first = events(serial.traces["A"])
    second = events(parallel.traces["A"])
    assert first.index(shirt) < first.index("开始查库存")
    assert second.index("开始查库存") < second.index(shirt)
    assert serial.peak == 1 and parallel.peak == 2
    assert parallel.traces["A"].done == [True, True]
    check_recovery(serial)
    check_recovery(parallel)


# 查询成功也不代表一定可以换码，缺货或订单条件不符都不能承诺换货。
def test_exchange_conditions() -> None:
    assert answer("蓝衬衫 M 码，已签收，可换码", "缺货") == "暂时无法确认 L 码有货。"
    assert answer("已过期", "蓝衬衫 L 码，有货") == "这件商品不符合换码条件。"


# 反例。路由准备返回和客户端收到失败后各检查一次，最后才轮到脚本补救。
def test_gather_leaves_order_running() -> None:
    result = asyncio.run(run("gather"))
    trace = result.traces["A"]
    log = events(trace)
    assert log.index("订单读到 白袜，已签收") < log.index("库存查询抛出 TimeoutError")
    assert trace.done == [False, True]
    assert trace.closed == {"订单": False, "库存": True}
    received = log.index("客户端收到 504")
    assert log[received + 1 : received + 3] == [
        "订单任务已结束=False",
        "订单响应已关闭=False",
    ]
    cleanup = log.index("脚本补做 cancel() 并等待任务退出")
    assert received < cleanup < log.index("等下一行时收到 CancelledError")
    assert trace.tasks[0].cancelled() and trace.opened["订单"].is_closed
    check_recovery(result)


# 单项超时。任务组必须等订单取消结束，才能把库存异常交给外层处理。
def test_group_waits_for_order() -> None:
    result = asyncio.run(run("group"))
    trace = result.traces["A"]
    log = events(trace)
    failure = log.index("库存查询抛出 TimeoutError")
    cancelled = log.index("等下一行时收到 CancelledError")
    caught = log.index("退出任务组，捕获 ExceptionGroup 中的超时")
    assert log.index("订单读到 白袜，已签收") < failure < cancelled < caught
    assert caught < log.index("/chat 准备返回") < log.index("客户端收到 504")
    assert trace.done == [True, True]
    assert trace.closed == {"订单": True, "库存": True}
    assert trace.tasks[0].cancelled()
    assert isinstance(trace.tasks[1].exception(), TimeoutError)
    assert "脚本补做 cancel() 并等待任务退出" not in log
    check_recovery(result)


# 每笔咨询都能独占两个名额时，总数可以超过两个。共用时总数要受限。
def test_per_request_and_shared_limits() -> None:
    local = asyncio.run(run("local"))
    shared = asyncio.run(run("shared"))
    assert len(local.received) == len(shared.received) == 6
    assert local.peak > 2
    assert shared.peak == 2
    for trace in [*local.traces.values(), *shared.traces.values()]:
        assert trace.done == [True, True]
        assert trace.closed == {"订单": True, "库存": True}
    check_recovery(shared)


# 总预算先耗尽。谁先处理取消没有规定，二者必须都在外层捕获超时前退出。
def test_total_timeout_cancels_both() -> None:
    result = asyncio.run(run("total"))
    trace = result.traces["A"]
    log = events(trace)
    assert log.index("库存查询收到 CancelledError") < log.index("整轮查询超时")
    assert log.index("等下一行时收到 CancelledError") < log.index("整轮查询超时")
    assert "库存查询抛出 TimeoutError" not in log
    assert trace.done == [True, True]
    assert all(task.cancelled() for task in trace.tasks)
    assert trace.closed == {"订单": True, "库存": True}
    check_recovery(result)


# 两个名额一直被脚本占着。新任务只申请过许可，连订单和库存请求都没发。
def test_queue_is_inside_budget() -> None:
    result = asyncio.run(run("queue"))
    trace = result.traces["A"]
    log = events(trace)
    assert log.index("订单申请许可") < log.index("整轮查询超时")
    assert log.index("库存申请许可") < log.index("整轮查询超时")
    assert "开始查订单" not in log and "开始查库存" not in log
    assert result.received == [] and trace.closed == {}
    assert trace.done == [True, True]
    assert all(task.cancelled() for task in trace.tasks)
    check_recovery(result)


# 反过来检验探针。故意只给一个名额或给三个，不能误报验收通过。
@pytest.mark.parametrize(("count", "reason"), [(1, "没还齐"), (3, "多还")])
def test_probe_detects_wrong_capacity(count: int, reason: str) -> None:
    with pytest.raises(ExceptionGroup) as error:
        asyncio.run(check_slots(asyncio.Semaphore(count)))
    assert len(error.value.exceptions) == 1
    assert isinstance(error.value.exceptions[0], AssertionError)
    assert reason in str(error.value.exceptions[0])
