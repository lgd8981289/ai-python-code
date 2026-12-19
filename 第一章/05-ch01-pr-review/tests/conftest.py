"""同一份业务用例可以指向不同实现，默认验收修复版。"""

import pytest

from pr_review import candidate, fixed
from pr_review.models import UsageParser


# pytest 会自动读取这个目录里的 conftest.py。下面的钩子给命令行增加 --impl 参数。
def pytest_addoption(parser: pytest.Parser) -> None:
    # 只接受两种版本名，不传参数时默认验收 fixed。
    parser.addoption("--impl", choices=["candidate", "fixed"], default="fixed")


# @pytest.fixture 让 pytest 在运行测试前准备数据。测试函数写上 service 参数就能拿到它。
# 默认每条测试单独创建服务，同一条测试里的两次提问才能复用这里创建的对象。
@pytest.fixture
def service(pytestconfig: pytest.Config) -> candidate.ChatService | fixed.ChatService:
    # pytestconfig 由 pytest 提供，从中读取刚才命令行选中的版本。
    if pytestconfig.getoption("impl") == "candidate":
        return candidate.ChatService()
    return fixed.ChatService()


# 和 service 读取同一个选项，避免用候选版服务搭配修复版的用量解析函数。
@pytest.fixture
def parse_usage(pytestconfig: pytest.Config) -> UsageParser:
    # 返回函数本身。等 DeepSeekMock 交出最后一段时才调用它。
    if pytestconfig.getoption("impl") == "candidate":
        return candidate.parse_usage
    return fixed.parse_usage
