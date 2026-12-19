"""公开验收条件。用 uv run pytest -v challenges 单独执行。"""

from contextlib import suppress

import pytest

from challenges.submission import ChatService, parse_usage
from pr_review.models import CallLog, Metadata, Request, TokenUsage
from pr_review.providers import (
    FAIL,
    INVOICE,
    SHIPPING,
    DeepSeekMock,
    GLMMock,
    UpstreamError,
    reported,
)

EXPECTED = "打开订单详情，点击申请开票，填写发票抬头。"


# 首段之后失败，调用方应收到异常。后台要能查到这次慢请求。
def test_failed_call() -> None:
    service = ChatService()
    # 1800 毫秒是预设的模拟耗时，同一条请求同时满足读取失败和慢请求两个条件。
    request = Request(1, "甲公司", FAIL, elapsed_ms=1800)
    with pytest.raises(UpstreamError, match="首段后读取失败"):
        service.chat(DeepSeekMock(parse_usage, {}), request)
    assert service.pool.active_count == 0
    assert service.pool.total_acquired == service.pool.total_released == 1
    assert service.slow_logs.recent() == [CallLog(1, "甲公司", 1800, "UpstreamError")]


# 甲的调用结束后，乙换一家供应商提问。单独验收乙的结果。
def test_next_tenant() -> None:
    service = ChatService()
    # suppress 让测试在遇到指定异常时继续往下走。甲的异常由 test_failed_call 验收。
    with suppress(UpstreamError):
        service.chat(DeepSeekMock(parse_usage, {}), Request(1, "甲公司", FAIL))
    assert service.pool.active_count == 0
    result = service.chat(GLMMock(), Request(2, "乙公司", INVOICE))
    assert result.provider == "glm-mock"
    assert result.usage.total_tokens == 12
    assert result.reply_text == EXPECTED


# 每行左边是供应商给的原始数据，右边是调用方期望拿到的对象。每行单独跑一次。
@pytest.mark.parametrize(
    ("meta", "expected"),
    [
        ({}, TokenUsage(None, None)),
        (reported(0, 0), TokenUsage(0, 0)),
        (reported(8, 4), TokenUsage(8, 4)),
        ({"usage": {"prompt_tokens": 8}}, TokenUsage(8, None)),
    ],
)
def test_usage(meta: Metadata, expected: TokenUsage) -> None:
    provider = DeepSeekMock(parse_usage, meta)
    result = ChatService().chat(provider, Request(1, "乙公司", INVOICE))
    assert result.reply_text == EXPECTED
    assert result.usage == expected


# 连续三次提前停止，第四次正常读完。
def test_early_stops() -> None:
    service = ChatService()
    provider = DeepSeekMock(parse_usage, reported(8, 4))
    for number in range(1, 4):
        request = Request(number, "甲公司", SHIPPING, stop=True)
        result = service.chat(provider, request)
        # 每一轮结束都要检查，避免只看到最后一次请求的结果。
        assert service.pool.active_count == 0
        assert result.usage == TokenUsage()
        assert result.reply_text == "甲公司的快递单号是 A1024。"
    last = service.chat(provider, Request(4, "乙公司", INVOICE))
    assert last.usage.total_tokens == 12
    assert last.reply_text == EXPECTED
    assert service.pool.total_acquired == service.pool.total_released == 4


# 后台保留最近 100 条超过一秒的请求。
def test_history() -> None:
    service = ChatService()
    for number in range(1, 104):
        service.chat(GLMMock(), Request(number, "乙公司", INVOICE, elapsed_ms=1001))
    # 最后一条刚好 1 秒，用它核对边界值是否影响之前保留的记录。
    service.chat(GLMMock(), Request(104, "乙公司", INVOICE, elapsed_ms=1000))
    assert len(service.slow_logs.entries) == 100
    assert [row.request_id for row in service.slow_logs.recent()] == list(range(4, 104))
