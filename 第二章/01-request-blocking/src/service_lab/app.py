"""用两个 HTTP 请求观察单进程服务等待模型时能否处理其他请求。"""

import asyncio
import time
from pathlib import Path
from typing import Literal

from fastapi import FastAPI
from fastapi.responses import FileResponse

from service_lab.pool import UpstreamConnectionPool
from service_lab.streaming import open_deepseek_stream

# Uvicorn 启动这个进程时导入本模块，创建应用和模拟连接池。
app = FastAPI(title="聊天服务实验")
pool = UpstreamConnectionPool(max_size=3)


# 用户 B 只查服务能否响应，不调用模型，也不经过上游连接池。
@app.get("/ping")
async def ping() -> dict[str, str]:
    return {"message": "pong"}


# 用户 A 提问。stop=true 模拟提前停止，wait 选择模拟等待的方式。
@app.post("/chat")
async def chat(
    stop: bool = False, wait: Literal["none", "blocking", "async"] = "none"
) -> dict[str, int | list[str]]:
    # 教学对照。两种写法等待同样长的时间，观察 /ping 什么时候能返回。
    if wait == "blocking":
        time.sleep(1.5)  # 故意阻塞当前线程
    elif wait == "async":
        await asyncio.sleep(1.5)

    # 每次进入函数都创建一个空列表，只装这次请求读到的文字。
    chunks: list[str] = []
    with open_deepseek_stream(pool) as stream:
        for chunk in stream:
            chunks.append(chunk)
            if stop:
                break

    # 此时已经离开 with。当前占用与累计次数都由同一个池子提供。
    return {
        "chunks": chunks,
        "active": pool.active_count,
        "borrowed": pool.total_acquired,
        "returned": pool.total_released,
    }


# 单看池子的状态，不调用模型，也不借用连接。
@app.get("/stats")
async def stats() -> dict[str, int]:
    return {
        "active": pool.active_count,
        "borrowed": pool.total_acquired,
        "returned": pool.total_released,
    }


# 打开首页时只发送一个 HTML 文件，点击按钮后才发聊天请求。
@app.get("/", include_in_schema=False)
async def home() -> FileResponse:
    return FileResponse(Path(__file__).with_name("index.html"))
