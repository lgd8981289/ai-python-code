"""先看 query() 和 together()。两种并发写法调用的是同一对查询函数。"""

import asyncio
from typing import Literal

import httpx
from fastapi import FastAPI, HTTPException

from trace_log import Trace

# 前四轮用来对照串行、并发与单项超时。其余几轮只改限额或整轮预算。
type Mode = Literal[
    "serial", "parallel", "gather", "group", "local", "shared", "total", "queue"
]
# 只模拟张三换蓝衬衫。订单号和目标 SKU 来自换货页面。
ORDER = "A1024"
SKU = "blue-shirt-L"


# 一个对象只处理一笔换货咨询。两种 HTTP 客户端和共用的信号量由外面传入。
class Exchange:
    def __init__(
        self,
        orders: httpx.AsyncClient,
        stocks: httpx.AsyncClient,
        slots: asyncio.Semaphore,
        trace: Trace,
        stock_budget: float,
    ) -> None:
        self.orders = orders
        self.stocks = stocks
        self.slots = slots
        self.trace = trace
        # 单项预算只给库存查询。排队等许可的时间由外面的整轮预算管。
        self.stock_budget = stock_budget

    # 路由拿到两份资料后才能回答。故障版特意保留 gather 的默认行为。
    async def query(self, order_id: str, sku: str, mode: Mode) -> tuple[str, str]:
        if mode in ("serial", "parallel", "gather"):
            try:
                if mode == "serial":
                    item = await self.order(order_id)
                    stock = await self.stock(sku)
                    return item, stock

                # 显式创建并保留两个任务，出错时才能检查哪一个还在运行。
                order_task = asyncio.create_task(self.order(order_id))
                stock_task = asyncio.create_task(self.stock(sku))
                self.trace.tasks = [order_task, stock_task]
                item, stock = await asyncio.gather(order_task, stock_task)
                return item, stock
            except TimeoutError as exc:
                # 这里只给库存设置了 asyncio 单项超时。未主动取消订单任务。
                if mode != "serial":
                    self.trace.log("gather 向外抛出 TimeoutError")
                raise HTTPException(504, "库存查询超时") from exc

        return await self.together(order_id, sku)

    # 修复版由任务组创建两个任务，离开 async with 时二者都已结束。
    async def together(self, order_id: str, sku: str) -> tuple[str, str]:
        try:
            async with asyncio.TaskGroup() as group:
                order_task = group.create_task(self.order(order_id))
                stock_task = group.create_task(self.stock(sku))
                self.trace.tasks = [order_task, stock_task]
        except* TimeoutError as errors:
            # 只处理异常组里的超时。本例只有库存分支设了单项期限。
            # 其他异常不会被当成库存超时吞掉。
            self.trace.log(f"退出任务组，捕获 {type(errors).__name__} 中的超时")
            raise HTTPException(504, "库存查询超时") from errors

        # 只有正常退出才会到这里。此时取结果不需要再 await。
        return order_task.result(), stock_task.result()

    # 这次白袜排在前面。找到蓝衬衫前，任务可能一直在等下一行。
    async def order(self, order_id: str) -> str:
        url = f"/orders/{order_id}"
        self.trace.log("订单申请许可")
        async with self.slots:
            self.trace.log("开始查订单")
            async with self.orders.stream("GET", url) as response:
                self.trace.opened["订单"] = response
                response.raise_for_status()
                try:
                    async for item in response.aiter_lines():
                        self.trace.log(f"订单读到 {item}")
                        if "蓝衬衫" in item:
                            return item
                except asyncio.CancelledError:
                    # 只记下取消发生在哪里。重新抛出，依次退出响应流和许可。
                    self.trace.log("等下一行时收到 CancelledError")
                    raise
        raise ValueError("订单中没有蓝衬衫")

    # 库存也占一个名额。拿到许可才发请求，读完内容再退出响应流。
    async def stock(self, sku: str) -> str:
        url = f"/stock/{sku}"
        self.trace.log("库存申请许可")
        async with self.slots:
            self.trace.log("开始查库存")
            try:
                async with asyncio.timeout(self.stock_budget):
                    async with self.stocks.stream("GET", url) as response:
                        self.trace.opened["库存"] = response
                        response.raise_for_status()
                        await response.aread()
                        self.trace.log(f"库存读到 {response.text}")
                        return response.text
            except TimeoutError:
                # 单项超时要传出这个子任务，任务组才知道同组查询已经失败。
                self.trace.log("库存查询抛出 TimeoutError")
                raise
            except asyncio.CancelledError:
                # 总预算先耗尽时，库存自己的计时器还没到期。
                self.trace.log("库存查询收到 CancelledError")
                raise


# 成功时由本地规则模拟客服回答。不触发换货，也不锁定库存。
def answer(item: str, stock: str) -> str:
    if item != "蓝衬衫 M 码，已签收，可换码":
        return "这件商品不符合换码条件。"
    if stock != "蓝衬衫 L 码，有货":
        return "暂时无法确认 L 码有货。"
    return "蓝衬衫 L 码有货，可以申请换码。"


# 服务启动时装配一次。traces 只为实验保存这几次请求的观察结果。
def build_chat(
    orders: httpx.AsyncClient,
    stocks: httpx.AsyncClient,
    slots: asyncio.Semaphore,
    traces: dict[str, Trace],
    mode: Mode,
) -> FastAPI:
    app = FastAPI()

    # 请求编号由脚本分配。复查时恢复正常预算，沿用原来的两个客户端。
    @app.post("/chat")
    async def chat(rid: str, order_id: str, sku: str) -> dict[str, str]:
        if order_id != ORDER or sku != SKU:
            raise HTTPException(400, "本地换货页面只支持 A1024 的蓝衬衫 L 码")
        trace = traces[rid] = Trace()
        trace.log("进入 /chat")
        # local 故意让每笔咨询独享两个许可，shared 等其余模式共用两个。
        limiter = asyncio.Semaphore(2) if mode == "local" else slots
        stock_budget, budget = 4.0, 6.0
        if rid != "复查":
            if mode in ("gather", "group"):
                stock_budget = 0.4
            if mode in ("total", "queue"):
                budget = 0.4
        exchange = Exchange(orders, stocks, limiter, trace, stock_budget)
        try:
            # 在创建任务之前开始计时。排队、HTTP 请求和读响应都算在内。
            async with asyncio.timeout(budget):
                item, stock = await exchange.query(order_id, sku, mode)
            return {"reply": answer(item, stock)}
        except TimeoutError as exc:
            # 单项超时已在 query 或 together 里处理。这里接住外层超时。
            trace.log("整轮查询超时")
            raise HTTPException(504, "整轮查询超时") from exc
        finally:
            # 返回前查一次，不能等脚本兜底清理后再看。
            trace.snapshot()

    return app
