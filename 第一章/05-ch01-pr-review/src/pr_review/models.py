"""本节只保留审查时需要的请求、回答和用量字段。"""

from collections.abc import Callable, Generator
from dataclasses import dataclass
from typing import Protocol


# @dataclass 自动生成 __init__ 等方法。加上 frozen=True 后，不能直接给字段重新赋值。
@dataclass(frozen=True)
class TokenUsage:
    # 输入 Token 数。int | None 允许整数或 None，省略参数时默认未知。
    prompt_tokens: int | None = None
    # 输出 Token 数可单独缺失。例如只给输入用量时，保留输入的数字。
    completion_tokens: int | None = None

    # @property 让调用方直接读 usage.total_tokens，无需加括号。
    @property
    def total_tokens(self) -> int | None:
        # 只要有一项未知就无法求和。要用 is None 判断，因为 0 也是合法用量。
        if self.prompt_tokens is None or self.completion_tokens is None:
            return None
        return self.prompt_tokens + self.completion_tokens


# type 给嵌套字典起名。样本可以是 {}，也可以是 {"usage": {"prompt_tokens": 8}}。
type Metadata = dict[str, dict[str, int]]
# Callable 的方括号里先列参数类型，再写返回类型。两版 parse_usage 都符合这个签名。
type UsageParser = Callable[[Metadata], TokenUsage]


# 每次提问新建一个 Request。按位置传参时，顺序与下面的字段声明一致。
@dataclass(frozen=True)
class Request:
    # 本组实验里的请求编号。查慢请求时，用它核对前后顺序。
    request_id: int
    # tenant 表示租户。演示里用「甲公司」「乙公司」区分两家客户。
    tenant: str
    # 交给 provider.stream() 的问题原文，例如「电子发票怎么开？」
    prompt: str
    # 模拟这次调用花了多少毫秒。测试能指定耗时，程序不用真的等。
    elapsed_ms: int = 120
    # 传 stop=True 时，chat() 读完第一段就停止。省略时会继续读取。
    stop: bool = False


# 模型每返回一段文字，调用方就会拿到一个 Chunk。末段才可能包含用量。
@dataclass(frozen=True)
class Chunk:
    # 这一段的文字。例如开票回答的第一段只有「打开订单详情，」。
    text: str
    # 前两段只传 text，使用默认的只读用量对象，其中两项都为 None。
    usage: TokenUsage = TokenUsage()


# 沿用 1.2 的 Protocol。Pyright 会核对下面的成员，适配器无需显式继承这个类。
class StreamProvider(Protocol):
    # 标识实际回答这次提问的供应商，方便在切换模型后核对。
    provider_name: str

    # Generator 的三个参数表示逐次交出 Chunk、不接收传回的值、结束时没有额外结果。
    # 行尾的 ... 只声明方法签名。各家如何生成片段见 providers.py。
    def stream(self, prompt: str) -> Generator[Chunk, None, None]: ...


# 聊天服务将本次读到的文字拼好，交给当前用户。
@dataclass(frozen=True)
class ChatResult:
    # 和上面的 provider_name 对应，如 "glm-mock"。
    provider: str
    # 调用方最终看到的整段文字。测试会把它和预期回答逐字比较。
    reply_text: str
    # 最后读到的片段附带的用量，提前停止时可能还没收到统计。
    usage: TokenUsage


# 运维后台只需要定位请求，不保存用户的提问和回答。
@dataclass(frozen=True)
class CallLog:
    # 用请求编号和公司名定位是哪一次提问。
    request_id: int
    tenant: str
    # 沿用 Request 传入的模拟耗时，单位为毫秒。
    elapsed_ms: int
    # 正常结束时是 None，读取失败时记录异常类型名，如 "UpstreamError"。
    error: str | None
