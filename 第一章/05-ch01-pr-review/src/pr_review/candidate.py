"""待审查的改动。先从一条开票请求开始，再自行补充测试。"""

from pr_review.models import ChatResult, Metadata, Request, StreamProvider, TokenUsage
from pr_review.resources import SlowHistory, UpstreamConnectionPool


# meta 是模拟 DeepSeek 在最后一段附带的数据，返回值沿用 1.2 的 TokenUsage。
def parse_usage(meta: Metadata) -> TokenUsage:
    # 缺少 usage 时，直接取 meta["usage"] 会抛出 KeyError。这里先用空字典兜底。
    usage = meta.get("usage", {})
    return TokenUsage(
        # get 的第二个参数是默认值。比如只给了输入用量 8，下面会取到 8 和 0。
        prompt_tokens=usage.get("prompt_tokens", 0),
        completion_tokens=usage.get("completion_tokens", 0),
    )


# 对照 demo.py 的 show_replies() 看。甲先查快递，乙再问开票，服务一直在运行。
class ChatService:
    # 执行 service = ChatService() 时，Python 会调用一次 __init__ 来初始化对象。
    def __init__(self) -> None:
        # 同一服务最多同时借出 3 条连接，归还后可以继续借。
        self.pool = UpstreamConnectionPool(max_size=3)
        # 后台在请求结束后还能查询历史，具体保留规则见 resources.py。
        self.slow_logs = SlowHistory()
        # list[str] 表示列表里的每一项都是一段回答文字。刚建好服务时列表为空。
        self.chunks: list[str] = []

    # 调用 service.chat(provider, request) 时，Python 会把 service 传给 self。
    # provider 负责逐段返回文字，request 里有公司名、问题和是否提前停止等信息。
    def chat(self, provider: StreamProvider, request: Request) -> ChatResult:
        # 本地排查时取消下一行的注释，按公司名查看本次提问开始时的列表。
        # print(request.tenant, self.chunks)

        # 刚开始还没拿到用量，TokenUsage() 的输入和输出都是 None。
        usage = TokenUsage()
        # 正常读完和主动停止都保留 None，只有捕获到异常才填入异常类型。
        error = None
        try:
            # 进入 with 借一条连接。as 后面的 stream 是这一次提问的回答流。
            with self.pool.open_stream(provider, request.prompt) as stream:
                for chunk in stream:
                    # 一个 Chunk 包含文字和用量，列表只存其中的文字。
                    self.chunks.append(chunk.text)
                    # 保留最近一段的用量，本例只有末段才可能带回数字。
                    usage = chunk.usage
                    # 比如甲传了 stop=True，读到单号后就跳出 for，不再读取第二段。
                    if request.stop:
                        break
            # 这里和 with 对齐，连接已经归还。join 按顺序拼接文字，原列表保持不变。
            return ChatResult(provider.provider_name, "".join(self.chunks), usage)
        except Exception as exc:
            # exc 是刚捕获的异常对象，取出类似 "UpstreamError" 这样的类型名。
            error = type(exc).__name__
            # 单独写 raise 会把同一个异常继续抛给调用方。
            raise
        finally:
            # 无论上面执行 return 还是 raise，离开 chat() 前都会判断是否要记慢请求。
            self.slow_logs.record(request, error)
