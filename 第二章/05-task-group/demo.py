"""2.5 张三想把蓝衬衫换大一码。观察 /chat 返回时，谁还在查订单。"""

import argparse
import asyncio
import os
from dataclasses import dataclass

import httpx

from app import ORDER, SKU, Mode, build_chat
from local_servers import Shop, build_shop, serve
from probe import check_slots
from trace_log import Trace

# 同一组输入，gather 和 group 只改变任务的管理方式。
MODES: tuple[Mode, ...] = (
    "serial",
    "parallel",
    "gather",
    "group",
    "local",
    "shared",
    "total",
    "queue",
)
FAILURES = {
    "gather": "库存查询超时",
    "group": "库存查询超时",
    "total": "整轮查询超时",
    "queue": "整轮查询超时",
}


# 保存原始请求的结果，复查不会修改其中的任务快照和上游收件记录。
@dataclass
class Result:
    traces: dict[str, Trace]
    received: list[str]
    peak: int
    checks: list[str]
    retry: Trace


# 客户端真的收到 HTTP 响应后才返回，失败时还要核对是哪一层超时。
async def ask(client: httpx.AsyncClient, rid: str, error: str = "") -> None:
    params = {"rid": rid, "order_id": ORDER, "sku": SKU}
    response = await client.post("/chat", params=params)
    if error:
        if response.status_code != 504 or response.json() != {"detail": error}:
            raise RuntimeError(f"{rid} 预期 {error}，实际收到 {response.text}")
    else:
        response.raise_for_status()
        if response.json() != {"reply": "蓝衬衫 L 码有货，可以申请换码。"}:
            raise ValueError(f"{rid} 没有得到预期的换码答复")


# 每轮都从干净的客户端开始，同一轮的请求和复查共用连接池。
async def run(mode: Mode) -> Result:
    many = mode in ("local", "shared")
    # 多人轮次每个池都给足连接，单人轮次各只有一条，方便复查占用。
    limits = httpx.Limits(max_connections=10 if many else 1)
    shop = Shop(hold=mode in ("gather", "group", "total"))
    slots = asyncio.Semaphore(2)
    traces: dict[str, Trace] = {}
    async with (
        serve(build_shop(shop)) as url,
        httpx.AsyncClient(base_url=url, limits=limits, trust_env=False) as orders,
        httpx.AsyncClient(base_url=url, limits=limits, trust_env=False) as stocks,
        serve(build_chat(orders, stocks, slots, traces, mode)) as base,
        httpx.AsyncClient(base_url=base, timeout=10, trust_env=False) as client,
    ):
        try:
            if many:
                # 三次同时咨询，每次各查两项。观察点在上游。
                async with asyncio.TaskGroup() as group:
                    for rid in ("A", "B", "C"):
                        group.create_task(ask(client, rid))
            elif mode == "queue":
                # 模拟其他查询占满许可。直到张三收到失败答复，才归还这两个。
                async with slots, slots:
                    await ask(client, "A", FAILURES[mode])
            else:
                await ask(client, "A", FAILURES.get(mode, ""))

            trace = traces["A"]
            if mode in FAILURES:
                trace.log("客户端收到 504")
            else:
                trace.log("客户端收到 200" if not many else "三次咨询都收到 200")

            # 客户端拿到响应时再查一遍，gather 反例仍然开着流。
            if mode in ("gather", "group"):
                trace.log(f"订单任务已结束={trace.tasks[0].done()}")
                trace.log(f"订单响应已关闭={trace.opened['订单'].is_closed}")
            received, peak = shop.received.copy(), shop.peak
            # 除了故意保留的反例，任何未结束的任务或未关闭的响应都要报错。
            for record in traces.values():
                if mode != "gather" and not (
                    all(record.done) and all(record.closed.values())
                ):
                    raise RuntimeError("准备返回时仍有任务或响应没有结束")

        finally:
            # 先取证，再显式收掉故障版遗留的任务。保持服务和连接池运行。
            for record in traces.values():
                for task in record.tasks:
                    if not task.done():
                        record.log("脚本补做 cancel() 并等待任务退出")
                        task.cancel()
                await asyncio.gather(*record.tasks, return_exceptions=True)
            # 解除本地上游的暂停，正常复查时就能拿到两份完整资料。
            shop.resume.set()

        # 收尾不能掩盖故障。重点检查返回前的快照，再用原信号量和原池复查。
        checks = [] if mode == "local" else await check_slots(slots)
        await ask(client, "复查")
        retry = traces.pop("复查")
        return Result(traces, received, peak, checks, retry)


# 只在本地运行。多种模式按命令行顺序逐一重放。
if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("modes", choices=MODES, nargs="+")
    args = parser.parse_args()
    if os.getenv("LLM_MODE", "mock") != "mock":
        parser.error("本节仅支持 LLM_MODE=mock")
    for mode in args.modes:
        print(f"LLM_MODE=mock  {mode}")
        result = asyncio.run(run(mode))
        if mode not in ("local", "shared"):
            result.traces["A"].show()
        print(f"上游收到 {len(result.received)} 次查询，同时处理峰值 {result.peak}")
        if mode in ("gather", "group", "total", "queue"):
            print("许可复查  " + " → ".join(result.checks))
            print("原连接池复查换货成功")
        print()
