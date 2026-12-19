"""复用 1.3 的借还规则和 1.4 的慢请求保留规则。"""

from collections import deque
from collections.abc import Generator
from contextlib import contextmanager

from pr_review.models import CallLog, Chunk, Request, StreamProvider


# 名额用尽时抛出这个异常，便于和模型读取失败的 UpstreamError 区分。
class PoolFull(RuntimeError):
    pass


# 每个服务实例只创建一个池。统计同一批连续调用的借还次数。
class UpstreamConnectionPool:
    # 本地按顺序发请求，只模拟连接名额。max_size 限制同一时刻可以借出多少条。
    def __init__(self, max_size: int = 3) -> None:
        self.max_size = max_size
        # 记录从创建连接池到现在的累计次数，归还时只增加 total_released。
        self.total_acquired = 0
        self.total_released = 0

    # @property 让外面直接读 pool.active_count。借出 5 次、还了 5 次，当前占用就是 0。
    @property
    def active_count(self) -> int:
        return self.total_acquired - self.total_released

    # 和 1.3 一样，@contextmanager 把生成器函数包装成能配合 with 使用的上下文管理器。
    # 外层只交出一次回答流，内层才逐段交出 Chunk，所以类型标注里有两层 Generator。
    @contextmanager
    def open_stream(
        self, provider: StreamProvider, prompt: str
    ) -> Generator[Generator[Chunk, None, None], None, None]:
        # 进入 with 时先看有没有空位。没借到名额，这次就不用归还。
        if self.active_count >= self.max_size:
            raise PoolFull("连接池已满")
        self.total_acquired += 1
        try:
            # 拿到本次提问的生成器。具体读几段，由 chat() 里的 for 循环决定。
            stream = provider.stream(prompt)
            try:
                # 把整条流交给 with 后面的 as stream，暂停在这里等调用方读完或退出。
                yield stream
            finally:
                # 退出 with 回到这里。即使只读到第一段，也会显式关闭这条流。
                stream.close()
        finally:
            # 归还名额放在外层。即使创建流或关闭流时抛出异常，借出的名额也会还回去。
            self.total_released += 1


# 记录平台运维所需的最近 100 条慢请求。失败也可能是慢请求。
class SlowHistory:
    # deque[CallLog] 标明队列里存放的类型。maxlen=100 让第 101 条挤掉最早的一条。
    def __init__(self) -> None:
        self.entries: deque[CallLog] = deque(maxlen=100)

    # chat() 的 finally 会把请求和可能的异常类型名一起传过来。
    def record(self, request: Request, error: str | None) -> None:
        # 这里严格大于 1000 毫秒。刚好 1 秒的请求不会占用队列里的位置。
        if request.elapsed_ms > 1000:
            # 只保存定位请求需要的字段，避免把完整问题和回答写入后台记录。
            self.entries.append(
                CallLog(request.request_id, request.tenant, request.elapsed_ms, error)
            )

    # list() 按入队顺序复制出一个列表。调用方清空列表，原队列里的记录还在。
    def recent(self) -> list[CallLog]:
        return list(self.entries)
