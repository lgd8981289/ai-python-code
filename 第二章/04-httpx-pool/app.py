"""先对照 exchange_before 和 exchange_after，找出两处调用模型的区别。"""

import asyncio
from collections.abc import AsyncIterator
from typing import Literal

import httpx
from fastapi import FastAPI, HTTPException

from local_servers import SHIRT
from trace_log import Trace

# 张三问能否换大一码，李四只查发货状态。模型在本地模拟，不借订单连接。
Mode = Literal["before", "after", "pool", "read", "leak"]
# 漏关实验保留响应和暂停的迭代器，避免对象被回收后影响观察。
type Pending = tuple[httpx.Response, AsyncIterator[str]]
REPLY = "蓝衬衫可以申请换码。"


# 整个聊天服务共用 orders，只有 demo.py 在这轮实验结束时才关闭它。
def build_chat(
    orders: httpx.AsyncClient,
    log: Trace,
    mode: Mode,
    model_delay: float,
    unclosed: list[Pending],
) -> FastAPI:
    app = FastAPI()

    # 模型只需要一行商品信息。等待期间脚本会安排李四发出查询。
    async def ask_model(item: str, rid: str) -> str:
        if item != SHIRT:
            raise ValueError("给模型的商品不对")
        log.record(rid, "开始等模型")
        log.waiting[rid].set()
        await asyncio.sleep(model_delay)
        log.record(rid, "拿到模型回答")
        return REPLY

    # 原版能正常回答张三，但 break 后仍然留在 async with 里。
    async def exchange_before(rid: str) -> str:
        url = f"/orders/A1024?rid={rid}"
        events = {"trace": log.network(rid)}
        async with orders.stream("GET", url, extensions=events) as response:
            response.raise_for_status()
            # 保留迭代器，防止 break 后临时迭代器的清理提前关闭底层流。
            lines = response.aiter_lines()
            async for item in lines:
                if "衬衫" in item:
                    log.record(rid, "找到衬衫")
                    break
            else:
                # for 的 else 在遍历完也没执行 break 时运行。
                raise HTTPException(404, "未找到衬衫")

            reply = await ask_model(item, rid)
        return reply

    # 修复版只把调用模型的那一行向左移动一级。两版都只读到目标商品。
    async def exchange_after(rid: str) -> str:
        url = f"/orders/A1024?rid={rid}"
        events = {"trace": log.network(rid)}
        async with orders.stream("GET", url, extensions=events) as response:
            response.raise_for_status()
            # 保留迭代器，防止 break 后临时迭代器的清理提前关闭底层流。
            lines = response.aiter_lines()
            async for item in lines:
                if "衬衫" in item:
                    log.record(rid, "找到衬衫")
                    break
            else:
                raise HTTPException(404, "未找到衬衫")

        reply = await ask_model(item, rid)
        return reply

    # 李四每次都查同一笔订单。HTTPX 负责读完整个响应，返回后直接取正文。
    async def shipping(rid: str) -> str:
        url = f"/orders/B2048?rid={rid}"
        # 只给首次查询注入超时，方便随后用 L2 检查连接池。
        pool = 0.2 if mode in ("pool", "leak") and rid == "L1" else 3.0
        read = 0.2 if mode == "read" and rid == "L1" else 3.0
        timeout = httpx.Timeout(3.0, pool=pool, read=read)
        events = {"trace": log.network(rid)}
        log.record(rid, "开始查订单")
        response = await orders.get(url, timeout=timeout, extensions=events)
        log.record(rid, "拿到订单")
        response.raise_for_status()
        return response.text

    # 选读反例。手动开流后故意漏掉 aclose，保留引用，交给脚本在取证后清理。
    async def exchange_leak(rid: str) -> str:
        request = orders.build_request(
            "GET", f"/orders/A1024?rid={rid}", extensions={"trace": log.network(rid)}
        )
        response = await orders.send(request, stream=True)
        lines = response.aiter_lines()
        unclosed.append((response, lines))
        response.raise_for_status()
        async for item in lines:
            if "衬衫" in item:
                log.record(rid, "找到衬衫")
                return await ask_model(item, rid)
        raise HTTPException(404, "未找到衬衫")

    # 演示只接受这四个请求编号。张三查换货，李四查发货。
    @app.post("/chat")
    async def chat(rid: Literal["Z1", "Z2", "L1", "L2"]) -> dict[str, str]:
        log.record(rid, "进入 /chat")
        if rid.startswith("L"):
            try:
                return {"reply": await shipping(rid)}
            except (httpx.PoolTimeout, httpx.ReadTimeout) as exc:
                # 演示保留异常类型，避免只剩下一个笼统的 504。
                log.record(rid, type(exc).__name__)
                raise HTTPException(504, type(exc).__name__) from exc
        if mode == "leak":
            return {"reply": await exchange_leak(rid)}
        if mode in ("after", "read"):
            return {"reply": await exchange_after(rid)}
        return {"reply": await exchange_before(rid)}

    return app
