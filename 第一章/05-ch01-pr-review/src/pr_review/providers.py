"""两份本地模拟响应。字段变化和用量均为本课设定，不访问真实厂商。"""

from collections.abc import Generator

from pr_review.models import Chunk, Metadata, TokenUsage, UsageParser

# demo.py 和测试直接引用这两个问题。换供应商时，同一个问题仍会拿到相同的文字。
SHIPPING = "甲公司的快递单号是多少？"
INVOICE = "电子发票怎么开？"
# 传入这个特殊值，模拟供应商已经给了单号，读取下一段时却报错。
FAIL = "模拟首段后报错"


# 继承 RuntimeError，让调用方可以单独捕获这次模拟的上游异常。
class UpstreamError(RuntimeError):
    pass


# 这里一次返回包含 3 个字符串的元组。后面的 stream() 再把文字逐段交给调用方。
def reply_parts(prompt: str) -> tuple[str, str, str]:
    # 正常查件和模拟报错共用这份回答，两种情况下读到的第一段都包含单号。
    if prompt in (SHIPPING, FAIL):
        return ("甲公司的快递单号是 A1024。", "包裹已发出，", "请留意签收。")
    # 乙的 3 段话都只讲开票。排查时，可以和 chat() 最终返回的文字逐段对照。
    if prompt == INVOICE:
        return ("打开订单详情，", "点击申请开票，", "填写发票抬头。")
    # 传了其他问题直接报错，避免把拼错的测试输入当成一次正常的模型回答。
    raise ValueError("请用本节提供的模拟问题")


# 这里的 prompt 和 completion 分别是输入和输出的 Token 数。传两个 0 也会保留两个键。
def reported(prompt: int, completion: int) -> Metadata:
    return {"usage": {"prompt_tokens": prompt, "completion_tokens": completion}}


# 用 1.2 的方式实现 StreamProvider，提供约定的名称和 stream() 方法即可。
class DeepSeekMock:
    provider_name = "deepseek-mock"

    # 同一份 meta 可以分别交给 candidate.parse_usage 和 fixed.parse_usage 处理。
    def __init__(self, parse_usage: UsageParser, meta: Metadata) -> None:
        # 先记住函数本身。等调用方读到最后一段，再把 meta 传给它。
        self.parse_usage = parse_usage
        self.meta = meta

    # 函数里有 yield，调用 stream() 时得到生成器。外面的 for 开始读取才执行函数体。
    def stream(self, prompt: str) -> Generator[Chunk, None, None]:
        # 把元组里的 3 段文字按顺序分别赋给 first、second 和 last。
        first, second, last = reply_parts(prompt)
        # 交出第一段后暂停。如果调用方此时停止读取，就不会再取第二段。
        yield Chunk(first)
        # 故意把异常放在第一处 yield 之后，复现调用方已经收到部分文字的情况。
        if prompt == FAIL:
            raise UpstreamError("首段后读取失败")
        yield Chunk(second)
        # 直到最后一段才调用解析函数。之前两段的 Chunk 都使用默认用量。
        yield Chunk(last, self.parse_usage(self.meta))


# 第二家仍用自己的字段。切换供应商时，调用方继续读取 Chunk。
class GLMMock:
    provider_name = "glm-mock"

    # 两家共用同一份回答样本。即使换到 GLM，同一问题的文字也应该保持一致。
    def stream(self, prompt: str) -> Generator[Chunk, None, None]:
        first, second, last = reply_parts(prompt)
        yield Chunk(first)
        if prompt == FAIL:
            raise UpstreamError("首段后读取失败")
        yield Chunk(second)
        # 这里用 input 和 output 模拟另一套字段名，数字是本地预设的测试值。
        meter = {"input": 8, "output": 4}
        # 按输入、输出的顺序转成 TokenUsage，chat() 依然只需要读取 chunk.usage。
        yield Chunk(last, TokenUsage(meter["input"], meter["output"]))
