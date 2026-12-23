"""正文从 chat() 看起。三种写法只改变 get_order() 如何访问同一个本地订单服务。"""

import asyncio
from collections.abc import AsyncGenerator
from contextlib import asynccontextmanager
from typing import Literal

import httpx
from fastapi import FastAPI

from trace_log import Trace

# 原始写法、保留旧 SDK 的修复版，以及有异步接口可用时的对照版。
Mode = Literal["before", "thread", "async"]


# 模拟公司提供的同步订单 SDK。调用方需要等 HTTP 响应回来，才能拿到订单。
class OrderSDK:
    def __init__(self, client: httpx.Client, trace: Trace) -> None:
        self.client = client
        self.trace = trace

    # 同一个方法在两种版本里运行，比较线程编号即可知道等待发生在哪条线程。
    def get_order(self, order_id: str) -> str:
        self.trace.record("sdk.start")
        response = self.client.get(f"/orders/{order_id}")
        response.raise_for_status()
        return response.text


# 每轮只启动一个应用，两个路由都在它的事件循环上执行。
def build_app(base_url: str, mode: Mode, debug: bool, trace: Trace) -> FastAPI:
    # 旧 SDK 用同步客户端。模拟模型和可选的异步订单接口用异步客户端。
    sync_client = httpx.Client(base_url=base_url, timeout=5, trust_env=False)
    async_client = httpx.AsyncClient(base_url=base_url, timeout=5, trust_env=False)
    order_sdk = OrderSDK(sync_client, trace)

    # 这里只对服务端的事件循环打开调试。退出应用时关闭本轮使用的客户端。
    @asynccontextmanager
    async def lifespan(app: FastAPI) -> AsyncGenerator[None]:
        if debug:
            loop = asyncio.get_running_loop()
            loop.set_debug(True)
            loop.slow_callback_duration = 0.1
        with sync_client:
            async with async_client:
                yield

    app = FastAPI(lifespan=lifespan)

    # 甲问能否换货。先拿订单，再把订单和问题一起交给模拟模型。
    @app.post("/chat")
    async def chat(order_id: str, question: str) -> dict[str, str]:
        # 让 asyncio 告警里带上请求标识，便于跟这一段日志对照。
        task = asyncio.current_task()
        if task is not None:
            task.set_name(f"chat-{order_id}")

        trace.record("order.start")
        order = await get_order(order_id)
        trace.record("order.end")

        trace.record("model.start")
        reply = await ask_model(question, order)
        trace.record("model.end")
        return {"order": order, "reply": reply}

    # 乙不查订单，也不访问模型。记录刚进入路由的时间。
    @app.get("/ping")
    async def ping(probe: str) -> dict[str, str]:
        trace.record(f"{probe}.enter")
        return {"message": "pong"}

    # 外层的 async def 在三轮中都一样，重点看真正发起请求的那行。
    async def get_order(order_id: str) -> str:
        if mode == "before":
            # 直接调用普通方法，运行事件循环的线程会等到 SDK 返回。
            return order_sdk.get_order(order_id)
        if mode == "thread":
            # 传入方法本身和参数。工作线程执行同步方法，当前任务等结果。
            return await asyncio.to_thread(order_sdk.get_order, order_id)

        # 可用原生异步 HTTP 接口时，在等网络数据期间让出执行权。
        response = await async_client.get(f"/orders/{order_id}")
        response.raise_for_status()
        return response.text

    # 三轮都用异步客户端请求同一个模拟模型，始终保留后半段异步等待。
    async def ask_model(question: str, order: str) -> str:
        response = await async_client.post(
            "/model", json={"question": question, "order": order}
        )
        response.raise_for_status()
        return response.text

    return app
