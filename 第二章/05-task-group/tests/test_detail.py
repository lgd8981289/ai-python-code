"""LLM_MODE=mock。断言任务、上游记录和返回值，不把某次运行的毫秒数写死。"""

import asyncio

import pytest

from demo import NORMAL, Result, run
from local_servers import DATA
from probe import available
from trace_log import Trace


# 同一请求的日志按时间排序。只比较有先后约束的事件。
def events(trace: Trace) -> list[str]:
    return [message for _, message in trace.events]


# 检查返回前保存的状态，防止脚本退出时自动清理掩盖遗漏。
def check_finished(trace: Trace) -> None:
    assert trace.pending == []
    assert trace.unclosed == []
    assert not any(line.startswith("脚本补做取消") for line in events(trace))
    assert all(task.done() for task in trace.tasks.values())
    assert all(response.is_closed for response in trace.opened.values())


# 解除暂停后仍用原来的客户端查同一个商品，核对三项都能拿到。
def check_retry(result: Result) -> None:
    assert result.retry is not None
    check_finished(result.retry)
    assert set(result.retry.opened) == set(DATA)
    assert "客户端收到 200" in events(result.retry)


# 只改变等待方式。三项输入和返回结果相同，库存和评价不再等商品先返回。
def test_serial_and_parallel() -> None:
    serial = asyncio.run(run("serial"))
    parallel = asyncio.run(run("parallel"))
    for result in (serial, parallel):
        assert result.status == 200 and result.body == NORMAL
        assert sorted(result.received) == sorted((n, 1001) for n in DATA)
        assert result.free == 3
        check_finished(result.traces["A"])
    before, after = events(serial.traces["A"]), events(parallel.traces["A"])
    assert before.index("拿到商品") < before.index("开始查库存")
    assert before.index("拿到库存") < before.index("开始查评价")
    assert after.index("开始查评价") < after.index("拿到商品")
    assert serial.peak == 1 and parallel.peak == 3


# 评价超时只影响评价栏。两种并发方式都能得到商品和库存。
@pytest.mark.parametrize("mode", ["reviews", "group-reviews"])
def test_optional_reviews(mode: str) -> None:
    result = asyncio.run(run(mode))
    trace = result.traces["A"]
    assert result.status == 200
    assert result.body == {**NORMAL, "reviews": None}
    assert "评价超时，返回 None" in events(trace)
    assert trace.tasks["评价"].result() is None
    assert result.free == 3
    check_finished(trace)
    check_retry(result)


# 上游明确返回空列表或零库存，页面要原样展示，不能当成超时。
def test_empty_reviews_and_zero_stock(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setitem(DATA, "评价", [])
    monkeypatch.setitem(DATA, "库存", 0)
    result = asyncio.run(run("parallel"))
    assert result.status == 200
    assert result.body == {**NORMAL, "reviews": [], "stock": 0}


# 故障版把商品超时传给路由，但库存和评价还在等待。先取证再清理。
def test_gather_leaves_two_tasks() -> None:
    result = asyncio.run(run("gather"))
    trace = result.traces["A"]
    log = events(trace)
    assert result.status == 504 and result.body == {"detail": "商品信息查询超时"}
    assert isinstance(trace.tasks["商品"].exception(), TimeoutError)
    assert set(trace.pending) == set(trace.unclosed) == {"库存", "评价"}
    assert result.free == 1
    for name in ("库存", "评价"):
        cleanup = log.index(f"脚本补做取消  {name}")
        assert log.index("客户端收到 504") < cleanup
        assert cleanup < log.index(f"{name}查询收到 CancelledError")
    check_retry(result)


# 同一个商品超时，任务组等另两个查询退出，响应和名额都在返回前释放。
def test_group_waits_for_cleanup() -> None:
    result = asyncio.run(run("group"))
    trace = result.traces["A"]
    log = events(trace)
    assert result.status == 504 and result.body == {"detail": "商品信息查询超时"}
    assert isinstance(trace.tasks["商品"].exception(), TimeoutError)
    assert set(trace.opened) == set(DATA)
    assert "评价超时，返回 None" not in log
    for name in ("库存", "评价"):
        assert trace.tasks[name].cancelled()
        cancelled = log.index(f"{name}查询收到 CancelledError")
        assert log.index("商品查询收到 CancelledError") < cancelled
        assert cancelled < log.index("详情接口准备返回")
    assert result.free == 3
    check_finished(trace)
    check_retry(result)


# 同一整页期限既管已发出的请求，也管排队中的任务。上游记录区分两种情况。
@pytest.mark.parametrize("mode", ["total", "queue"])
def test_page_deadline(mode: str) -> None:
    result = asyncio.run(run(mode))
    trace = result.traces["A"]
    assert result.status == 504 and result.body == {"detail": "整页查询超时"}
    assert set(trace.tasks) == set(DATA)
    assert all(task.cancelled() for task in trace.tasks.values())
    if mode == "queue":
        assert trace.opened == {} and result.received == []
    else:
        assert set(trace.opened) == set(DATA) and len(result.received) == 3
    assert result.free == 3
    check_finished(trace)
    check_retry(result)


# 三个页面一共发出九次查询。共享名额限制同时在处理的数量，查询总数不变。
def test_shared_limit() -> None:
    local = asyncio.run(run("local"))
    shared = asyncio.run(run("shared"))
    assert len(local.received) == len(shared.received) == 9
    assert local.peak > 3 and shared.peak == 3
    assert shared.free == 3
    for result in (local, shared):
        assert len(result.traces) == 3
        for trace in result.traces.values():
            check_finished(trace)
            assert "客户端收到 200" in events(trace)


# 复查本身不能改变名额。借走一个时只剩两个，还回去后仍然是三个。
def test_probe_restores_capacity() -> None:
    async def check() -> None:
        slots = asyncio.Semaphore(3)
        async with slots:
            assert await available(slots) == 2
            assert await available(slots) == 2
        assert await available(slots) == 3

    asyncio.run(check())
