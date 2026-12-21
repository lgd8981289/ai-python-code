"""2.2 在同一条线程上观察查订单和 ping() 的执行顺序。"""

import argparse
import asyncio
import inspect
import os

from timeline import Timeline


# 每轮单独启动一次。两个函数共用本轮的订单通知和日志，不需要启动服务。
async def main(case: str) -> Timeline:
    timeline = Timeline()
    ready = asyncio.Event()

    # ready 和 mixed 都模拟同一笔订单已经在内存里，后面照样调用 wait()。
    if case in ("ready", "mixed"):
        ready.set()

    # 甲问能否换货。前三轮查到订单就结束，最后一轮再等模型回答。
    async def chat() -> str:
        log("开始查订单")
        order = await get_order()
        log(f"拿到订单 {order}")
        if case == "mixed":
            log("开始等模型")
            reply = await ask_model(order)
            log("拿到模型回答")
            return reply
        return order

    # 乙只做健康检查。记在第一行，便于判断事件循环何时开始执行它。
    async def ping() -> str:
        log("进入 ping()")
        return "pong"

    # 操作同一个 Event。订单还没到就安排一次通知，已经到了就直接读。
    async def get_order() -> str:
        if not ready.is_set():
            # 在下一轮事件循环模拟订单返回。即使删掉乙，甲也能拿到订单。
            asyncio.get_running_loop().call_soon(deliver_order)
        log(f"调用 wait() 前 ready={ready.is_set()}")
        await ready.wait()
        log("wait() 返回")
        return "A1024"

    # set() 唤醒正在等待的甲。紧接着记一次，看看此时 chat() 有没有恢复。
    def deliver_order() -> None:
        ready.set()
        log("已执行 ready.set()")

    # 每行都记录同一个 chat 协程的状态，哪怕当时执行的是乙或订单回调。
    def log(message: str) -> None:
        timeline.record(message, inspect.getcoroutinestate(job))

    # 这时只拿到协程对象。保留它才能在后面多次观察它的状态。
    job = chat()
    log("已调用 chat()")

    if case == "serial":
        # 主任务先等甲结束，再调用 ping()。甲暂停时，乙还没开始排队。
        result = await job
        pong = await ping()
    else:
        # 创建两个任务以后再等结果，用任务名区分日志来自谁。
        a = asyncio.create_task(job, name="甲")
        b = asyncio.create_task(ping(), name="乙")
        log("已创建甲、乙两个任务")
        result = await a
        pong = await b

    # 两种写法都能拿到正确结果。光看这一行，发现不了顺序上的差别。
    log(f"收到 {result} 和 {pong}")
    return timeline


# 模拟交给模型处理订单后的网络等待。测试只检查顺序，不依赖等待时长。
async def ask_model(order: str) -> str:
    await asyncio.sleep(0.01)
    return f"{order} 的模拟回答"


# 只允许本地演示。每次选择一轮，避免提前看到下一轮的执行顺序。
if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("case", choices=("serial", "pending", "ready", "mixed"))
    parser.add_argument("--states", action="store_true", help="显示 chat() 的协程状态")
    args = parser.parse_args()
    if os.getenv("LLM_MODE", "mock") != "mock":
        parser.error("本节只支持本地实验，请设置 LLM_MODE=mock")
    print(f"LLM_MODE=mock  {args.case}")
    run = asyncio.run(main(args.case))
    run.show(states=args.states)
