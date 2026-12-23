"""2.5 商品详情页。脚本启动本地服务，模拟用户打开页面，再检查响应和任务。"""

import argparse
import asyncio
import json
import os
from contextlib import AsyncExitStack
from dataclasses import dataclass

import httpx

from app import Method, build_api
from local_servers import DATA, Shop, build_service, serve
from probe import available
from trace_log import Trace

# 固定同一件商品。每组对照只改查询方式、等待条件或名额的共享范围。
METHODS: dict[str, Method] = {
    "serial": "serial",
    "parallel": "gather",
    "reviews": "gather",
    "group-reviews": "group",
    "gather": "gather",
    "group": "group",
    "total": "group",
    "queue": "group",
    "local": "group",
    "shared": "group",
}
NORMAL = {"product": "蓝牙耳机", "stock": 12, "reviews": ["通话很清楚", "戴着很舒服"]}


# 每次返回实验中实际观察到的数据，测试可以独立核对时序和返回内容。
@dataclass
class Result:
    traces: dict[str, Trace]
    status: int
    body: dict[str, object]
    received: list[tuple[str, int]]
    peak: int
    free: int | None
    retry: Trace | None


# 暂停的上游都已经发出响应头。商品超时的两轮让库存和评价也在等正文。
def stalled(mode: str) -> set[str]:
    if mode in ("reviews", "group-reviews"):
        return {"评价"}
    if mode in ("gather", "group", "total"):
        return set(DATA)
    return set()


# 脚本扮演前端。收到完整响应再取证，先不解除故障，也不帮接口取消任务。
async def open_page(
    browser: httpx.AsyncClient, rid: str, traces: dict[str, Trace]
) -> httpx.Response:
    response = await browser.get("/detail/1001", params={"rid": rid})
    traces[rid].log(f"客户端收到 {response.status_code}")
    return response


# 读者可一次传入多种模式，每种模式重新启动服务，避免沿用前一轮的连接。
async def run(mode: str) -> Result:
    method = METHODS[mode]
    many = mode in ("local", "shared")
    budget = 0.35 if mode in ("total", "queue") else 2.0
    shop = Shop(stalled(mode))
    slots = asyncio.Semaphore(3)
    traces: dict[str, Trace] = {}
    urls: dict[str, str] = {}

    # 四个服务使用不同的本地端口。退出时按相反顺序关闭服务和客户端。
    async with AsyncExitStack() as stack:
        for name in DATA:
            urls[name] = await stack.enter_async_context(
                serve(build_service(shop, name))
            )

        # 单页三条连接恰好够用。多人实验放宽连接池，避免干扰信号量对照。
        limits = httpx.Limits(max_connections=12 if many else 3)
        client = await stack.enter_async_context(
            httpx.AsyncClient(limits=limits, trust_env=False)
        )
        app = build_api(client, urls, slots, traces, method, budget, mode == "local")
        base = await stack.enter_async_context(serve(app))
        browser = await stack.enter_async_context(
            httpx.AsyncClient(base_url=base, timeout=10, trust_env=False)
        )

        try:
            if many:
                # 同时打开三个详情页，三个客户端请求共触发九次上游调用。
                responses = await asyncio.gather(
                    *(open_page(browser, rid, traces) for rid in ("A", "B", "C"))
                )
                for response in responses:
                    response.raise_for_status()
                first = responses[0]
            elif mode == "queue":
                # 先占满三个名额，直到页面返回。整页计时包含这段等待。
                async with slots, slots, slots:
                    first = await open_page(browser, "A", traces)
            else:
                first = await open_page(browser, "A", traces)

            # 固定复查前的结果。local 每个页面自建信号量，不检查外面的名额。
            received, peak = shop.received.copy(), shop.peak
            free = None if mode == "local" else await available(slots)
            if free is not None:
                traces["A"].log(f"可用名额  {free}/3")
        finally:
            # 只补救故障版留下的任务。先取证再清理，等待它们真正退出。
            for trace in traces.values():
                for name, task in trace.tasks.items():
                    if not task.done():
                        trace.log(f"脚本补做取消  {name}")
                        task.cancel()
                await asyncio.gather(*trace.tasks.values(), return_exceptions=True)
            shop.resume.set()

        # 解除故障后仍使用原来的 HTTPX 客户端和信号量，重新打开同一页。
        retry = None
        if shop.held or mode == "queue":
            if await available(slots) != 3:
                raise RuntimeError("清理后并发名额数量不对")
            check = await open_page(browser, "复查", traces)
            check.raise_for_status()
            if check.json() != NORMAL:
                raise RuntimeError("复查未拿到完整详情")
            retry = traces.pop("复查")
        return Result(
            traces, first.status_code, first.json(), received, peak, free, retry
        )


# 两种多人模式只展示总请求量和峰值，单页实验保留完整时间线。
if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("modes", choices=METHODS, nargs="+")
    args = parser.parse_args()
    if os.getenv("LLM_MODE", "mock") != "mock":
        parser.error("本节仅支持 LLM_MODE=mock")
    for mode in args.modes:
        print(f"LLM_MODE=mock  {mode}")
        result = asyncio.run(run(mode))
        if mode not in ("local", "shared"):
            result.traces["A"].show()
            print(json.dumps(result.body, ensure_ascii=False))
        print(f"上游收到 {len(result.received)} 次查询，同时处理峰值 {result.peak}")
        if result.retry:
            print("原连接池复查成功")
        print()
