"""启动演示页面，或用 --all 在终端完成同样的三轮实验。"""

import argparse
import asyncio
import os
from collections.abc import AsyncGenerator
from contextlib import asynccontextmanager, suppress
from pathlib import Path

import httpx
from fastapi import HTTPException
from fastapi.responses import FileResponse

from app import (
    CALL_TIMEOUT,
    POOL_SIZE,
    TOTAL_TIMEOUT,
    USERS,
    ChatService,
    build_app,
)
from local_servers import MODEL_DELAY, build_model, serve
from records import ChatRound

QUESTION = "简单介绍一下 Python。"


# 这个客户端代表用户。它与 /chat 用来访问模型的客户端是分开的。
# 浏览器只发启动指令，不受浏览器对同一网址并发连接数的限制。
async def send_requests(base_url: str, run: ChatRound) -> None:
    async with httpx.AsyncClient(
        base_url=base_url, trust_env=False, timeout=TOTAL_TIMEOUT + 3
    ) as users:
        # 每个人都发一次独立的 POST /chat。超时也要等到客户端收到 504。
        async def ask_once() -> None:
            params = {"batch": str(run.origin), "message": QUESTION}
            response = await users.post("/chat", params=params)
            if response.status_code != 504:
                response.raise_for_status()

        # 第一批提问已经到达模型。这时再向同一个聊天服务要一句 pong。
        async def ping() -> None:
            await run.ready.wait()
            run.ping_start = run.now()
            response = await users.get("/ping")
            response.raise_for_status()
            run.ping_end = run.now()

        # 10 个任务一起启动，没人需要先等上一位读完回答。
        async with asyncio.TaskGroup() as group:
            for _ in range(USERS):
                group.create_task(ask_once())
            group.create_task(ping())


# 同一时间只接待一组实验，避免两个标签页的数据互相覆盖。
class Runner:
    def __init__(self, service: ChatService) -> None:
        self.service = service
        self.base_url = ""
        self.task: asyncio.Task[None] | None = None

    # 页面和终端都走这里。后台任务运行期间，页面可以继续获取进度。
    def start(self, number: int) -> ChatRound:
        if number not in (1, 2, 3):
            raise HTTPException(404, "只有第 1、2、3 轮实验")
        if self.task is not None and not self.task.done():
            raise HTTPException(409, "请等当前实验结束")
        run = ChatRound(number)
        self.service.current = run
        self.task = asyncio.create_task(self.execute(run))
        return run

    # 外层保护的是整个演示脚本，避免服务异常时页面一直等不到结果。
    async def execute(self, run: ChatRound) -> None:
        try:
            async with asyncio.timeout(TOTAL_TIMEOUT + 4):
                await send_requests(self.base_url, run)
        except Exception as exc:
            run.error = f"实验中断，请重新运行。{exc!r}"
        finally:
            run.finished = run.now()


# 先启动模型，再启动聊天接口。测试和终端模式让系统分配空闲端口。
@asynccontextmanager
async def experiment(
    port: int = 0,
    delay: float = MODEL_DELAY,
    call_timeout: float = CALL_TIMEOUT,
    total_timeout: float = TOTAL_TIMEOUT,
) -> AsyncGenerator[Runner]:
    limits = httpx.Limits(max_connections=POOL_SIZE)
    # 三轮复用这个池。HTTPX 自身的超时要长于本实验的业务期限。
    async with httpx.AsyncClient(
        limits=limits, timeout=TOTAL_TIMEOUT + 1, trust_env=False
    ) as client:
        service = ChatService(client, call_timeout, total_timeout)
        runner = Runner(service)
        app = build_app(service)

        # HTML 和接口同源，打开首页不会启动实验。
        @app.get("/", include_in_schema=False)
        async def home() -> FileResponse:
            return FileResponse(Path(__file__).with_name("index.html"))

        @app.post("/runs/{number}")
        async def start(number: int) -> dict[str, object]:
            return runner.start(number).snapshot()

        # 页面每次都读取真实时间点，轮询间隔不会影响记录精度。
        @app.get("/state")
        async def state() -> dict[str, object]:
            run = service.current
            if run is None:
                raise HTTPException(404, "请先开始一轮实验")
            return run.snapshot()

        async with serve(build_model(service, delay)) as model_url:
            client.base_url = model_url
            async with serve(app, port) as base_url:
                runner.base_url = base_url
                try:
                    yield runner
                finally:
                    if runner.task is not None and not runner.task.done():
                        runner.task.cancel()
                        await asyncio.gather(runner.task, return_exceptions=True)


# 终端保留所有时间点。对照相邻两列就能看出时间花在了哪里。
def report(run: ChatRound) -> None:
    def seconds(value: float | None) -> str:
        return "    —" if value is None else f"{value:5.3f}"

    if run.error:
        raise RuntimeError(run.error)
    print(f"\n第 {run.number} 轮  调用峰值 {run.peak()}  时间单位为秒")
    print("用户   进入   开始   模型收到  收到响应头  关闭响应  结束   HTTP")
    for t in run.turns:
        print(
            f" {t.user:02d}   {seconds(t.entered)}  {seconds(t.started)}"
            f"   {seconds(t.received)}     {seconds(t.headers)}"
            f"       {seconds(t.closed)}   {seconds(t.ended)}  {t.status}"
        )
    if run.ping_start is not None and run.ping_end is not None:
        ms = (run.ping_end - run.ping_start) * 1000
        print(f"/ping 耗时 {ms:.1f} ms，全部返回 {seconds(run.finished)} 秒")


# 不带参数时打开本地服务。--all 用同一套代码依次完成三轮。
async def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--all", action="store_true", help="在终端运行三轮")
    parser.add_argument("--port", type=int, default=8000, help="优先使用的页面端口")
    args = parser.parse_args()
    if os.getenv("LLM_MODE", "mock") != "mock":
        parser.error("本节只支持 LLM_MODE=mock")
    print("LLM_MODE=mock · 1 个工作进程 · HTTP/1.1")
    async with experiment(0 if args.all else args.port) as runner:
        if args.all:
            for number in (1, 2, 3):
                run = runner.start(number)
                if runner.task is not None:
                    await runner.task
                report(run)
        else:
            print(f"请打开 {runner.base_url}，按 Ctrl+C 退出", flush=True)
            await asyncio.Event().wait()


if __name__ == "__main__":
    with suppress(KeyboardInterrupt):
        asyncio.run(main())
