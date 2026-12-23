"""两个只监听本机随机端口的服务。只有模拟上游人为放慢响应。"""

import json
import socket
import time
from collections.abc import Generator
from contextlib import contextmanager
from dataclasses import dataclass, field
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from threading import Event, Thread

import uvicorn
from fastapi import FastAPI

from trace_log import Trace

# 虚构的订单信息与答复，不依赖真实订单、供应商或商家售后规则。
ORDER_ID = "A1024"
QUESTION = "我这笔订单能换货吗？"
ORDER = f"{ORDER_ID} 已签收 3 天"
REPLY = f"订单 {ORDER_ID} 可以申请换货。"


# 由模拟上游通知客户端。通知发生在收到请求之后，不依赖聊天服务的事件循环。
@dataclass
class Upstream:
    order_delay: float = 1.0
    model_delay: float = 1.5
    order_received: Event = field(default_factory=Event)
    model_received: Event = field(default_factory=Event)


# 在独立线程中提供订单与模型两个 HTTP 接口。每次实验各用一个新实例。
@contextmanager
def mock_upstream(upstream: Upstream, trace: Trace) -> Generator[str]:
    class Handler(BaseHTTPRequestHandler):
        # 同步 SDK 和异步客户端都访问这里，数据和延迟保持一致。
        def do_GET(self) -> None:
            if self.path != f"/orders/{ORDER_ID}":
                self.send_error(404)
                return
            trace.record("order.received")
            upstream.order_received.set()
            time.sleep(upstream.order_delay)
            trace.record("order.sending")
            self.respond(ORDER)

        # 先核实甲的问题和订单确实传了过来，再模拟等待模型回答。
        def do_POST(self) -> None:
            if self.path != "/model":
                self.send_error(404)
                return
            data = self.rfile.read(int(self.headers["Content-Length"]))
            if json.loads(data) != {"question": QUESTION, "order": ORDER}:
                self.send_error(400)
                return
            trace.record("model.received")
            upstream.model_received.set()
            time.sleep(upstream.model_delay)
            trace.record("model.sending")
            self.respond(REPLY)

        # 两个端点都只返回一小段 UTF-8 文本，省去模型协议和流式解析。
        def respond(self, text: str) -> None:
            body = text.encode()
            self.send_response(200)
            self.send_header("Content-Type", "text/plain; charset=utf-8")
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)

        # 隐藏默认访问日志，保留本轮时间线和 asyncio 自己输出的告警。
        def log_message(self, format: str, *args: object) -> None:
            pass

    with ThreadingHTTPServer(("127.0.0.1", 0), Handler) as server:
        thread = Thread(target=server.serve_forever, args=(0.05,), daemon=True)
        thread.start()
        try:
            yield f"http://127.0.0.1:{server.server_port}"
        finally:
            server.shutdown()
            thread.join()


# 只运行一个 Uvicorn 实例。独立线程执行客户端，不与服务端共用事件循环。
@contextmanager
def chat_service(app: FastAPI) -> Generator[str]:
    config = uvicorn.Config(
        app, loop="asyncio", http="h11", workers=1, log_level="warning", log_config=None
    )
    server = uvicorn.Server(config)
    with socket.socket() as sock:
        sock.bind(("127.0.0.1", 0))
        port = sock.getsockname()[1]
        thread = Thread(target=server.run, args=([sock],), daemon=True)
        thread.start()
        try:
            # 在给定的时间里等待 Uvicorn 就绪，避免把启动时间算给 /ping。
            deadline = time.monotonic() + 10
            while not server.started:
                if not thread.is_alive() or time.monotonic() > deadline:
                    raise RuntimeError("本地聊天服务启动失败")
                time.sleep(0.01)
            yield f"http://127.0.0.1:{port}"
        finally:
            server.should_exit = True
            thread.join(timeout=10)
            if thread.is_alive():
                raise RuntimeError("本地聊天服务没有按时退出")
