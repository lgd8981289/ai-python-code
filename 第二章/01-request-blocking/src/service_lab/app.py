"""用两个 HTTP 请求观察单进程服务等待模型时能否处理其他请求。"""

import asyncio
import time
from pathlib import Path
from typing import Literal

from fastapi import FastAPI
from fastapi.responses import FileResponse

from service_lab.pool import UpstreamConnectionPool
from service_lab.streaming import open_deepseek_stream

# uvicorn service_lab.app:app 先导入这个模块，再找到下面的 app 对象。
# 只启动一个工作进程，两个请求就会共用这里创建的应用和模拟连接池。
app = FastAPI(title="聊天服务实验")
pool = UpstreamConnectionPool(max_size=3)


# @app.get 把 GET /ping 交给 ping。乙既不调用模型，也不借上游连接。
# 这条日志表示处理函数开始执行。浏览器发出请求的时间要到页面上看。
@app.get("/ping")
async def ping() -> dict[str, str]:
    print("[乙] 进入 ping()")
    return {"message": "pong"}


# POST /chat 使用固定问题。FastAPI 会把网址中 ? 后面的参数传给函数。
# stop=true 会被转成 True。Literal 列出了 wait 可选的三个值。
# 两个路由都用 async def，函数体里调用的同步代码仍然在当前线程执行。
@app.post("/chat")
async def chat(
    stop: bool = False, wait: Literal["none", "blocking", "async"] = "none"
) -> dict[str, int | list[str]]:
    # 不传 wait 就跳过模拟延迟，页面上的「读完回答」走这条路径。
    # 把延迟放在借连接之前，单独观察等待方式对另一个请求的影响。
    if wait != "none":
        print(f"[甲] 开始等待（{wait}）")

    if wait == "blocking":
        # 故意阻塞运行事件循环的线程，观察乙的日志出现在哪一行。
        time.sleep(1.5)
    elif wait == "async":
        # 只暂停甲的任务，让事件循环有机会处理乙的请求。
        await asyncio.sleep(1.5)

    if wait != "none":
        print("[甲] 等待结束")

    # 每次进入函数都创建一个空列表，只装这次请求读到的文字。
    chunks: list[str] = []
    with open_deepseek_stream(pool) as stream:
        # 复用 1.3 的生成器。第一次取片段时借连接，退出 with 时归还。
        for chunk in stream:
            chunks.append(chunk)
            if stop:
                # 先收下第一段再停，模拟后端已收到停止信号。
                break

    # FastAPI 把字典转成一次 JSON 响应。浏览器拿到的是整个列表。
    # active 是当前占用，borrowed 和 returned 是本进程累计的借还次数。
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
