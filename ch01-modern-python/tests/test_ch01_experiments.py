"""第 1 章（1.6）综合验收测试：校验全部 7 个核心实验模块的行为与断言。"""

import asyncio
import inspect
import json

import pytest
from pydantic import ValidationError

from ch01.exp01_tooling import calculate_token_cost, find_api_key_prefix
from ch01.exp02_pydantic_v2 import (
    UsageStats,
    format_validation_errors,
    summarize_tokens,
    validate_gateway_json,
)
from ch01.exp03_retry_decorator import (
    UnstableGatewaySimulator,
    retry_with_backoff,
    sample_with_wraps,
    sample_without_wraps,
)
from ch01.exp04_context_generator import (
    GatewayConnection,
    managed_request_scope,
    measure_log_peak_memory,
    merge_log_streams,
)
from ch01.exp05_object_protocol import (
    FallbackLLMProvider,
    MockLLMProvider,
    TokenQuotaChecker,
    dispatch_prompt,
    measure_slots_memory,
)
from ch01.exp06_memory_gc_leak import (
    demonstrate_cycle_collection,
    inspect_refcount_demo,
    profile_cache_leak,
)
from ch01.exp07_gil_benchmark import (
    cpu_heavy_task,
    io_blocking_task,
    run_benchmark_suite,
)


def test_exp01_tooling_validation() -> None:
    """校验基本计费计算与 API Key 前缀解析边界。"""
    assert calculate_token_cost(100, 50) == 200
    assert find_api_key_prefix("aihub_live_12345678") == "aihub_live_1"
    assert find_api_key_prefix("bad_key") is None

    with pytest.raises(ValueError):
        calculate_token_cost(-1, 10)


def test_exp02_pydantic_v2_and_protocol() -> None:
    """校验嵌套入参拦截、字段路径格式化与 Protocol 汇总。"""
    valid_raw = json.dumps(
        {
            "model": " deepseek-chat ",
            "messages": [{"role": "user", "content": "hello"}],
        }
    )
    req = validate_gateway_json(valid_raw)
    assert req.model == "deepseek-chat"

    usage = UsageStats(prompt_tokens=30, completion_tokens=70)
    assert summarize_tokens(usage) == "本次累计消耗 100 tokens"

    bad_raw = json.dumps(
        {
            "model": " ",
            "messages": [{"role": "unknown", "content": ""}],
            "temperature": 5.0,
        }
    )
    with pytest.raises(ValidationError) as exc_info:
        validate_gateway_json(bad_raw)

    errors = format_validation_errors(exc_info.value)
    error_fields = {item["field"] for item in errors}
    assert "model" in error_fields
    assert "temperature" in error_fields


def test_exp03_wraps_and_sync_async_retry() -> None:
    """校验 @wraps 保留元数据，且同步与异步调用均可在重试后恢复。"""
    assert sample_without_wraps.__name__ == "wrapper"
    assert sample_with_wraps.__name__ == "sample_with_wraps"
    assert "model: str" in str(inspect.signature(sample_with_wraps))

    sync_sim = UnstableGatewaySimulator(fail_times=2)
    wrapped_sync = retry_with_backoff(max_attempts=3, base_delay=0.001)(
        sync_sim.call_sync_impl
    )
    assert wrapped_sync("ok") == "sync-ok:ok"
    assert sync_sim.calls == 3

    async_sim = UnstableGatewaySimulator(fail_times=2)
    wrapped_async = retry_with_backoff(max_attempts=3, base_delay=0.001)(
        async_sim.call_async_impl
    )
    assert asyncio.run(wrapped_async("ok")) == "async-ok:ok"
    assert async_sim.calls == 3

    failing_sim = UnstableGatewaySimulator(fail_times=5)
    exhausted = retry_with_backoff(max_attempts=2, base_delay=0.001)(
        failing_sim.call_sync_impl
    )
    with pytest.raises(TimeoutError):
        exhausted("fail")


def test_exp04_context_cleanup_and_generator_memory() -> None:
    """校验异常发生时上下文仍会释放，且生成器峰值内存远小于列表。"""
    conn = GatewayConnection("https://mock.local")
    with pytest.raises(RuntimeError), conn:
        raise RuntimeError("boom")

    assert conn.opened is True
    assert conn.closed is True
    assert conn.saw_exception is True

    trail: list[str] = []
    with pytest.raises(ValueError), managed_request_scope("req_9", trail):
        raise ValueError("bad")
    assert trail == ["enter:req_9", "exit:req_9"]

    assert list(merge_log_streams(["1", "2"], ["3"])) == ["1", "2", "3"]

    list_peak, gen_peak = measure_log_peak_memory(20_000)
    assert list_peak > gen_peak * 10


def test_exp05_slots_memory_and_protocol() -> None:
    """校验 __call__、slots 内存优势与不继承基类的 Protocol 鸭子类型。"""
    checker = TokenQuotaChecker(1000)
    assert checker(500) is True
    assert checker(2000) is False
    assert "1000" in repr(checker)

    assert "mock-primary" in dispatch_prompt(MockLLMProvider(), "hi")
    assert "mock-fallback" in dispatch_prompt(FallbackLLMProvider(), "hi")

    regular_peak, slotted_peak = measure_slots_memory(100_000)
    assert slotted_peak < regular_peak


def test_exp06_refcount_cycle_and_tracemalloc() -> None:
    """校验引用计数、循环引用回收与 tracemalloc 定位缓存泄漏源。"""
    c1, c2 = inspect_refcount_demo()
    assert c2 == c1 + 1

    referrers, collected = demonstrate_cycle_collection()
    assert referrers >= 1
    assert collected >= 2

    report = profile_cache_leak(2_000)
    assert any("exp06_memory_gc_leak.py" in line for line in report)


def test_exp07_gil_benchmark_functions() -> None:
    """校验 GIL 实验子函数结果与 6 组基准输出结构完整。"""
    assert cpu_heavy_task(10) > 0
    assert io_blocking_task(0.005) == 0.005

    rows = run_benchmark_suite(
        cpu_tasks=2,
        cpu_iters=200_000,
        io_tasks=2,
        io_delay=0.05,
    )
    assert len(rows) == 6
    assert all(row.elapsed_sec > 0 for row in rows)
