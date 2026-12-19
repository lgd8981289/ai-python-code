"""参考修复。用相同的请求再验收一次。"""

from pr_review.models import ChatResult, Metadata, Request, StreamProvider, TokenUsage
from pr_review.resources import SlowHistory, UpstreamConnectionPool


# 和 candidate.py 对照看。整块 usage 缺失、只缺一项、明确返回零要能分开。
def parse_usage(meta: Metadata) -> TokenUsage:
    # 外层保留空字典作为默认值，这样就算没有 usage 也能继续读里面的字段。
    usage = meta.get("usage", {})
    # 内层的 get 省略默认值，缺哪个字段就得到 None，已有的 0 会原样保留。
    return TokenUsage(
        prompt_tokens=usage.get("prompt_tokens"),
        completion_tokens=usage.get("completion_tokens"),
    )


# 仍旧让同一个服务接待甲和乙。两次调用之间只保留需要跨请求使用的数据。
class ChatService:
    # 每创建一个 ChatService 对象，下面的初始化代码执行一次。
    def __init__(self) -> None:
        # 同一服务的所有请求合起来，最多同时借出 3 条连接。
        self.pool = UpstreamConnectionPool(max_size=3)
        # 请求结束后还要能查到它的耗时，所以慢请求队列也跟着服务一起保留。
        self.slow_logs = SlowHistory()

    # 调用方式保持不变。传入一家供应商和一次提问，返回拼好的回答与用量。
    def chat(self, provider: StreamProvider, request: Request) -> ChatResult:
        # chunks 是这次调用的局部变量。即使甲读到一半报错，乙也会重新执行这一行。
        chunks: list[str] = []
        print(request.tenant, chunks)
        # 还没读到末段时，用量未知。没有发生异常时，日志里的 error 保持 None。
        usage = TokenUsage()
        error = None
        try:
            # 仍由连接池管理回答流，退出 with 时关闭这条流并归还连接。
            with self.pool.open_stream(provider, request.prompt) as stream:
                for chunk in stream:
                    # 只追加到本次提问的列表，最终返回时也要拼接同一个局部变量。
                    chunks.append(chunk.text)
                    # 取最近一段附带的用量。提前停止时没有读到末段的统计。
                    usage = chunk.usage
                    # 先保存已读的文字再跳出循环，所以甲仍能拿到第一段里的单号。
                    if request.stop:
                        break
            # join 按原顺序拼接本次读到的全部文字，乙的回答从开票步骤开始。
            return ChatResult(provider.provider_name, "".join(chunks), usage)
        except Exception as exc:
            # 日志只需要类型名，调用方还需要原异常，所以取名后继续抛出。
            error = type(exc).__name__
            raise
        finally:
            # 成功返回和中途报错都会经过这里。是否超过 1 秒由 record() 判断。
            self.slow_logs.record(request, error)
