"""保持请求内容和并发量一致，比较逐次新建与共用 HTTPX 客户端。"""

import asyncio
import os
from dataclasses import dataclass, field
from math import ceil
from time import perf_counter

import httpx

from local_servers import SHIPPING, build_orders, serve
from trace_log import Trace


# 每组单独统计。失败数另列，避免用一次很快的失败拉低成功请求的耗时。
@dataclass
class Result:
    times: list[float] = field(default_factory=list[float])
    connections: int = 0
    failures: int = 0

    # 数实际完成的 TCP 建连，避免把创建客户端的次数误当成建连次数。
    async def trace(self, name: str, info: dict[str, object]) -> None:
        if name == "connection.connect_tcp.complete":
            self.connections += 1

    # 从小到大排列，100 次都成功时取第 95 个值。
    def p95(self) -> float:
        if not self.times:
            raise ValueError("没有成功请求，无法统计 P95")
        return sorted(self.times)[ceil(len(self.times) * 0.95) - 1]


# 每批同时查四次发货状态。两组都完整读完响应，允许服务端保持连接。
async def measure(
    url: str, *, reuse: bool, batches: int = 25, concurrency: int = 4
) -> Result:
    result = Result()
    limits = httpx.Limits(max_connections=concurrency)

    # 无论连接从哪儿来，查的都是李四那笔订单。
    async def query(client: httpx.AsyncClient) -> None:
        response = await client.get(
            "/orders/B2048?rid=bench", extensions={"trace": result.trace}
        )
        response.raise_for_status()
        if response.text != SHIPPING:
            raise ValueError("订单内容不符")

    # 新建组把创建和关闭客户端算进本次耗时，共享组在批次外管理客户端。
    async def once(shared: httpx.AsyncClient | None) -> None:
        start = perf_counter()
        try:
            if shared is None:
                async with httpx.AsyncClient(
                    base_url=url, limits=limits, trust_env=False
                ) as client:
                    await query(client)
            else:
                await query(shared)
        except httpx.HTTPError:
            result.failures += 1
        else:
            result.times.append((perf_counter() - start) * 1000)

    # 一批结束后再发下一批，每轮最多只有 concurrency 个请求在途。
    async def send_batches(shared: httpx.AsyncClient | None) -> None:
        for _ in range(batches):
            await asyncio.gather(*(once(shared) for _ in range(concurrency)))

    if reuse:
        async with httpx.AsyncClient(
            base_url=url, limits=limits, trust_env=False
        ) as shared:
            await send_batches(shared)
    else:
        await send_batches(None)
    return result


# 预热使用单独的客户端，正式测量两组都从空池开始。
async def main() -> None:
    print("LLM_MODE=mock  HTTP/1.1  每组 25 批，每批并发 4 次")
    async with serve(build_orders(Trace())) as url:
        for reuse, label in [(False, "逐次新建"), (True, "共用客户端")]:
            warmup = await measure(url, reuse=reuse, batches=1)
            if warmup.failures:
                raise RuntimeError("预热失败，请检查本地订单服务")
            result = await measure(url, reuse=reuse)
            latency = f"{result.p95():.1f} ms" if result.times else "无成功请求"
            print(
                f"{label}  TCP 建连 {result.connections} 次  "
                f"P95 {latency}  失败 {result.failures} 次"
            )


if __name__ == "__main__":
    if os.getenv("LLM_MODE", "mock") != "mock":
        raise SystemExit("本节仅提供本地实验，请设置 LLM_MODE=mock")
    asyncio.run(main())
