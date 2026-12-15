"""第 1 章（1.2）反例脚本：演示不写继承时，Pyright 依然能静态拦住缺方法的实现类。"""

from multi_model_protocol.providers import ChatResult, TokenUsage, ask_and_summarize


# 反例适配器：故意少实现协议要求的 chat 方法，用来测试 Pyright 能否在运行前拦截
class BrokenProvider:
    """定义了 provider_name，但粗心把必需的 chat 方法误写成了 send"""

    # 保存反例适配器的厂商标识名
    def __init__(self, provider_name: str = "broken-mock") -> None:
        self.provider_name = provider_name

    # 反例方法：方法名误写成了 send，签名不满足 LLMProvider 要求的 chat
    def send(self, prompt: str) -> ChatResult:
        return ChatResult(
            provider=self.provider_name,
            reply_text=prompt,
            usage=TokenUsage(prompt_tokens=1, completion_tokens=1),
        )


# 即使 BrokenProvider 一句继承没写，Pyright 运行前也能在这里检查出它缺少 chat
def trigger_protocol_error() -> None:
    # 用 uv run pyright 检查本文件时，这一行会报 BrokenProvider 不兼容 LLMProvider
    ask_and_summarize(BrokenProvider(), "你好")
