# 按输入输出 Token 计算总账单，输出 Token 按 2 倍权重折算
def calculate_token_cost(prompt_tokens: int, completion_tokens: int) -> int:
    if prompt_tokens < 0 or completion_tokens < 0:
        raise ValueError("Token 数量不能为负数")
    return prompt_tokens + completion_tokens * 2


# 校验 API Key 格式并截取前 12 位，不合法时返回 None
def find_api_key_prefix(raw_key: str) -> str | None:
    if not raw_key.startswith("aihub_") or len(raw_key) < 12:
        return None
    # [:12] 是 Python 的切片写法，相当于截取前 12 个字符
    return raw_key[:12]


# def demo_bug() -> None:
#     # 错误 1：要求传整数 int，这里故意传了字符串
#     _ = calculate_token_cost("1000", 200)
#     # 错误 2：返回值可能是 None，没判空就直接调用字符串方法
#     prefix = find_api_key_prefix("bad_key")
#     _ = prefix.upper()


def demo_ok() -> None:
    cost = calculate_token_cost(320, 180)
    prefix = find_api_key_prefix("aihub_live_9876543210")
    # Python 三元表达式：条件成立用前面的值，否则用 else 后面的默认值
    safe_prefix = prefix.upper() if prefix is not None else "INVALID_KEY"
    print("折算计费 Token:", cost)
    print("Key 前缀:", safe_prefix)


# 只有直接运行当前文件时，才会执行这里（被别的文件 import 时不触发）
if __name__ == "__main__":
    demo_ok()
