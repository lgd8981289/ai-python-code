"""2.3 用两个独立的 HTTP 客户端访问同一个 FastAPI 工作进程。"""

import argparse
import logging
import os
import time
from concurrent.futures import ThreadPoolExecutor
from threading import Event

import httpx

from app import Mode, build_app
from local_servers import (
    ORDER,
    ORDER_ID,
    QUESTION,
    REPLY,
    Upstream,
    chat_service,
    mock_upstream,
)
from trace_log import Trace


# 甲单独占用一个客户端，乙发请求不必等甲归还连接。
def ask(client: httpx.Client, trace: Trace) -> None:
    trace.record("chat.send")
    response = client.post("/chat", params={"order_id": ORDER_ID, "question": QUESTION})
    trace.record("chat.done")
    response.raise_for_status()
    if response.json() != {"order": ORDER, "reply": REPLY}:
        raise ValueError("甲收到的订单或回答与预期不符")


# 乙在同一客户端上依次做三次探测。计时包括进入路由之前的等待。
def ping(client: httpx.Client, probe: str, trace: Trace) -> None:
    trace.record(f"{probe}.send")
    response = client.get("/ping", params={"probe": probe})
    trace.record(f"{probe}.done")
    response.raise_for_status()
    if response.json() != {"message": "pong"}:
        raise ValueError("乙未收到 pong")


# 等模拟上游确认收到甲的请求。再等一小段时间，让乙落在该次等待的中间。
def wait_for_phase(received: Event, offset: float) -> None:
    if not received.wait(timeout=8):
        raise RuntimeError("模拟上游没有收到请求，请检查聊天服务日志")
    time.sleep(offset)


# 每轮使用同一笔订单。可缩短上游延迟供测试使用，正文统一用默认参数。
def run(
    mode: Mode,
    *,
    debug: bool = False,
    upstream: Upstream | None = None,
    offset: float = 0.2,
) -> Trace:
    trace = Trace()
    upstream = upstream or Upstream()
    with mock_upstream(upstream, trace) as url:
        app = build_app(url, mode, debug, trace)
        with (
            chat_service(app) as base,
            httpx.Client(base_url=base, timeout=10, trust_env=False) as a,
            httpx.Client(base_url=base, timeout=10, trust_env=False) as b,
            ThreadPoolExecutor(max_workers=1) as sender,
        ):
            # 先建立连接，再测乙单独访问的耗时。后面仍复用乙的连接。
            ping(b, "warmup", trace)
            ping(b, "alone", trace)
            chat = sender.submit(ask, a, trace)
            wait_for_phase(upstream.order_received, offset)
            # 订单服务仍在等。由客户端线程采样，不依赖事件循环执行诊断代码。
            if debug:
                trace.sample_loop()
            ping(b, "first", trace)
            wait_for_phase(upstream.model_received, offset)
            ping(b, "second", trace)
            chat.result()

    # 若本机暂停、休眠等导致探测错过上游等待，拒绝拿这次结果作对比。
    for phase, probe in (("order", "first"), ("model", "second")):
        sent = trace.marks[f"{probe}.send"].timestamp
        if not (
            trace.marks[f"{phase}.received"].timestamp
            < sent
            < trace.marks[f"{phase}.sending"].timestamp
        ):
            raise RuntimeError(f"{probe} 错过了 {phase} 的等待区间，请重跑")
    return trace


# 左侧统一以甲发出请求为零点。客户端耗时与服务端各段耗时分开计算。
def show(trace: Trace, debug: bool) -> None:
    print(f"单独访问 /ping：{trace.ms('alone.send', 'alone.done'):.1f} ms")
    client = {
        "chat.send": "[甲] 发出 /chat",
        "first.send": "[乙1] 发出 /ping",
        "first.done": "[乙1] 收到 pong",
        "second.send": "[乙2] 发出 /ping",
        "second.done": "[乙2] 收到 pong",
        "chat.done": "[甲] 收到回答",
    }
    server = {
        "order.start": "[服务端] 开始查订单",
        "order.end": "[服务端] 拿到订单",
        "model.start": "[服务端] 开始等模型",
        "model.end": "[服务端] 拿到模型回答",
        "first.enter": "[服务端] 乙1 进入 ping()",
        "second.enter": "[服务端] 乙2 进入 ping()",
    }
    if debug:
        mark = trace.marks["order.start"]
        print(f"聊天服务 PID={mark.pid}  事件循环线程={mark.thread}")
        if "sdk.start" in trace.marks:
            print(f"同步订单 SDK 线程={trace.marks['sdk.start'].thread}")
    labels = client | server if debug else client
    for event in trace.marks:
        if event in labels:
            print(f"{trace.ms('chat.send', event):7.1f} ms  {labels[event]}")
    for name, label in (("first", "乙1"), ("second", "乙2"), ("chat", "甲")):
        duration = trace.ms(f"{name}.send", f"{name}.done")
        print(f"{label} 耗时 {duration:.1f} ms")
    if debug:
        print(f"查订单耗时 {trace.ms('order.start', 'order.end'):.1f} ms")
        print(f"等模型耗时 {trace.ms('model.start', 'model.end'):.1f} ms")
        print("乙1 发出前，事件循环线程的调用栈（只看 app.py）")
        print("\n".join(trace.stack) or "这次采样没有执行到 app.py")
    print(f"已核对订单和回答：{ORDER} / {REPLY}")


# 固定使用本地模拟，debug 只影响服务端诊断和日志展示。
if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("mode", choices=["before", "thread", "async"])
    parser.add_argument("--debug", action="store_true", help="显示服务端时间线与慢回调")
    args = parser.parse_args()
    if os.getenv("LLM_MODE", "mock") != "mock":
        parser.error("本节仅提供本地实验，请设置 LLM_MODE=mock")
    logging.basicConfig(level=logging.WARNING)
    print(f"LLM_MODE=mock  mode={args.mode}  debug={args.debug}", flush=True)
    show(run(args.mode, debug=args.debug), args.debug)
