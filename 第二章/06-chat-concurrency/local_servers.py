"""只在本机运行的模拟模型和 HTTP 服务启动工具。"""

import asyncio
import errno
import socket
from collections.abc import AsyncGenerator, AsyncIterator
from contextlib import asynccontextmanager

import uvicorn
from fastapi import FastAPI, HTTPException
from fastapi.responses import StreamingResponse
from pydantic import BaseModel

from app import USERS, ChatService
from records import MAX_CALLS

# 延用 2.1 的 1.5 秒。这次把等待放在单独的模型接口里。
MODEL_DELAY = 1.5


# FastAPI 将 /generate 收到的 JSON 转成这两个字段。
class Prompt(BaseModel):
    user: int
    message: str


# 启动一个不同端口的 FastAPI 服务，HTTPX 真的会建立连接并读取响应。
def build_model(service: ChatService, delay: float = MODEL_DELAY) -> FastAPI:
    app = FastAPI()

    # 模拟服务收到的提问和编号都从 HTTP 请求中读取。
    # 响应头先发出。第三轮只暂停 01 的正文，其他人正常拿到回答。
    async def body(prompt: Prompt, stall: bool) -> AsyncIterator[str]:
        if stall:
            # 客户端关闭连接后，StreamingResponse 会停止等待。
            await asyncio.Event().wait()
        else:
            await asyncio.sleep(delay)
            yield f"{prompt.user:02d}，你好！Python 是一门编程语言。"

    # 此处记下模型确实收到请求的时刻，和后端开始调用的时刻分开。
    @app.post("/generate")
    async def generate(prompt: Prompt) -> StreamingResponse:
        run = service.current
        if run is None or not 1 <= prompt.user <= len(run.turns):
            raise HTTPException(404, "找不到对应的提问")
        run.turns[prompt.user - 1].received = run.now()
        first_wave = USERS if run.slots is None else MAX_CALLS
        if sum(t.received is not None for t in run.turns) == first_wave:
            run.ready.set()
        stalled = run.number == 3 and prompt.user == 1
        return StreamingResponse(body(prompt, stalled), media_type="text/plain")

    return app


# 由 demo.py 负责启动和退出。绑定端口 0 让操作系统挑选空闲端口。
@asynccontextmanager
async def serve(app: FastAPI, port: int = 0) -> AsyncGenerator[str]:
    config = uvicorn.Config(
        app,
        http="h11",
        ws="none",
        log_level="error",
        log_config=None,
        timeout_graceful_shutdown=2,
    )
    server = uvicorn.Server(config)
    with socket.socket() as sock:
        try:
            sock.bind(("127.0.0.1", port))
        except OSError as exc:
            # 只处理指定端口被占用的情况。其他错误保留原始信息。
            if port == 0 or exc.errno != errno.EADDRINUSE:
                raise
            # 直接绑定到空闲端口，后面用实际端口生成页面地址。
            sock.bind(("127.0.0.1", 0))
            print(f"端口 {port} 已被占用，已切换到空闲端口。")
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
