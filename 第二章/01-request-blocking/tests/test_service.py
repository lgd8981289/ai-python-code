"""多次访问同一应用，检查回答隔离、提前退出和请求结束后的池子状态。"""

from collections.abc import Iterator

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
    assert "只读第一段" in client.get("/").text
    assert client.get("/stats").json() == {"active": 0, "borrowed": 0, "returned": 0}


# 健康检查独立于聊天接口，便于排除模型和连接池的影响。
def test_ping_never_borrows_a_connection(client: TestClient) -> None:
    assert client.get("/ping").json() == {"message": "pong"}
    assert client.get("/stats").json() == {"active": 0, "borrowed": 0, "returned": 0}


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
