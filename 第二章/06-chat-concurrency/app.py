"""从这里看 /chat 怎样复用客户端、等待名额、处理超时。"""

import asyncio

import httpx
from fastapi import FastAPI, HTTPException

from records import ChatRound, Turn

# 三轮使用同样的连接池大小、调用期限和总期限。
USERS = 10
POOL_SIZE = 10
CALL_TIMEOUT = 2.2
TOTAL_TIMEOUT = 9.0


# 一个工作进程共用一个 HTTPX 异步客户端。demo.py 负责启动和关闭它。
class ChatService:
    def __init__(
        self,
        client: httpx.AsyncClient,
        call_timeout: float = CALL_TIMEOUT,
        total_timeout: float = TOTAL_TIMEOUT,
    ) -> None:
        self.client = client
        self.call_timeout = call_timeout
        self.total_timeout = total_timeout
        self.current: ChatRound | None = None

    # 拿到名额后才来这里。超时会打断读取，退出 stream 时关闭这次响应。
    async def call_model(self, run: ChatRound, turn: Turn, message: str) -> str:
        turn.started = run.now()
        response = None
        try:
            async with asyncio.timeout(self.call_timeout):
                async with self.client.stream(
                    "POST", "/generate", json={"user": turn.user, "message": message}
                ) as response:
                    turn.headers = run.now()
                    response.raise_for_status()
                    await response.aread()
                    return response.text
        finally:
            # 即使没有读完正文，也要核对实际的响应对象是否已经关闭。
            if response is not None and response.is_closed:
                turn.closed = run.now()

    # 第一轮没有名额限制。后两轮在发 HTTP 请求之前等名额。
    async def ask(self, run: ChatRound, turn: Turn, message: str) -> str:
        if run.slots is None:
            return await self.call_model(run, turn, message)

        async with run.slots:
            return await self.call_model(run, turn, message)


# 两个接口由同一个工作进程处理。/ping 不需要借用模型连接或名额。
def build_app(service: ChatService) -> FastAPI:
    app = FastAPI(title="大模型对话并发实验")

    @app.get("/ping")
    async def ping() -> dict[str, str]:
        return {"message": "pong"}

    # 实验脚本给这一轮的 10 个请求带上相同的批次标识。
    # 由此避免手动刷接口时把另一批请求混进时间轴。
    @app.post("/chat")
    async def chat(batch: str, message: str) -> dict[str, int | str]:
        run = service.current
        if (
            run is None
            or batch != str(run.origin)
            or run.finished is not None
            or len(run.turns) >= USERS
        ):
            raise HTTPException(409, "请从实验页面发起新一轮提问")

        turn = Turn(len(run.turns) + 1, run.now())
        run.turns.append(turn)
        # 外层从排队开始计时。内层只管一次模型调用。
        total = asyncio.timeout(service.total_timeout)
        try:
            async with total:
                answer = await service.ask(run, turn, message)
            turn.status = 200
            return {"user": turn.user, "answer": answer}
        except TimeoutError as exc:
            # 如果曾拿到名额，退出 ask 时就已经归还了。
            turn.status = 504
            turn.reason = "请求总超时" if total.expired() else "模型调用超时"
            raise HTTPException(504, turn.reason) from exc
        except httpx.HTTPError as exc:
            turn.status = 502
            turn.reason = "模型请求失败"
            raise HTTPException(502, turn.reason) from exc
        finally:
            turn.ended = run.now()

    return app
