"""商品详情接口。先看 serial 和 parallel，再看 reviews 与 together。"""

import asyncio
from typing import Literal

import httpx
from fastapi import FastAPI, HTTPException

from trace_log import Trace

type Method = Literal["serial", "gather", "group"]
# 三个上游分别返回商品名、库存量和评价列表。评价超时时允许返回 None。
type Data = str | int | list[str] | None
type Page = dict[str, Data]


# 每次打开详情页都创建一个 Detail。HTTP 客户端和并发名额从服务外层传入。
class Detail:
    def __init__(
        self,
        client: httpx.AsyncClient,
        urls: dict[str, str],
        slots: asyncio.Semaphore,
        trace: Trace,
    ) -> None:
        self.client = client
        self.urls = urls
        self.slots = slots
        self.trace = trace

    # 同一个商品 ID 可以查三项。连续写三个 await 时，上一项返回才调用下一项。
    async def serial(self, pid: int) -> Page:
        product = await self.product(pid)
        stock = await self.stock(pid)
        reviews = await self.reviews(pid)
        return {"product": product, "stock": stock, "reviews": reviews}

    # gather 把三个协程调度为任务。返回值依次对应传入的协程，和完成顺序无关。
    async def parallel(self, pid: int) -> Page:
        product, stock, reviews = await asyncio.gather(
            self.product(pid),
            self.stock(pid),
            self.reviews(pid),
        )
        return {"product": product, "stock": stock, "reviews": reviews}

    # 仍然调用上面三个函数。让任务组负责在商品查询失败时取消其余未完成的任务。
    async def together(self, pid: int) -> Page:
        try:
            async with asyncio.TaskGroup() as group:
                product = group.create_task(self.product(pid))
                stock = group.create_task(self.stock(pid))
                reviews = group.create_task(self.reviews(pid))
        except* TimeoutError as errors:
            # 评价查询会自己处理超时。本例只有商品的单项超时会传出任务组。
            # except* 匹配异常组中的超时，其他错误保留给外层处理。
            raise HTTPException(504, "商品信息查询超时") from errors

        # 正常退出任务组才到这里。三个任务都完成了，直接取各自的结果。
        return {
            "product": product.result(),
            "stock": stock.result(),
            "reviews": reviews.result(),
        }

    # 没有商品信息就无法生成详情页。让 TimeoutError 传给等待结果的一方。
    async def product(self, pid: int) -> Data:
        async with asyncio.timeout(0.5):
            return await self.fetch("商品", pid)

    # 这里库存只受整页的时间限制。库存数量为 0 也属于有效结果。
    async def stock(self, pid: int) -> Data:
        return await self.fetch("库存", pid)

    # 评价允许暂时不可用。只接住本次计时产生的超时，外部取消仍会向外传播。
    async def reviews(self, pid: int) -> Data:
        try:
            async with asyncio.timeout(0.8):
                return await self.fetch("评价", pid)
        except TimeoutError:
            self.trace.log("评价超时，返回 None")
            # 空列表表示查过且没有评价，None 在 JSON 里是 null。
            return None

    # 三个接口共用这段 HTTP 代码。名额覆盖发请求和读完整个响应的时间。
    async def fetch(self, name: str, pid: int) -> Data:
        self.trace.begin(name)
        url = f"{self.urls[name]}/{pid}"
        try:
            async with self.slots:
                self.trace.log(f"开始查{name}")
                async with self.client.stream("GET", url) as response:
                    # 保留响应引用，方便检查异常发生时是否已经关掉响应。
                    self.trace.opened[name] = response
                    response.raise_for_status()
                    await response.aread()
                    data: Data = response.json()
                    self.trace.log(f"拿到{name}")
                    return data
        except asyncio.CancelledError:
            # 等名额或读响应时都可能收到取消。只记录，继续抛给计时器或任务组。
            self.trace.log(f"{name}查询收到 CancelledError")
            raise


# 选择演示版本。serial 和 gather 会直接收到商品查询抛出的 TimeoutError。
async def query(detail: Detail, pid: int, method: Method) -> Page:
    if method == "group":
        return await detail.together(pid)
    try:
        if method == "serial":
            return await detail.serial(pid)
        return await detail.parallel(pid)
    except TimeoutError as exc:
        raise HTTPException(504, "商品信息查询超时") from exc


# 由 demo.py 启动一次详情服务。traces 和请求编号 rid 只供本地实验观察。
def build_api(
    client: httpx.AsyncClient,
    urls: dict[str, str],
    slots: asyncio.Semaphore,
    traces: dict[str, Trace],
    method: Method,
    budget: float,
    per_request: bool = False,
) -> FastAPI:
    app = FastAPI()

    # 前端只请求这个地址。pid 由路径提供，发往三个上游的都是同一个值。
    @app.get("/detail/{pid}")
    async def page(pid: int, rid: str = "A") -> Page:
        trace = traces[rid] = Trace()
        trace.log(f"进入 /detail/{pid}")
        # 只有 local 这一轮故意让每次打开页面都新建三个名额。
        limiter = asyncio.Semaphore(3) if per_request else slots
        detail = Detail(client, urls, limiter, trace)
        try:
            # 先开始整页计时，再创建子任务。排队等名额也计入这段时间。
            async with asyncio.timeout(budget):
                return await query(detail, pid, method)
        except TimeoutError as exc:
            trace.log("整页查询超时")
            raise HTTPException(504, "整页查询超时") from exc
        finally:
            # 先记录这一刻的状态，防止稍后的脚本清理掩盖问题。
            trace.snapshot()

    return app
