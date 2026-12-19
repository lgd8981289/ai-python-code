"""多次访问同一应用，检查回答隔离、提前退出和请求结束后的池子状态。"""

import asyncio
from collections.abc import Iterator
from typing import Literal

import pytest
from fastapi.testclient import TestClient

from service_lab import app as server
from service_lab.pool import UpstreamConnectionPool


# 每条测试用一个新池，同一条测试里的所有请求共用它。
@pytest.fixture
def client(monkeypatch: pytest.MonkeyPatch) -> Iterator[TestClient]:
    monkeypatch.setattr(server, "pool", UpstreamConnectionPool(max_size=3))
    with TestClient(server.app) as browser:
        yield browser


# 刷新页面和查询统计数据都不应调用大模型。
def test_open_page_without_a_chat(client: TestClient) -> None:
    page = client.get("/").text
    assert "只读第一段" in page
    assert "运行两轮对照" in page
    assert client.get("/stats").json() == {"active": 0, "borrowed": 0, "returned": 0}


# 健康检查独立于聊天接口，便于排除模型和连接池的影响。
def test_ping_never_borrows_a_connection(client: TestClient) -> None:
    assert client.get("/ping").json() == {"message": "pong"}
    assert client.get("/stats").json() == {"active": 0, "borrowed": 0, "returned": 0}


# 参数值拼错时，FastAPI 应在进入 chat() 之前拒绝这次请求。
def test_invalid_wait_mode(client: TestClient) -> None:
    assert client.post("/chat?wait=other").status_code == 422
    assert client.get("/stats").json()["borrowed"] == 0


# 第二次读取应有独立的三段回答，池子的借还记录却能接着累计。
def test_two_requests_share_only_the_pool(client: TestClient) -> None:
    first = client.post("/chat?stop=true").json()
    second = client.post("/chat").json()
    assert len(first["chunks"]) == 1
    assert first["chunks"][0].startswith("[conn-1]")
    assert first["active"] == 0
    assert first["borrowed"] == first["returned"] == 1
    assert len(second["chunks"]) == 3
    assert all(part.startswith("[conn-2]") for part in second["chunks"])
    assert second["active"] == 0
    assert second["borrowed"] == second["returned"] == 2
    client.get("/")
    assert client.get("/stats").json() == {"active": 0, "borrowed": 2, "returned": 2}


# 重演 1.3 中前三个人只看一段的场景，再验证第 4 个用户能读完。
def test_fourth_user_can_finish(client: TestClient) -> None:
    for number in range(1, 4):
        response = client.post("/chat?stop=true")
        assert response.status_code == 200
        assert response.json()["active"] == 0
        assert response.json()["returned"] == number
    fourth = client.post("/chat")
    assert fourth.status_code == 200
    assert len(fourth.json()["chunks"]) == 3
    assert client.get("/stats").json() == {"active": 0, "borrowed": 4, "returned": 4}


# 直接在同一个事件循环里运行两个处理函数，排除浏览器和网络耗时。
# 本测试关心乙执行时甲有没有结束。真实 HTTP 收包顺序另用页面观察。
@pytest.mark.parametrize(
    ("mode", "chat_finished"), [("blocking", True), ("async", False)]
)
def test_can_ping_while_chat_waits(
    mode: Literal["blocking", "async"],
    chat_finished: bool,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    pool = UpstreamConnectionPool(max_size=3)
    monkeypatch.setattr(server, "pool", pool)

    async def run_pair() -> None:
        # 先把甲排进队列。sleep(0) 让测试暂停一次，给甲先开始的机会。
        first = asyncio.create_task(server.chat(wait=mode))
        await asyncio.sleep(0)
        # 阻塞时直到甲返回才能走到这里。异步等待时，甲还没开始借连接。
        assert await server.ping() == {"message": "pong"}
        assert first.done() is chat_finished
        assert pool.total_acquired == (1 if chat_finished else 0)

        # 等甲真正返回再结束测试，不能只顾着检查乙就取消甲的任务。
        reply = await first
        chunks = reply["chunks"]
        assert isinstance(chunks, list) and len(chunks) == 3
        assert pool.total_acquired == pool.total_released == 1
        assert pool.active_count == 0

    asyncio.run(run_pair())
