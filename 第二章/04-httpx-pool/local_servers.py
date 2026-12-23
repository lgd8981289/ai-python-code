"""本机启动两个 HTTP/1.1 服务，分别监听随机端口。"""

import asyncio
import socket
from collections.abc import AsyncGenerator, AsyncIterator
from contextlib import asynccontextmanager

import uvicorn
from fastapi import FastAPI
from fastapi.responses import PlainTextResponse, StreamingResponse

from trace_log import Trace

# 只用虚构的两笔订单。每行代表一件商品，张三只关心第一件。
SHIRT = "蓝衬衫 M 码，已签收"
SHIPPING = "运动鞋已发货"


# 聊天服务和基准脚本都访问这个订单服务。只在超时对照里延迟李四的正文。
def build_orders(log: Trace, slow_read: bool = False) -> FastAPI:
    app = FastAPI()

    # 先返回第一条明细。调用方不必读到第二行才能找到衬衫。
    async def items() -> AsyncIterator[str]:
        yield SHIRT + "\n"
        await asyncio.sleep(0.1)
        yield "白袜，已签收\n"

    # 模拟已经发出响应头，下一段数据迟迟没到。
    async def delayed() -> AsyncIterator[str]:
        await asyncio.sleep(0.5)
        yield SHIPPING

    # rid 由聊天服务传入，订单号相同的两次查询也能分开查。
    @app.get("/orders/{order_id}", response_model=None)
    async def order(order_id: str, rid: str) -> PlainTextResponse | StreamingResponse:
        if rid != "bench":
            log.record(rid, "订单服务收到请求")
        if order_id == "A1024":
            return StreamingResponse(items(), media_type="text/plain")
        if order_id != "B2048":
            return PlainTextResponse("查不到订单", status_code=404)
        if slow_read and rid == "L1":
            return StreamingResponse(delayed(), media_type="text/plain")

        # 正常查询固定模拟 20 毫秒的业务处理。基准只计时，不逐条打印。
        await asyncio.sleep(0.02)
        if rid != "bench":
            log.record(rid, "订单服务准备返回")
        return PlainTextResponse(SHIPPING)

    return app


# 由 demo.py 负责启动和退出。绑定端口 0 让操作系统挑选空闲端口。
@asynccontextmanager
async def serve(app: FastAPI) -> AsyncGenerator[str]:
    config = uvicorn.Config(
        app, http="h11", ws="none", log_level="error", log_config=None
    )
    server = uvicorn.Server(config)
    with socket.socket() as sock:
        sock.bind(("127.0.0.1", 0))
        task = asyncio.create_task(server.serve(sockets=[sock]))
        try:
            # 等应用就绪再发请求，把启动开销留在计时区间外。
            async with asyncio.timeout(5):
                while not server.started:
                    if task.done():
                        await task
                        raise RuntimeError("服务启动失败")
                    await asyncio.sleep(0.01)
            yield f"http://127.0.0.1:{sock.getsockname()[1]}"
        finally:
            server.should_exit = True
            await task
