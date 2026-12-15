"""第 1 章（1.2）单元测试：验证 Protocol 多模型切换、None/0 区分与统一限流异常。"""

import pytest

from multi_model_protocol.providers import (
    DeepSeekProvider,
    GLMProvider,
    MiniMaxProvider,
    ProviderRateLimitError,
    ask_and_summarize,
)


# pytest 会自动收集所有 test_ 开头的函数：验证三家适配器不用写继承也能直接切换
def test_switch_three_providers_without_inheritance() -> None:
    # 实例化不需要写 new
    deepseek = DeepSeekProvider()
    glm = GLMProvider()
    minimax = MiniMaxProvider()

    # assert A in B 用来断言子串 A 出现在返回文本 B 里
    assert "实耗 200 tokens" in ask_and_summarize(deepseek, "hello")
    assert "实耗 180 tokens" in ask_and_summarize(glm, "hello")
    assert "实耗 155 tokens" in ask_and_summarize(minimax, "hello")


# 验证真实消耗 0 Token 与上游漏报用量 None 能严格区分，不会混为一谈
def test_usage_zero_vs_none() -> None:
    deepseek = DeepSeekProvider()
    minimax = MiniMaxProvider()

    zero_result = deepseek.chat("ping")
    assert zero_result.usage.total_tokens == 0
    assert "实耗 0 tokens" in ask_and_summarize(deepseek, "ping")

    missing_result = minimax.chat("no_usage")
    # 判空与判断布尔真假推荐用 is None / is True
    assert missing_result.usage.total_tokens is None
    assert "用量未知(待核对)" in ask_and_summarize(minimax, "no_usage")


# 验证三家私有格式的限流错误都会被收拢成可重试的 ProviderRateLimitError
def test_unified_rate_limit_error() -> None:
    for provider in [DeepSeekProvider(), GLMProvider(), MiniMaxProvider()]:
        # pytest.raises 预期代码块内必须抛出指定异常，并把包装对象赋给 exc_info
        with pytest.raises(ProviderRateLimitError) as exc_info:
            ask_and_summarize(provider, "trigger_429")
        # 真实异常实例挂在 exc_info.value 上，才能继续读取 retryable 属性
        assert exc_info.value.retryable is True
