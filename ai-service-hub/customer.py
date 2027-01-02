"""模拟售后系统的后端。只发送一次提问，随后按业务结果编号查账。

默认本地模拟（LLM_MODE=mock）。换 --fault 即可对照正常、主模型拒绝、首句后中断。
"""

import argparse
import json
import os
from uuid import uuid4

import httpx


# 应用只认识 smart-chat。选择哪个上游是平台的事。
def ask(client: httpx.Client, fault: str) -> None:
    # stream=True 用 SSE 一段段返回正文；messages 最后一条必须是 user。
    # mock_fault 是本地模拟实验的开关：none 正常、500 主模型拒绝、interrupt 首句后中断。
    body = {
        "model": "smart-chat",
        "messages": [{"role": "user", "content": "客户说机器显示 E17，帮我写两句话。"}],
        "stream": True,
        "mock_fault": fault,
    }
    # 幂等键标识一笔业务：同键重发沿用原操作，不重复扣费。这里只问一次，每次新建。
    # with 负责在流读完后关闭这份响应，底层连接还能留给后面的请求复用。
    with client.stream(
        "POST", "/chat/completions", json=body, headers={"Idempotency-Key": uuid4().hex}
    ) as response:
        # 鉴权失败等请求级错误在这里抛出。主模型 500 由平台换备用，不会走到这里。
        response.raise_for_status()
        # 按业务编号查账。同一操作重发沿用编号，每次入站请求另有自己的请求编号。
        rid = response.headers["X-Operation-ID"]
        print(f"业务编号 {rid}")
        print(f"\n临时的 Content-Type: {response.headers['content-type']}")
        # 逐行读 SSE。空行和保活注释不以 data: 开头，直接跳过。
        for line in response.iter_lines():
            print(f"\n临时的 line: {line}", flush=True)
            if not line.startswith("data:"):
                continue
            # 去掉 data: 前缀；[DONE] 是正常结束标记，break 直接跳出这个 for。
            data = line[5:].strip()
            if data == "[DONE]":
                break
            value = json.loads(data)
            # HTTP 200 不代表回答完成：上游中断时，平台在流里补一条 error 事件。
            if "error" in value:
                print("\n" + value["error"]["message"], end="")
                break
            # 正常片段在 choices[0].delta.content，可能是空串；flush 才有逐字效果。
            print(value["choices"][0]["delta"].get("content", ""), end="", flush=True)
    print()
    # 流结束后再查业务结果：每次模型尝试都记在这个编号下，两次尝试也只结算一笔。
    detail = client.get("/requests/" + rid)
    detail.raise_for_status()
    item = detail.json()
    # model 是这次尝试的上游（primary 主模型、backup 备用），result 是这次尝试的结果。
    for attempt in item["attempts"]:
        print(attempt["model"], attempt["result"])
    # 缺用量的业务先冻结预留额度等待核对，这时还没有结算积分。
    if item["state"] == "pending_reconcile":
        print(item["end_reason"], item["state"], "缺少用量，等待核对")
    else:
        print(item["end_reason"], item["state"], "本次结算", item["cost"], "积分")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    # 三档故障对应 README 的三组实验：正常、主模型接单前拒绝、首句后中断。
    parser.add_argument("--fault", choices=["none", "500", "interrupt"], default="none")
    # 默认端口与 Nginx 网关一致；平台换了端口（如 showcase.py）时用 --port 指定。
    parser.add_argument("--port", type=int, default=8310)
    args = parser.parse_args()
    # 默认密钥是本地演示预置的应用凭据，只用于本机实验。
    key = os.getenv("HUB_KEY", "demo-support")
    # 复用同一个客户端，退出 with 时统一关闭连接池。
    with httpx.Client(
        # 业务接口都在 /v1 下；Authorization 携带应用凭据，平台据此识别企业与应用。
        base_url=f"http://127.0.0.1:{args.port}/v1",
        headers={"Authorization": f"Bearer {key}"},
        # 不读取系统代理，避免访问本机回环地址时被代理软件接管。
        trust_env=False,
        timeout=30,
    ) as client:
        ask(client, args.fault)
