"""2.4 张三先问换货，李四再查发货。每轮结束前，李四用同一连接池复查订单。"""

import argparse
import asyncio
import os

import httpx

from app import REPLY, Mode, Pending, build_chat
from local_servers import SHIPPING, build_orders, serve
from trace_log import Trace


# 用户访问聊天服务。连到聊天服务的客户端与聊天服务访问订单的池相互独立。
async def ask(client: httpx.AsyncClient, log: Trace, rid: str, error: str = "") -> None:
    result = await client.post("/chat", params={"rid": rid})
    if error:
        if result.status_code != 504 or result.json() != {"detail": error}:
            raise RuntimeError(f"{rid} 应触发 {error}，实际收到 {result.text}")
        return
    result.raise_for_status()
    expected = REPLY if rid.startswith("Z") else SHIPPING
    if result.json() != {"reply": expected}:
        raise ValueError(f"{rid} 收到了错误的回答")
    log.record(rid, "收到回答")


# 张三已经拿到商品，才让李四发问。加开第二笔咨询时等两笔都进入模型。
async def replay(
    client: httpx.AsyncClient,
    log: Trace,
    mode: Mode,
    double: bool,
) -> None:
    ids = ["Z1", "Z2"] if double else ["Z1"]
    tasks = [asyncio.create_task(ask(client, log, rid)) for rid in ids]
    try:
        async with asyncio.timeout(5):
            for rid in ids:
                await log.waiting[rid].wait()

        # 漏关这一轮故意等到张三已经收到回答，排除模型仍在运行的解释。
        if mode == "leak":
            await asyncio.gather(*tasks)
        errors = {"pool": "PoolTimeout", "read": "ReadTimeout", "leak": "PoolTimeout"}
        await ask(client, log, "L1", errors.get(mode, ""))
    finally:
        await asyncio.gather(*tasks)


# 每轮使用全新的订单池。连接上限只影响聊天服务向订单服务发出的请求。
async def run(
    mode: Mode, *, limit: int = 1, double: bool = False, model_delay: float = 1.0
) -> Trace:
    log = Trace()
    unclosed: list[Pending] = []
    upstream = build_orders(log, slow_read=mode == "read")
    limits = httpx.Limits(max_connections=limit)
    async with (
        serve(upstream) as url,
        httpx.AsyncClient(base_url=url, limits=limits, trust_env=False) as orders,
        serve(build_chat(orders, log, mode, model_delay, unclosed)) as base,
        httpx.AsyncClient(base_url=base, timeout=10, trust_env=False) as client,
    ):
        try:
            await replay(client, log, mode, double)
        finally:
            # 手动模式下补关张三的响应。其他模式由 async with 负责。
            for response, _lines in unclosed:
                log.record("Z1", "手动调用 aclose()")
                await response.aclose()

        # 保留原来的池再查一次，避免重启服务掩盖连接没释放的问题。
        await ask(client, log, "L2")
    return log


# 默认不访问任何外部服务。一条命令可连续跑多个独立场景。
if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "modes", nargs="+", choices=["before", "after", "pool", "read", "leak"]
    )
    parser.add_argument("--limit", type=int, choices=[1, 2], default=1)
    parser.add_argument("--double", action="store_true", help="张三同时发两笔咨询")
    parser.add_argument("--model-delay", type=float, default=1.0, help="模拟回答秒数")
    args = parser.parse_args()
    if os.getenv("LLM_MODE", "mock") != "mock":
        parser.error("本节仅提供本地实验，请设置 LLM_MODE=mock")
    if not 0.5 <= args.model_delay <= 2.0:
        parser.error("演示用的模型等待时间范围为 0.5～2 秒")
    if args.double and args.limit != 2:
        parser.error("复现两条连接都被占用时，请同时指定 --limit 2 --double")
    if args.limit != 1 and any(m not in ("before", "after") for m in args.modes):
        parser.error("超时和漏关实验使用默认的一条连接")
    for mode in args.modes:
        print(f"LLM_MODE=mock  {mode}  max_connections={args.limit}")
        trace = asyncio.run(
            run(
                mode, limit=args.limit, double=args.double, model_delay=args.model_delay
            )
        )
        trace.show()
