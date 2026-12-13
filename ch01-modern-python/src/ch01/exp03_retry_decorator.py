"""第 1 章（1.3）：装饰器、闭包与兼容同步/异步的指数退避重试器。"""

import asyncio
import functools
import inspect
import time
from collections.abc import Callable, Coroutine
from typing import Any, Protocol, cast


class RetryDecorator(Protocol):
    """描述重试装饰器对任意同步或异步函数签名透明透传的协议。"""

    def __call__[**P, R](self, func: Callable[P, R]) -> Callable[P, R]: ...


def naive_decorator[**P, R](func: Callable[P, R]) -> Callable[P, R]:
    """反例：未加 @functools.wraps，会丢失原函数名与参数签名。"""

    def wrapper(*args: P.args, **kwargs: P.kwargs) -> R:
        return func(*args, **kwargs)

    return wrapper


def retry_with_backoff(
    max_attempts: int = 3,
    base_delay: float = 0.05,
    retryable: tuple[type[Exception], ...] = (TimeoutError, ConnectionError),
) -> RetryDecorator:
    """三层带参重试装饰器：支持同步函数与 async 协程并保留完整元数据。"""
    if max_attempts < 1:
        raise ValueError("max_attempts 必须大于等于 1")

    def decorator[**P, R](func: Callable[P, R]) -> Callable[P, R]:
        if inspect.iscoroutinefunction(func):
            async_func = cast(Callable[P, Coroutine[Any, Any, Any]], func)

            @functools.wraps(func)
            async def async_wrapper(*args: P.args, **kwargs: P.kwargs) -> Any:
                for attempt in range(1, max_attempts + 1):
                    try:
                        return await async_func(*args, **kwargs)
                    except retryable as exc:
                        if attempt >= max_attempts:
                            raise
                        wait_sec = base_delay * (2 ** (attempt - 1))
                        print(
                            f"  [async重试] {func.__name__} 第 {attempt} 次失败"
                            f"({exc}), {wait_sec:.3f}s 后重试"
                        )
                        await asyncio.sleep(wait_sec)
                raise RuntimeError("unreachable")

            return cast(Callable[P, R], async_wrapper)

        @functools.wraps(func)
        def sync_wrapper(*args: P.args, **kwargs: P.kwargs) -> R:
            for attempt in range(1, max_attempts + 1):
                try:
                    return func(*args, **kwargs)
                except retryable as exc:
                    if attempt >= max_attempts:
                        raise
                    wait_sec = base_delay * (2 ** (attempt - 1))
                    print(
                        f"  [sync重试] {func.__name__} 第 {attempt} 次失败"
                        f"({exc}), {wait_sec:.3f}s 后重试"
                    )
                    time.sleep(wait_sec)
            raise RuntimeError("unreachable")

        return sync_wrapper

    return decorator


@naive_decorator
def sample_without_wraps(model: str, timeout: float = 5.0) -> str:
    """原始文档字符串（未加 @wraps 将丢失）。"""
    return f"{model}:{timeout}"


@retry_with_backoff(max_attempts=3, base_delay=0.02)
def sample_with_wraps(model: str, timeout: float = 5.0) -> str:
    """原始文档字符串（加上 @wraps 将完整保留）。"""
    return f"{model}:{timeout}"


class UnstableGatewaySimulator:
    """模拟前 N 次超时、第 N+1 次恢复成功调用的上游服务。"""

    def __init__(self, fail_times: int = 2) -> None:
        self.fail_times = fail_times
        self.calls = 0

    def call_sync_impl(self, prompt: str) -> str:
        self.calls += 1
        if self.calls <= self.fail_times:
            raise TimeoutError(f"第 {self.calls} 次请求上游超时")
        return f"sync-ok:{prompt}"

    async def call_async_impl(self, prompt: str) -> str:
        self.calls += 1
        await asyncio.sleep(0.005)
        if self.calls <= self.fail_times:
            raise TimeoutError(f"第 {self.calls} 次异步请求超时")
        return f"async-ok:{prompt}"


def main() -> None:
    """演示 @wraps 元数据对比与同步/异步指数退避恢复过程。"""
    print("[1.3 元数据对比]")
    print(
        f"  未加 @wraps -> name={sample_without_wraps.__name__}, "
        f"sig={inspect.signature(sample_without_wraps)}, "
        f"doc={sample_without_wraps.__doc__!r}"
    )
    print(
        f"  加上 @wraps -> name={sample_with_wraps.__name__}, "
        f"sig={inspect.signature(sample_with_wraps)}, "
        f"doc={sample_with_wraps.__doc__!r}"
    )

    sync_sim = UnstableGatewaySimulator(fail_times=2)
    reliable_sync = retry_with_backoff(max_attempts=3, base_delay=0.02)(
        sync_sim.call_sync_impl
    )
    print(f"[1.3 同步重试结果] {reliable_sync('hello')}")

    async_sim = UnstableGatewaySimulator(fail_times=2)
    reliable_async = retry_with_backoff(max_attempts=3, base_delay=0.02)(
        async_sim.call_async_impl
    )
    async_res = asyncio.run(reliable_async("hello-async"))
    print(f"[1.3 异步重试结果] {async_res}")


if __name__ == "__main__":
    main()
