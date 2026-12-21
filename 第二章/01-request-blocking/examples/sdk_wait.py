"""2.1 选读。用同步、异步 SDK 向本地模型服务发 HTTP 请求。"""

import json
import time
from collections.abc import AsyncGenerator
from concurrent.futures import ThreadPoolExecutor
from contextlib import asynccontextmanager
from http.server import BaseHTTPRequestHandler, HTTPServer
from threading import Event, Thread

from fastapi import FastAPI
from fastapi.testclient import TestClient
from openai import (
    AsyncOpenAI,
    DefaultAsyncHttpx2Client,
    DefaultHttpx2Client,
    OpenAI,
)
from openai.types.chat import ChatCompletionMessageParam

from service_lab.app import ping

# 上游收到甲的请求后再通知乙，避免把 SDK 的初始化时间算进去。
request_received = Event()
ANSWER = "可以在订单详情页申请开票。"


# 两轮共用一个 FastAPI 应用。只换调用模型的写法，乙仍用原来的 ping()。
def build_app(base_url: str, events: list[str]) -> FastAPI:
    # 显式指定回环地址、占位密钥，禁用系统代理，不调用外部模型。
    client = OpenAI(
        base_url=base_url,
        api_key="mock",
        max_retries=0,
        timeout=5,
        http_client=DefaultHttpx2Client(trust_env=False),
    )
    async_client = AsyncOpenAI(
        base_url=base_url,
        api_key="mock",
        max_retries=0,
        timeout=5,
        http_client=DefaultAsyncHttpx2Client(trust_env=False),
    )

    # 退出 TestClient 时，先关闭两个客户端，再结束事件循环。
    @asynccontextmanager
    async def lifespan(app: FastAPI) -> AsyncGenerator[None, None]:
        with client:
            async with async_client:
                yield

    app = FastAPI(lifespan=lifespan)

    # 参数 use_async 只用来切换演示版本。两轮都读完整回答。
    @app.post("/chat")
    async def chat(question: str, use_async: bool = False) -> dict[str, str | None]:
        messages: list[ChatCompletionMessageParam] = [
            {"role": "user", "content": question}
        ]
        if not use_async:
            # 直接照搬同步脚本。等响应的过程中，事件循环也被卡住。
            response = client.chat.completions.create(
                model="deepseek-flash", messages=messages
            )
        else:
            # 改用异步客户端，等网络数据时可以调度乙。
            response = await async_client.chat.completions.create(
                model="deepseek-flash", messages=messages
            )

        events.append("answer")
        print("[甲] 拿到模型回答", response.choices[0].message.content)
        return {"answer": response.choices[0].message.content}

    # 在处理函数里记顺序，避免用两个客户端收到响应的先后来推断。
    @app.get("/ping")
    async def check() -> dict[str, str]:
        events.append("ping")
        return await ping()

    return app


# 模拟上游独占一条线程。只有这里放慢响应，聊天路由里没有 sleep。
class LocalModel(BaseHTTPRequestHandler):
    # SDK 发来标准的对话请求，按相同格式返回一条固定消息。
    def do_POST(self) -> None:
        if self.path != "/chat/completions":
            self.send_error(404)
            return
        body = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
        request_received.set()
        time.sleep(1.5)
        data = {
            "id": "mock-1",
            "object": "chat.completion",
            "created": int(time.time()),
            "model": body["model"],
            "choices": [
                {
                    "index": 0,
                    "message": {"role": "assistant", "content": ANSWER},
                    "finish_reason": "stop",
                }
            ],
        }
        reply = json.dumps(data).encode()
        self.send_response(200)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(reply)))
        self.end_headers()
        self.wfile.write(reply)

    # 隐去 HTTP 服务的访问日志，方便对照甲和乙的位置。
    def log_message(self, format: str, *args: object) -> None:
        pass


# 同一 TestClient 上下文内的请求共用一个事件循环。
def compare(base_url: str) -> None:
    events: list[str] = []
    app = build_app(base_url, events)
    with TestClient(app) as browser, ThreadPoolExecutor(max_workers=1) as caller:
        for use_async in (False, True):
            print("异步客户端" if use_async else "同步客户端")
            events.clear()
            request_received.clear()
            params = {"question": "怎么开发票？", "use_async": use_async}
            # 在调用方另开线程发甲的请求，不能等甲完成后才发乙。
            chat = caller.submit(browser.post, "/chat", params=params)
            if not request_received.wait(timeout=5):
                raise RuntimeError("本地模型服务未收到甲的请求")
            print("[乙] 发出 /ping 请求")
            health = browser.get("/ping")
            answer = chat.result()
            assert health.status_code == answer.status_code == 200
            assert health.json() == {"message": "pong"}
            assert answer.json() == {"answer": ANSWER}
            expected = ["ping", "answer"] if use_async else ["answer", "ping"]
            assert events == expected, events


# 临时端口由系统分配，不占用页面实验的 8000 端口。
def main() -> None:
    print("LLM_MODE=mock")
    with HTTPServer(("127.0.0.1", 0), LocalModel) as upstream:
        thread = Thread(target=upstream.serve_forever, daemon=True)
        thread.start()
        try:
            compare(f"http://127.0.0.1:{upstream.server_port}")
        finally:
            upstream.shutdown()
            thread.join()


if __name__ == "__main__":
    main()
