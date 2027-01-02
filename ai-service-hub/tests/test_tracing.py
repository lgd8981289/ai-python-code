"""并发日志追踪对照：全局变量串号与 contextvars 任务隔离。"""

import asyncio
from typing import Any, cast

import structlog


def test_contextvars_isolation() -> None:
    # 捕获日志用的列表，方便直接打印并在最后逐条核对 request_id。
    bad_logs: list[dict[str, str]] = []
    # 反例故意用所有协程共享的变量，模拟把请求编号存成全局状态的写法。
    current_request_id = ""

    async def broken_flow() -> None:
        nonlocal current_request_id
        # 两个事件只用来固定暂停和恢复顺序，不靠 sleep 碰运气。
        paused = asyncio.Event()
        overwritten = asyncio.Event()

        async def zhangsan() -> None:
            nonlocal current_request_id
            # 张三进入处理时把全局变量改成自己的编号。
            current_request_id = "req-zhangsan"
            bad_logs.append({"user": "张三", "step": "开始", "rid": current_request_id})
            # 通知李四可以进来，自己挂起等待响应或下游返回。
            paused.set()
            await overwritten.wait()
            # 恢复后全局变量已经被李四改写，张三的收尾日志记成了别人的编号。
            bad_logs.append({"user": "张三", "step": "结束", "rid": current_request_id})

        async def lisi() -> None:
            nonlocal current_request_id
            await paused.wait()
            # 李四在张三挂起期间进来，覆盖了同一份全局变量。
            current_request_id = "req-lisi"
            bad_logs.append({"user": "李四", "step": "开始", "rid": current_request_id})
            bad_logs.append({"user": "李四", "step": "结束", "rid": current_request_id})
            overwritten.set()

        await asyncio.gather(zhangsan(), lisi())

    asyncio.run(broken_flow())
    print("\n[反例 · 全局变量]")
    for item in bad_logs:
        print(f"  {item['user']} {item['step']} request_id={item['rid']}")
    # 张三开始时还是 req-zhangsan，恢复后却被李四覆盖成 req-lisi。
    assert bad_logs[0]["rid"] == "req-zhangsan"
    assert bad_logs[-1] == {"user": "张三", "step": "结束", "rid": "req-lisi"}

    async def isolated_flow() -> list[dict[str, Any]]:
        paused = asyncio.Event()
        overwritten = asyncio.Event()
        # 用独立捕获器并挂载 merge_contextvars，不改动全局 structlog 配置。
        with structlog.testing.capture_logs(
            processors=[structlog.contextvars.merge_contextvars]
        ) as logs:
            log = structlog.get_logger()

            async def zhangsan() -> None:
                # 进入新任务先清掉遗留上下文，再绑定当前请求的编号。
                structlog.contextvars.clear_contextvars()
                structlog.contextvars.bind_contextvars(request_id="req-zhangsan")
                try:
                    log.info("开始", user="张三")
                    paused.set()
                    await overwritten.wait()
                    # await 切换回来时，asyncio 会恢复张三这个 Task 自己的上下文。
                    log.info("结束", user="张三")
                finally:
                    structlog.contextvars.clear_contextvars()

            async def lisi() -> None:
                await paused.wait()
                # 李四绑定自己的编号，只改当前 Task 的上下文副本，不影响张三。
                structlog.contextvars.clear_contextvars()
                structlog.contextvars.bind_contextvars(request_id="req-lisi")
                try:
                    log.info("开始", user="李四")
                    log.info("结束", user="李四")
                    overwritten.set()
                finally:
                    structlog.contextvars.clear_contextvars()

            await asyncio.gather(zhangsan(), lisi())
        return cast(list[dict[str, Any]], logs)

    good_logs = asyncio.run(isolated_flow())
    print("\n[对照 · structlog.contextvars]")
    for item in good_logs:
        print(f"  {item['user']} {item['event']} request_id={item['request_id']}")
    # 两条流各自保留自己的 request_id，不会因为挂起和切换互相覆盖。
    assert [x["request_id"] for x in good_logs if x["user"] == "张三"] == [
        "req-zhangsan",
        "req-zhangsan",
    ]
    assert [x["request_id"] for x in good_logs if x["user"] == "李四"] == [
        "req-lisi",
        "req-lisi",
    ]
