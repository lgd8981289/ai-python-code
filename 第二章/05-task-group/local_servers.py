"""商品、库存、评价分别在三个本地端口上提供 HTTP/1.1 接口。"""

import asyncio
import json
import socket
from collections.abc import AsyncGenerator, AsyncIterator
from contextlib import asynccontextmanager

import uvicorn
from fastapi import FastAPI, HTTPException
from fastapi.responses import StreamingResponse

# 为同一件商品准备固定数据和不同的处理时间，便于观察返回顺序。
DATA = {"商品": "蓝牙耳机", "库存": 12, "评价": ["通话很清楚", "戴着很舒服"]}
DELAYS = {"商品": 0.10, "库存": 0.08, "评价": 0.16}


# 三个上游共享一份计数，统计收到的商品 ID 和同时生成正文的请求数。
class Shop:
    def __init__(self, held: set[str]) -> None:
        self.held = held
        self.resume = asyncio.Event()
        self.received: list[tuple[str, int]] = []
        self.active = 0
        self.peak = 0

    # 先发响应头，再按场景暂停正文。超时由详情服务自己触发。
    async def body(self, name: str, pid: int) -> AsyncIterator[bytes]:
        self.received.append((name, pid))
        self.active += 1
        self.peak = max(self.peak, self.active)
        try:
            if name in self.held:
                await self.resume.wait()
            await asyncio.sleep(DELAYS[name])
            yield json.dumps(DATA[name], ensure_ascii=False).encode()
        finally:
            self.active -= 1


# 用同一份代码分别启动三个服务。各服务只提供编号 1001 的模拟数据。
def build_service(shop: Shop, name: str) -> FastAPI:
    app = FastAPI()

    # 详情接口取得商品 ID 后可以直接访问这里，不必先拿其他服务的结果。
    @app.get("/{pid}")
    async def read(pid: int) -> StreamingResponse:
        if pid != 1001:
            raise HTTPException(404, "本地只有商品 1001")
        return StreamingResponse(shop.body(name, pid), media_type="application/json")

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
