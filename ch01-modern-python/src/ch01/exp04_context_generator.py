"""第 1 章（1.4）：上下文管理器异常回收协议与生成器 yield 内存对比。"""

import asyncio
import gc
import tracemalloc
from collections.abc import AsyncGenerator, Generator, Iterable, Iterator
from contextlib import asynccontextmanager, contextmanager
from types import TracebackType


class GatewayConnection:
    """基于 __enter__/__exit__ 协议演示异常场景下的资源必定回收。"""

    def __init__(self, endpoint: str) -> None:
        self.endpoint = endpoint
        self.opened = False
        self.closed = False
        self.saw_exception = False

    def __enter__(self) -> "GatewayConnection":
        self.opened = True
        return self

    def __exit__(
        self,
        exc_type: type[BaseException] | None,
        exc_val: BaseException | None,
        exc_tb: TracebackType | None,
    ) -> bool:
        self.closed = True
        self.saw_exception = exc_type is not None
        # 返回 False 表示不吞掉异常，让调用方感知真实错误
        return False


@contextmanager
def managed_request_scope(
    request_id: str,
    audit_log: list[str],
) -> Generator[str, None, None]:
    """使用 @contextmanager 管理请求级资源并在 finally 中清理。"""
    audit_log.append(f"enter:{request_id}")
    try:
        yield request_id
    finally:
        audit_log.append(f"exit:{request_id}")


@asynccontextmanager
async def async_managed_stream(
    stream_id: str,
    events: list[str],
) -> AsyncGenerator[str, None]:
    """异步上下文管理器：为后续 FastAPI lifespan 与 SSE 流铺垫。"""
    events.append(f"open:{stream_id}")
    try:
        await asyncio.sleep(0.002)
        yield stream_id
    finally:
        events.append(f"close:{stream_id}")


def load_logs_as_list(total: int) -> list[str]:
    """反例：一次性把全量日志构造并驻留在列表中。"""
    return [
        f"2026-12-11T10:00:00Z request_id=req_{i:06d} status=200" for i in range(total)
    ]


def iter_simulated_logs(total: int) -> Iterator[str]:
    """正例：生成器按需 yield 产出单条日志，用完即释放。"""
    for i in range(total):
        yield f"2026-12-11T10:00:00Z request_id=req_{i:06d} status=200"


def merge_log_streams(*streams: Iterable[str]) -> Iterator[str]:
    """使用 yield from 扁平拼接多路日志流。"""
    for stream in streams:
        yield from stream


def measure_log_peak_memory(total: int = 100_000) -> tuple[int, int]:
    """使用 tracemalloc 测量 list 全量加载与生成器逐行消费的峰值内存（字节）。"""
    gc.collect()
    tracemalloc.start()
    logs_list = load_logs_as_list(total)
    list_count = sum(1 for line in logs_list if "status=200" in line)
    _, list_peak = tracemalloc.get_traced_memory()
    tracemalloc.stop()
    del logs_list

    gc.collect()
    tracemalloc.start()
    gen_count = sum(1 for line in iter_simulated_logs(total) if "status=200" in line)
    _, gen_peak = tracemalloc.get_traced_memory()
    tracemalloc.stop()

    if list_count != gen_count:
        raise AssertionError("两次统计数量不一致")
    return list_peak, gen_peak


async def _run_async_scope_demo() -> list[str]:
    events: list[str] = []
    async with async_managed_stream("sse_01", events) as sid:
        events.append(f"streaming:{sid}")
    return events


def main() -> None:
    """运行资源异常回收与 10 万条日志峰值内存对比实验。"""
    conn = GatewayConnection("https://mock-llm.local/v1")
    try:
        with conn:
            raise RuntimeError("模拟流式解析中途异常")
    except RuntimeError as exc:
        print(
            f"[1.4 异常清理验证] 捕获={exc} | "
            f"opened={conn.opened}, closed={conn.closed}, saw_exc={conn.saw_exception}"
        )

    async_events = asyncio.run(_run_async_scope_demo())
    print(f"[1.4 异步上下文轨迹] {async_events}")

    merged = list(merge_log_streams(["a1", "a2"], ["b1"]))
    print(f"[1.4 yield from 合并流] {merged}")

    list_peak, gen_peak = measure_log_peak_memory(100_000)
    ratio = list_peak / max(gen_peak, 1)
    print(
        f"[1.4 10万日志峰值内存] list={list_peak / 1024 / 1024:.2f} MB vs "
        f"generator={gen_peak / 1024:.2f} KB (差距约 {ratio:.1f} 倍)"
    )


if __name__ == "__main__":
    main()
