"""用三个小任务检查原来的两个许可，避免直接查看信号量的私有字段。"""

import asyncio


# 三项任务都申请过之后再检查谁进去了。每项进去后都等脚本单独放行。
async def check_slots(slots: asyncio.Semaphore) -> list[str]:
    attempted = [asyncio.Event() for _ in range(3)]
    entered = [asyncio.Event() for _ in range(3)]
    leave = [asyncio.Event() for _ in range(3)]
    events: list[str] = []

    # set() 不会挂起任务。接下来要么直接拿到许可，要么停在申请许可处。
    async def probe(i: int) -> None:
        attempted[i].set()
        async with slots:
            events.append(f"{i + 1} 进入")
            entered[i].set()
            await leave[i].wait()
        events.append(f"{i + 1} 退出")

    # 依次启动，前两项在里面停住，第三项此时必须进不去。
    async with asyncio.timeout(2), asyncio.TaskGroup() as group:
        for i in range(3):
            group.create_task(probe(i))
            await attempted[i].wait()
        if not entered[0].is_set() or not entered[1].is_set():
            raise AssertionError("两个名额没还齐")
        if entered[2].is_set():
            raise AssertionError("第三项也进去了，多还了许可")

        # 只放走第一项，第二项继续占着名额。第三项应接着进入。
        leave[0].set()
        await entered[2].wait()
        leave[1].set()
        leave[2].set()
    return events
