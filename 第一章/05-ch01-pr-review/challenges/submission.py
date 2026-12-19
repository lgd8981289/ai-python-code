"""需要你审查的另一次改动。保留 parse_usage 和 ChatService 的调用方式。"""

from pr_review.models import ChatResult, Metadata, Request, StreamProvider, TokenUsage
from pr_review.providers import UpstreamError
from pr_review.resources import SlowHistory, UpstreamConnectionPool


# 接收模拟 DeepSeek 末段附带的字典。调用方通过返回的 TokenUsage 读取输入和输出用量。
def parse_usage(meta: Metadata) -> TokenUsage:
    usage = meta.get("usage", {})
    prompt = usage.get("prompt_tokens")
    completion = usage.get("completion_tokens")
    return TokenUsage(prompt or None, completion or None)


# 一个服务接收多家公司的请求。
class ChatService:
    # 初始化连接池、后台历史记录和回答草稿模板。
    def __init__(self) -> None:
        # 连接池和后台历史记录沿用正文里的实现。
        self.pool = UpstreamConnectionPool(max_size=3)
        self.slow_logs = SlowHistory()
        # 草稿用字典表示，其中 parts 字段按顺序存放文字片段。
        self.template: dict[str, list[str]] = {"parts": []}

    # 按供应商提供的顺序读取片段，记录慢请求。
    def chat(self, provider: StreamProvider, request: Request) -> ChatResult:
        draft = self.template.copy()
        usage = TokenUsage()
        error = None
        try:
            # provider 由调用方选择。两家供应商都会逐段交出 Chunk。
            with self.pool.open_stream(provider, request.prompt) as stream:
                for chunk in stream:
                    draft["parts"].append(chunk.text)
                    usage = chunk.usage
                    if request.stop:
                        break
        except UpstreamError as exc:
            error = type(exc).__name__
        finally:
            # 把请求交给后台，由 SlowHistory 判断耗时是否超过阈值。
            self.slow_logs.record(request, error)

        return ChatResult(provider.provider_name, "".join(draft["parts"]), usage)
