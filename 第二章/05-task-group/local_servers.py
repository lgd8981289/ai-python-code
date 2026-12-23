"""本机的两个 HTTP 接口分别模拟订单和库存，聊天服务各用一个连接池。"""

import asyncio
import socket
from collections.abc import AsyncGenerator, AsyncIterator
from contextlib import asynccontextmanager

import uvicorn
from fastapi import FastAPI, HTTPException
from fastapi.responses import StreamingResponse


# 故障轮次暂停发送数据。客户端仍然走真实的 HTTP/1.1 连接和超时逻辑。
class Shop:
    def __init__(self, hold: bool) -> None:
        self.resume = asyncio.Event()
        if not hold:
            self.resume.set()
        # 两个接口合计统计同时处理的请求数，便于比较两种许可作用范围。
        self.active = 0
        self.peak = 0
        self.received: list[str] = []

    # 每个请求从进入生成器到发完正文算作一次在途调用。
    async def body(self, name: str) -> AsyncIterator[str]:
        self.received.append(name)
        self.active += 1
        self.peak = max(self.peak, self.active)
        try:
            if name == "订单":
                # 调换 2.4 的明细顺序。第一行到达后，客户端仍需要第二行。
                yield "白袜，已签收\n"
            # 故障时，暂停订单第二行和库存正文，直到实验脚本解除故障。
            await self.resume.wait()
            await asyncio.sleep(0.1)
            if name == "订单":
                yield "蓝衬衫 M 码，已签收，可换码\n"
            else:
                yield "蓝衬衫 L 码，有货"
        finally:
            self.active -= 1


# 只提供张三自己的订单和选中的目标 SKU，不接数据库或真实账号。
def build_shop(shop: Shop) -> FastAPI:
    app = FastAPI()

    @app.get("/orders/{order_id}")
    async def order(order_id: str) -> StreamingResponse:
        if order_id != "A1024":
            raise HTTPException(404, "当前用户没有这笔订单")
        return StreamingResponse(shop.body("订单"), media_type="text/plain")

    @app.get("/stock/{sku}")
    async def stock(sku: str) -> StreamingResponse:
        if sku != "blue-shirt-L":
            raise HTTPException(404, "未知商品")
        return StreamingResponse(shop.body("库存"), media_type="text/plain")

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
