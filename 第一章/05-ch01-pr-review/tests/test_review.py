"""候选版和修复版使用完全相同的输入与断言。"""

import pytest

from pr_review import candidate, fixed
from pr_review.models import Request, TokenUsage, UsageParser
from pr_review.providers import (
    FAIL,
    INVOICE,
    SHIPPING,
    DeepSeekMock,
    GLMMock,
    UpstreamError,
    reported,
)

# conftest.py 根据 --impl 选择其中一个服务。测试函数通过同一套参数调用两个版本。
type Service = candidate.ChatService | fixed.ChatService
# 直接写出乙应该看到的整段回答，避免用待审查的拼接代码来生成预期结果。
EXPECTED = "打开订单详情，点击申请开票，填写发票抬头。"


# 原本只有这条测试。供应商省略 usage 之后，用户依然能拿到完整回答。
def test_one_reply(service: Service, parse_usage: UsageParser) -> None:
    # 空字典模拟上游省略 usage。这条旧测试只检查文字和连接，没有核对用量。
    provider = DeepSeekMock(parse_usage, {})
    result = service.chat(provider, Request(1, "乙公司", INVOICE))
    assert result.reply_text == EXPECTED
    assert service.pool.active_count == 0


# 同一进程，两个租户，两家供应商。上一次看到的文字不能出现在下一次。
def test_second_reply(service: Service, parse_usage: UsageParser) -> None:
    provider = DeepSeekMock(parse_usage, {})
    # 先让甲拿到第一段就停。等 chat() 返回，再检查单号和连接占用。
    first = service.chat(provider, Request(1, "甲公司", SHIPPING, stop=True))
    assert first.reply_text == "甲公司的快递单号是 A1024。"
    assert service.pool.active_count == 0
    # 沿用甲刚才的 service，换成乙用 GLM 问开票。两次请求没有重叠。
    second = service.chat(GLMMock(), Request(2, "乙公司", INVOICE))
    # GLMMock 预设输入 8、输出 4。供应商和总量都对，还得再检查整段回答。
    assert second.provider == "glm-mock"
    assert second.usage.total_tokens == 12
    assert second.reply_text == EXPECTED


# 和 test_one_reply 相比，乙仍用 DeepSeek 问开票，只在前面多了一次查快递。
def test_after_complete_reply(service: Service, parse_usage: UsageParser) -> None:
    provider = DeepSeekMock(parse_usage, {})
    # 省略 stop，让甲读完三段，看看正常结束时能否复现。
    service.chat(provider, Request(1, "甲公司", SHIPPING))
    second = service.chat(provider, Request(2, "乙公司", INVOICE))
    assert second.reply_text == EXPECTED


# 缺失与零都能满足类型检查，业务要求却不同。
def test_missing_usage(service: Service, parse_usage: UsageParser) -> None:
    result = service.chat(DeepSeekMock(parse_usage, {}), Request(1, "乙公司", INVOICE))
    # 仅检查总量还不够。任意一项缺失都会让总量变成 None，这里要核对两项。
    assert result.usage.total_tokens is None
    assert result.usage == TokenUsage(None, None)


# parametrize 让下面的函数跑两遍。每组数字按顺序传给 prompt 和 completion。
@pytest.mark.parametrize(("prompt", "completion"), [(0, 0), (8, 4)])
def test_reported_usage(
    service: Service, parse_usage: UsageParser, prompt: int, completion: int
) -> None:
    provider = DeepSeekMock(parse_usage, reported(prompt, completion))
    result = service.chat(provider, Request(1, "乙公司", INVOICE))
    # 0 要原样保留。8 和 4 就算填反了总和也一样，所以先按字段比较两个对象。
    assert result.usage == TokenUsage(prompt, completion)
    assert result.usage.total_tokens == prompt + completion


# 上游末段只给了输入量，不能据此推算总量。
def test_partial_usage(parse_usage: UsageParser) -> None:
    # 这里只检查一个字段缺失时的解析结果，直接传末段数据即可。
    usage = parse_usage({"usage": {"prompt_tokens": 8}})
    assert usage == TokenUsage(8, None)
    assert usage.total_tokens is None


# 三次早停后再读到第四次的末段。用量字段随末段返回。
def test_pool_after_stops(service: Service, parse_usage: UsageParser) -> None:
    provider = DeepSeekMock(parse_usage, reported(8, 4))
    pool = service.pool
    for number in range(1, 4):
        result = service.chat(provider, Request(number, "甲公司", SHIPPING, stop=True))
        # 虽然模型准备了用量，前三次都在第一段停止，调用方还拿不到它。
        assert result.usage.total_tokens is None
        assert pool.active_count == 0
        # 连续比较要求借出次数、归还次数和当前请求编号三个数都相等。
        assert pool.total_acquired == pool.total_released == number
    # 第 4 次仍要能从同一个池子借到名额，读完末段后应能拿到用量。
    fourth = service.chat(provider, Request(4, "乙公司", INVOICE))
    assert fourth.usage.total_tokens == 12
    assert pool.total_acquired == pool.total_released == 4
    assert pool.active_count == 0


# 抛出原异常，连接归还。失败的慢请求只留异常类型。
def test_read_error(service: Service, parse_usage: UsageParser) -> None:
    provider = DeepSeekMock(parse_usage, {})
    # raises 要求下面的调用抛出指定异常，match 还会核对异常消息。
    with pytest.raises(UpstreamError, match="首段后读取失败"):
        service.chat(provider, Request(1, "甲公司", FAIL, elapsed_ms=1500))
    assert service.pool.active_count == 0
    assert service.pool.total_acquired == service.pool.total_released == 1
    # 模拟耗时超过 1 秒。即使读取失败，后台也应有这次请求的记录。
    log = service.slow_logs.recent()[0]
    assert (log.request_id, log.tenant, log.error) == (1, "甲公司", "UpstreamError")


# 同一服务继续接待下一位用户时，失败前读到的片段也不能留下。
def test_reply_after_error(service: Service, parse_usage: UsageParser) -> None:
    with pytest.raises(UpstreamError):
        service.chat(DeepSeekMock(parse_usage, {}), Request(1, "甲公司", FAIL))
    # 预期异常已由 pytest 接住。接着让乙提问，检查甲失败前的文字有没有混进来。
    result = service.chat(GLMMock(), Request(2, "乙公司", INVOICE))
    assert result.reply_text == EXPECTED


# 1000 毫秒恰好不算慢请求。追加 3 条后，旧记录的最后 97 条还在。
def test_recent_requests(service: Service) -> None:
    provider = GLMMock()
    history = service.slow_logs
    # 先用 1000 毫秒测边界，后面全部用 1001 毫秒，保证刚好超过阈值。
    service.chat(provider, Request(0, "乙公司", INVOICE, elapsed_ms=1000))
    assert history.recent() == []
    for number in range(1, 104):
        service.chat(provider, Request(number, "乙公司", INVOICE, elapsed_ms=1001))
        if number == 100:
            # 列表推导式按顺序取出编号。此时队列刚满，编号应该从 1 排到 100。
            assert [row.request_id for row in history.recent()] == list(range(1, 101))
    # 再加 3 条，分别核对内部存了多少条、对外返回的是哪 100 条。
    assert len(history.entries) == 100
    assert [row.request_id for row in history.recent()] == list(range(4, 104))
