"""用可重复的业务结果和快照趋势验证修复，不锁定某台机器的内存读数。"""

import gc
import inspect
import tracemalloc
from collections import deque

import pytest

from memory_lab.demo import growth_by_line
from memory_lab.logs import (
    PAGE_SIZE,
    CallLog,
    process_batch,
    read_logs,
    recent_page,
    record_call,
)


# 生成器按需提供新记录，各批次的请求编号不同。
def test_read_logs_is_lazy_and_ordered() -> None:
    rows = read_logs(1, size=10)
    assert inspect.getgeneratorstate(rows) == inspect.GEN_CREATED
    assert next(rows).request_id == 1
    assert [row.request_id for row in rows] == list(range(2, 11))
    assert next(read_logs(2)).request_id == 10_001


# 两组对照改变的是取数方式，不能改变慢请求数。
@pytest.mark.parametrize("load_all", [True, False])
def test_count_does_not_depend_on_loading(load_all: bool) -> None:
    assert process_batch(1, load_all=load_all) == 1000
    assert process_batch(2, load_all=load_all, size=0) == 0


# 从不查询后台，每轮手动回收。列表仍引用着所有慢请求。
def test_history_grows_without_page_reads() -> None:
    slow_logs: list[CallLog] = []
    for batch in range(1, 6):
        process_batch(batch, slow_logs=slow_logs)
        gc.collect()
        assert len(slow_logs) == 1000 * batch
        assert slow_logs[0].request_id == 10


# 第 1 轮和第 5 轮都只展示 100 条，检查切片有没有缩短原列表。
def test_slicing_keeps_the_old_records() -> None:
    slow_logs: list[CallLog] = []
    for batch in range(1, 6):
        assert process_batch(batch, slow_logs=slow_logs) == 1000
        page = recent_page(slow_logs)
        assert len(page) == PAGE_SIZE
        assert len(slow_logs) == 1000 * batch
        assert page[-1].request_id == batch * 10_000


# 逐轮比对全部字段及顺序，防止只保留最早 100 条或取错批次。
def test_fixed_page_matches_original() -> None:
    original: list[CallLog] = []
    fixed: deque[CallLog] = deque(maxlen=PAGE_SIZE)
    for batch in range(1, 6):
        assert process_batch(batch, slow_logs=original) == 1000
        assert process_batch(batch, slow_logs=fixed) == 1000
        assert len(fixed) == PAGE_SIZE
        assert recent_page(fixed) == recent_page(original)
    assert [row.request_id for row in fixed] == list(range(49_010, 50_001, 10))


# 只有 3 条新记录，页面上另外 97 条仍然来自上一批。空批次也不能清空页面。
def test_small_batch_keeps_previous_tail() -> None:
    fixed: deque[CallLog] = deque(maxlen=PAGE_SIZE)
    process_batch(1, slow_logs=fixed)
    before = recent_page(fixed)
    assert process_batch(2, slow_logs=fixed, size=30) == 3
    after = recent_page(fixed)
    assert after[:97] == before[3:]
    assert [log.request_id for log in after[97:]] == [10_010, 10_020, 10_030]
    assert process_batch(3, slow_logs=fixed, size=0) == 0
    assert recent_page(fixed) == after


# 初次打开页面还不到 100 条时，应该有几条就显示几条。
def test_short_history_does_not_pad_the_page() -> None:
    fixed: deque[CallLog] = deque(maxlen=PAGE_SIZE)
    assert recent_page(fixed) == []
    assert process_batch(1, slow_logs=fixed, size=19) == 1
    assert [log.request_id for log in recent_page(fixed)] == [10]


# 关注相同工作量下的净增长差异，不依赖行号、排序、字节数或恰好归零。
def test_bounded_history_reduces_snapshot_growth() -> None:
    original = growth_by_line([])
    fixed = growth_by_line(deque(maxlen=PAGE_SIZE))
    assert sum(s.size_diff for s in original) > sum(s.size_diff for s in fixed)
    assert not tracemalloc.is_tracing()


# 超过 1 秒才算慢请求。正常完成和异常结束的慢调用都要能查到。
def test_threshold_and_error_summary() -> None:
    history: list[CallLog] = []
    assert not record_call(CallLog(1, 1000, "刚好一秒"), history)
    assert record_call(CallLog(2, 1001, "刚超过一秒"), history)
    assert history[0].error is None
    process_batch(1, size=50, slow_logs=history)
    assert [log.request_id for log in history] == [2, 10, 20, 30, 40, 50]
    assert history[-1].error == "TimeoutError"


# 第 101 条慢请求到来，两版给页面的记录相同，只有原版还留着第 1 条。
def test_101st_slow_request_evicts_only_the_oldest() -> None:
    original: list[CallLog] = []
    fixed: deque[CallLog] = deque(maxlen=PAGE_SIZE)
    for request_id in range(1, 102):
        log = CallLog(request_id, 1500, "模拟慢请求")
        record_call(log, original)
        record_call(log, fixed)
    assert len(original) == 101
    assert original[0].request_id == 1
    assert recent_page(original) == recent_page(fixed)
    assert [entry.request_id for entry in fixed] == list(range(2, 102))
