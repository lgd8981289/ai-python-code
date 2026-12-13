import pytest

from my_python_demo.demo import calculate_token_cost, find_api_key_prefix


def test_billing_and_key() -> None:
    # 故意把输入 320、输出 180 传反，验证 pytest 能拦住算错账
    assert calculate_token_cost(180, 320) == 680
    assert find_api_key_prefix("aihub_live_12345678") == "aihub_live_1"
    assert find_api_key_prefix("bad_key") is None

    # 预期传入负数时必须抛出 ValueError，没抛错算测试失败
    with pytest.raises(ValueError):
        calculate_token_cost(-1, 10)
