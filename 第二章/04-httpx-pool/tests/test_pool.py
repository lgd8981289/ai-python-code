"""验证请求顺序和返回内容，具体毫秒数会随机器负载变化。"""

import asyncio

import httpx

from bench import Result, measure
from demo import run
from local_servers import SHIPPING, build_orders, serve
from trace_log import Trace


# 张三等模型时，李四已经进入聊天路由，订单请求却要等张三关闭响应才能发出。
def test_busy_connection() -> None:
    t = asyncio.run(run("before", model_delay=0.5)).times
    assert t["Z1", "开始等模型"] < t["L1", "进入 /chat"] < t["L1", "开始查订单"]
    assert t["L1", "开始查订单"] < t["Z1", "拿到模型回答"] < t["Z1", "响应关闭"]
    assert t["Z1", "响应关闭"] < t["L1", "开始建连"] < t["L1", "开始发请求头"]
    assert t["L1", "开始发请求头"] < t["L1", "订单服务收到请求"]
    # 李四把订单读完，再查同一笔时可以复用连接。
    assert ("L2", "开始建连") not in t
    assert t["L1", "拿到订单"] < t["L2", "收到回答"]


# 仍然只有一条连接。修好后要看到李四在模型回答前查完，光看最后成功不够。
def test_move_model_call_outside_stream() -> None:
    t = asyncio.run(run("after", model_delay=0.5)).times
    assert t["Z1", "找到衬衫"] < t["Z1", "响应关闭"] < t["Z1", "开始等模型"]
    assert t["Z1", "开始等模型"] < t["L1", "收到回答"] < t["Z1", "拿到模型回答"]
    # 张三提前关流，李四可以用名额重新建连。
    assert t["Z1", "响应关闭"] < t["L1", "建连完成"] < t["L1", "开始发请求头"]


# 同样报超时。一个请求没发出去，另一个已经收到响应头。
def test_pool_timeout_and_read_timeout() -> None:
    pool = asyncio.run(run("pool", model_delay=0.6)).times
    assert pool["L1", "PoolTimeout"] < pool["Z1", "响应关闭"]
    assert ("L1", "开始发请求头") not in pool
    assert ("L1", "订单服务收到请求") not in pool
    read = asyncio.run(run("read", model_delay=0.6)).times
    assert read["L1", "订单服务收到请求"] < read["L1", "收到响应头"]
    assert read["L1", "收到响应头"] < read["L1", "ReadTimeout"]
    for times in (pool, read):
        assert ("L2", "收到回答") in times


# 调整上限暂时管用。张三同时发两次咨询时，李四又得等。
def test_larger_pool() -> None:
    two = asyncio.run(run("before", limit=2, model_delay=0.5)).times
    assert two["L1", "收到回答"] < two["Z1", "拿到模型回答"] < two["Z1", "响应关闭"]
    busy = asyncio.run(run("before", limit=2, double=True, model_delay=0.5)).times
    freed = min(busy["Z1", "响应关闭"], busy["Z2", "响应关闭"])
    assert busy["L1", "开始查订单"] < freed < busy["L1", "订单服务收到请求"]


# 张三的业务已经结束，漏关的响应仍占名额。补关以后在原池里复查。
def test_manual_stream_leak() -> None:
    t = asyncio.run(run("leak", model_delay=0.2)).times
    assert t["Z1", "收到回答"] < t["L1", "开始查订单"] < t["L1", "PoolTimeout"]
    assert ("L1", "订单服务收到请求") not in t
    assert t["L1", "PoolTimeout"] < t["Z1", "手动调用 aclose()"] < t["Z1", "响应关闭"]
    assert t["Z1", "响应关闭"] < t["L2", "订单服务收到请求"] < t["L2", "收到回答"]


# 两次正常查询都完整读完。单连接时第二次要排队，但不需要重新建连。
def test_two_normal_queries_share_one_connection() -> None:
    async def query_both() -> Trace:
        log = Trace()
        async with (
            serve(build_orders(log)) as url,
            httpx.AsyncClient(
                base_url=url, limits=httpx.Limits(max_connections=1), trust_env=False
            ) as client,
        ):
            # 同时递交两笔短查询，靠请求编号区分它们。
            async def query(rid: str) -> None:
                log.record(rid, "开始查订单")
                response = await client.get(
                    f"/orders/B2048?rid={rid}", extensions={"trace": log.network(rid)}
                )
                assert response.text == SHIPPING

            await asyncio.gather(query("L1"), query("L2"))
        return log

    t = asyncio.run(query_both()).times
    assert t["L2", "开始查订单"] < t["L1", "响应关闭"] < t["L2", "开始发请求头"]
    assert ("L2", "开始建连") not in t


# 两组都成功，再看复用的证据。测试不假定哪一轮 P95 更低。
def test_benchmark() -> None:
    async def compare() -> tuple[Result, Result]:
        async with serve(build_orders(Trace())) as url:
            fresh = await measure(url, reuse=False, batches=3, concurrency=2)
            shared = await measure(url, reuse=True, batches=3, concurrency=2)
        return fresh, shared

    fresh, shared = asyncio.run(compare())
    assert len(fresh.times) == len(shared.times) == 6
    assert fresh.failures == shared.failures == 0
    assert fresh.connections == 6 and shared.connections == 2
    assert Result(times=list(map(float, range(100, 0, -1)))).p95() == 95
