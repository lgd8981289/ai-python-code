"""沿用 2.1 的等待时间，在 chat() 暂停期间观察同一个协程对象。"""

import asyncio
import inspect
import os


# 甲发来一条消息。用上一节的异步等待模拟模型还没回复。
async def chat() -> None:
    question = "我这笔订单能换货吗？"
    print("开始处理", question)
    await asyncio.sleep(1.5)
    # 恢复后直接使用暂停前的局部变量，不需要重新接收用户消息。
    print("继续处理", question)


# 只创建一个 chat() 协程对象，分别在执行前、等待中和返回后观察它。
async def main() -> None:
    job = chat()
    print("调用后", inspect.getcoroutinestate(job))

    # 这个普通函数在事件循环所在的线程里运行，不会启动新线程。
    def observe() -> None:
        print("观察时", inspect.getcoroutinestate(job))

    # 把函数本身交给事件循环，约 0.2 秒后回来看一眼甲。
    loop = asyncio.get_running_loop()
    loop.call_later(0.2, observe)

    # 走到这里才开始执行 chat()。等它返回，主任务再接着往下走。
    await job
    print("返回后", inspect.getcoroutinestate(job))


# 直接从终端运行，无需 API 密钥或 FastAPI 服务。
if __name__ == "__main__":
    if os.getenv("LLM_MODE", "mock") != "mock":
        raise SystemExit("本节只支持本地实验，请设置 LLM_MODE=mock")
    print("LLM_MODE=mock")
    asyncio.run(main())
