"""观察函数和 chat() 共用一条线程，检查观察时协程是否真的暂停。"""

import asyncio

import pytest

from pause import main


# 只看同一次调用的状态和消息，避免把机器的计时精度当成调度依据。
def test_pause_and_resume(capsys: pytest.CaptureFixture[str]) -> None:
    asyncio.run(main())
    lines = capsys.readouterr().out.splitlines()
    assert lines == [
        "调用后 CORO_CREATED",
        "开始处理 我这笔订单能换货吗？",
        "观察时 CORO_SUSPENDED",
        "继续处理 我这笔订单能换货吗？",
        "返回后 CORO_CLOSED",
    ]
