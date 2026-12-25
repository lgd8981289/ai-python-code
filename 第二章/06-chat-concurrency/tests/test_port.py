"""同一台电脑上有别的服务在运行时，演示页面也应该能打开。"""

import asyncio
import socket

import httpx

from demo import experiment


# 用系统分配的端口复现冲突，不要求运行测试的人事先腾出 8000。
def test_busy_port_uses_another_local_port() -> None:
    async def check() -> None:
        with socket.socket() as occupied:
            occupied.bind(("127.0.0.1", 0))
            occupied.listen()
            port = occupied.getsockname()[1]

            async with experiment(port=port) as runner:
                # 访问脚本实际给出的地址，不能误连到原来的服务。
                assert runner.base_url != f"http://127.0.0.1:{port}"
                async with httpx.AsyncClient(
                    base_url=runner.base_url, trust_env=False
                ) as user:
                    assert (await user.get("/")).status_code == 200
                    assert (await user.get("/ping")).json() == {"message": "pong"}

    asyncio.run(check())
