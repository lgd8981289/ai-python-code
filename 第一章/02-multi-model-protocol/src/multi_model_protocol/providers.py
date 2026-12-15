"""第 1 章（1.2）：Python 工程体系下的多模型对接方案。

演示目标：
1. 业务代码通过 Protocol 接口协议解耦 DeepSeek / GLM / MiniMax
2. 三家私有报错格式收进同一套自定义异常类（方便外层 try/except 统一捕获）
3. 严格区分 Token 用量缺失（None）与真实消耗 0 个（0），防止计费算错账
"""

# dataclasses 是标准库工具，用来少写重复的类初始化代码
from dataclasses import dataclass

# Protocol 和 cast 来自内置 typing 模块：只用于类型检查，不影响运行性能
from typing import Protocol, cast


# 统一模型异常基类。小括号里的 Exception 表示继承，等价于 Java / TS 的 extends
class ProviderError(Exception):
    """屏蔽各家私有错误格式，方便外层统一 try/except 捕获"""

    # __init__ 是构造函数，第一个参数 self 对应 this（调用时自动传入，不用手传）；
    # -> None 表示无返回值；单独的 * 表示它后面的参数调用时必须写出参数名
    def __init__(self, provider: str, message: str, *, retryable: bool = False) -> None:
        # super().__init__(message) 相当于 Java 的 super(message)
        super().__init__(message)
        # 在 Python 普通类里，直接挂到 self 上的属性就是实例字段
        self.provider = provider
        self.retryable = retryable


# 限流异常子类：把各家限流码（429 / 1302 / 1002）收拢到这一类，外层可统一判断重试
class ProviderRateLimitError(ProviderError):
    """触发速率或并发限制时抛出，retryable 固定为 True"""

    # 限流场景固定传入 retryable=True；因父类有 * 约束，这里必须写出参数名
    def __init__(self, provider: str, message: str) -> None:
        super().__init__(provider, message, retryable=True)


# 格式异常子类：响应缺少关键字段或结构损坏时抛出，提醒调用方直接排查不重试
class ProviderFormatError(ProviderError):
    """响应结构损坏时抛出，retryable 固定为 False"""

    # 解析失败重试通常无效，构造时直接写死 retryable=False
    def __init__(self, provider: str, message: str) -> None:
        super().__init__(provider, message, retryable=False)


# @ 是装饰器，不是 Java 的被动注解，会在定义类时改写类结构；
# dataclass(frozen=True) 自动生成构造与打印方法，并把字段锁死为只读（类似 Java record）
@dataclass(frozen=True)
class TokenUsage:
    """统一用量结构：允许字段为 None，绝不把未知用量强行当成 0"""

    # 本次请求消耗的输入 Token 数；int | None 表示整数或 None（类似 TS number | null）
    prompt_tokens: int | None
    # 本次生成回复消耗的输出 Token 数，上游未返回时保持 None
    completion_tokens: int | None

    # @property 把方法变成只读属性（类似 JS get），读 usage.total_tokens 时不加括号
    @property
    def total_tokens(self) -> int | None:
        # 判空必须写 is None，不能写 not self.prompt_tokens，否则合法的 0 会被误判成缺失
        if self.prompt_tokens is None or self.completion_tokens is None:
            return None
        return self.prompt_tokens + self.completion_tokens


# 只读的统一模型返回对象，用来把各家五花八门的 JSON 响应统一成固定结构
@dataclass(frozen=True)
class ChatResult:
    """屏蔽底层厂商字段差异后的统一响应结果"""

    # 实际响应该次请求的厂商标识（如 "deepseek-mock"），方便日志追踪与计费归属
    provider: str
    # 提取出的纯文本回答内容，屏蔽各家不同的嵌套结构（如 choices[0].message.content）
    reply_text: str
    # 标准化的 Token 用量对象，供计费和监控统计使用
    usage: TokenUsage


# 定义所有大模型适配器的统一接口规范。小括号里的 Protocol 来自 Python 3.8+
# 标准库 typing 模块，类似 Java / TS 的 interface，不用显式写继承也合规
class LLMProvider(Protocol):
    """规范要求所有适配器必须包含 provider_name 属性和 chat 方法"""

    # 适配器实例必须保存厂商名称标识，方便外层打印或日志记录
    provider_name: str

    # chat 方法签名：接收 prompt 字符串，返回 ChatResult 对象（... 表示只声明不写实现）
    def chat(self, prompt: str) -> ChatResult: ...


# DeepSeek 适配器：刻意不继承 LLMProvider，靠拥有同名属性和方法自动满足协议
class DeepSeekProvider:
    """模拟 DeepSeek 接口返回：报错在 error.code（rate_limit_reached）"""

    # 构造函数带默认参数 "deepseek-mock"，实例化时不传参就用默认值
    def __init__(self, provider_name: str = "deepseek-mock") -> None:
        self.provider_name = provider_name

    # 单下划线 _ 开头的函数是 Python 约定，表示仅供类内部调用、不暴露给外部
    def _mock_raw_response(self, prompt: str) -> dict[str, object]:
        # LLM_MODE=mock 下按预设提示词返回不同响应字典，方便本地零成本复现边界场景
        if prompt == "trigger_429":
            return {
                "error": {
                    "code": "rate_limit_reached",
                    "message": "Requests per min limit reached",
                }
            }
        if prompt == "ping":
            return {
                "choices": [{"message": {"content": "pong"}}],
                "usage": {"prompt_tokens": 0, "completion_tokens": 0},
            }
        return {
            # f"..." 是格式化字符串，类似 JS 模板字符串 `DeepSeek模拟回答: ${prompt}`
            "choices": [{"message": {"content": f"DeepSeek模拟回答: {prompt}"}}],
            "usage": {"prompt_tokens": 120, "completion_tokens": 80},
        }

    # 实现协议要求的 chat 方法，把 DeepSeek 的错误码和响应体转成统一的 ChatResult
    def chat(self, prompt: str) -> ChatResult:
        raw = self._mock_raw_response(prompt)
        # Python 字典 dict 不能写 raw.error，必须用 raw.get("error") 或 raw["error"]
        err = _as_dict(raw.get("error"))
        if err is not None:
            msg = str(err.get("message", "上游调用失败"))
            if err.get("code") == "rate_limit_reached":
                # raise 等同于 Java / JS 里的 throw，向外抛出异常
                raise ProviderRateLimitError(self.provider_name, msg)
            raise ProviderError(self.provider_name, msg)

        content = _extract_choices_content(raw, self.provider_name)
        return ChatResult(
            provider=self.provider_name,
            reply_text=content,
            usage=_extract_usage(raw),
        )


# 智谱 GLM 适配器：同样不继承 LLMProvider，重点把特有错误码 1302 转成统一限流异常
class GLMProvider:
    """模拟智谱 GLM 接口返回：触发速率或并发限制时返回错误码 1302"""

    # 保存智谱实例的厂商标识名，供日志和返回对象使用
    def __init__(self, provider_name: str = "glm-mock") -> None:
        self.provider_name = provider_name

    # 生成模拟的 GLM 原始响应字典，其中 "1302" 是智谱专属的并发限流码
    def _mock_raw_response(self, prompt: str) -> dict[str, object]:
        if prompt == "trigger_429":
            return {
                "error": {
                    "code": "1302",
                    "message": "您的账户已达到速率限制，请您控制请求频率",
                }
            }
        return {
            "choices": [{"message": {"content": f"GLM模拟回答: {prompt}"}}],
            "usage": {"prompt_tokens": 110, "completion_tokens": 70},
        }

    # 解析 GLM 响应，把 "1302" 统一转成可重试的 ProviderRateLimitError
    def chat(self, prompt: str) -> ChatResult:
        raw = self._mock_raw_response(prompt)
        err = _as_dict(raw.get("error"))
        if err is not None:
            msg = str(err.get("message", "上游调用失败"))
            if str(err.get("code", "")) == "1302":
                raise ProviderRateLimitError(self.provider_name, msg)
            raise ProviderError(self.provider_name, msg)

        content = _extract_choices_content(raw, self.provider_name)
        return ChatResult(
            provider=self.provider_name,
            reply_text=content,
            usage=_extract_usage(raw),
        )


# MiniMax 适配器：同样不继承 LLMProvider，兼容它在 HTTP 200 下把报错塞进 base_resp
class MiniMaxProvider:
    """模拟 MiniMax 接口返回：HTTP 200 下可能把限流塞进 base_resp.status_code"""

    # 保存 MiniMax 实例的厂商标识名，供日志和返回对象使用
    def __init__(self, provider_name: str = "minimax-mock") -> None:
        self.provider_name = provider_name

    # 生成模拟的 MiniMax 原始响应，覆盖 1002 限流与缺失 usage 的异常场景
    def _mock_raw_response(self, prompt: str) -> dict[str, object]:
        if prompt == "trigger_429":
            # MiniMax 限流时 status_code 为 1002
            return {
                "base_resp": {"status_code": 1002, "status_msg": "rate limit"},
            }
        if prompt == "no_usage":
            # 模拟部分异常响应或截断场景省略了 usage 字段
            return {
                "choices": [{"message": {"content": "部分回答已返回"}}],
                "base_resp": {"status_code": 0, "status_msg": ""},
            }
        return {
            "choices": [{"message": {"content": f"MiniMax模拟回答: {prompt}"}}],
            "usage": {"prompt_tokens": 95, "completion_tokens": 60},
            "base_resp": {"status_code": 0, "status_msg": ""},
        }

    # 先检查 base_resp.status_code（非 0 即失败，1002 为限流），再提取正文和用量
    def chat(self, prompt: str) -> ChatResult:
        raw = self._mock_raw_response(prompt)
        # Python 字典必须写 raw.get("base_resp")，不能像 JS 那样写 raw.base_resp
        base_resp = _as_dict(raw.get("base_resp"))
        if base_resp is not None:
            code = _read_optional_int(base_resp, "status_code")
            if code is not None and code != 0:
                msg = str(base_resp.get("status_msg", "MiniMax 调用失败"))
                if code == 1002:
                    raise ProviderRateLimitError(self.provider_name, msg)
                raise ProviderError(self.provider_name, msg)

        content = _extract_choices_content(raw, self.provider_name)
        return ChatResult(
            provider=self.provider_name,
            reply_text=content,
            usage=_extract_usage(raw),
        )


# 核心业务函数：参数 provider 只认 LLMProvider 协议，切换模型时本函数一行不用改
def ask_and_summarize(provider: LLMProvider, prompt: str) -> str:
    # 1. 按协议调 chat，完全不用关心传入的是 DeepSeek、GLM 还是 MiniMax
    result = provider.chat(prompt)

    # 2. total_tokens 是 @property 属性，直接读取且不加括号，返回值可能是 int 或 None
    total = result.usage.total_tokens

    # 3. Python 三元表达式写法：值A if 条件 else 值B（与 JS / Java 顺序相反）；
    #    Python 没有 ?? 运算符，判空必须写 is None，不能写 total or 0，否则会误杀 0
    usage_text = "用量未知(待核对)" if total is None else f"实耗 {total} tokens"

    # 4. f"..." 是格式化字符串，类似 JS 模板字符串，拼装统一结果后返回
    return f"[{result.provider}] {result.reply_text} | {usage_text}"


# dict[str, object] 在 Pyright 严格模式下类似 TS 的 Record<string, unknown>，
# 必须先用 isinstance 检查真实类型再用 cast 标注，防止嵌套取值崩掉
def _as_dict(value: object) -> dict[str, object] | None:
    if isinstance(value, dict):
        # cast 只帮 Pyright 静态确认键值类型，运行时不做任何数据转换
        return cast(dict[str, object], value)
    return None


# 安全收窄未知对象为列表，不是 list 就返回 None 让上层抛格式异常
def _as_list(value: object) -> list[object] | None:
    if isinstance(value, list):
        return cast(list[object], value)
    return None


# 从字典安全读取整数，专门防住 Python 里 bool 也是 int 子类的坑
def _read_optional_int(mapping: dict[str, object], key: str) -> int | None:
    value = mapping.get(key)
    # 在 Python 里 bool 继承自 int（isinstance(True, int) 为 True），必须先排除 bool
    if isinstance(value, bool):
        return None
    if isinstance(value, int):
        return value
    return None


# 从原始响应字典里提取 usage，缺省时全部保持 None，绝不默认补 0
def _extract_usage(raw: dict[str, object]) -> TokenUsage:
    usage_raw = _as_dict(raw.get("usage"))
    if usage_raw is None:
        return TokenUsage(prompt_tokens=None, completion_tokens=None)
    return TokenUsage(
        prompt_tokens=_read_optional_int(usage_raw, "prompt_tokens"),
        completion_tokens=_read_optional_int(usage_raw, "completion_tokens"),
    )


# 逐层拆解 choices[0].message.content，缺任意一层直接抛出 ProviderFormatError
def _extract_choices_content(raw: dict[str, object], provider_name: str) -> str:
    choices = _as_list(raw.get("choices"))
    # 空列表 [] 在条件判断里也是假值，not choices 表示它要么为 None、要么为空
    if not choices:
        raise ProviderFormatError(provider_name, "choices 字段缺失或为空")

    first = _as_dict(choices[0])
    if first is None:
        raise ProviderFormatError(provider_name, "choices[0] 不是字典")

    message = _as_dict(first.get("message"))
    if message is None:
        raise ProviderFormatError(provider_name, "choices[0].message 缺失")

    content = message.get("content")
    if not isinstance(content, str):
        raise ProviderFormatError(provider_name, "choices[0].message.content 无效")
    return content


# 本地演示入口（LLM_MODE=mock）：串联三家切换、0/None 边界和统一限流捕获
def main() -> None:
    # Python 实例化对象没有 new 关键字，直接像调函数一样写 类名()
    deepseek = DeepSeekProvider()
    glm = GLMProvider()
    minimax = MiniMaxProvider()

    print("[1.2 DeepSeek 切换]", ask_and_summarize(deepseek, "Protocol用途"))
    print("[1.2 GLM 切换]", ask_and_summarize(glm, "Protocol用途"))
    print("[1.2 MiniMax 切换]", ask_and_summarize(minimax, "Protocol用途"))
    print("[1.2 用量为 0 边界]", ask_and_summarize(deepseek, "ping"))
    print("[1.2 用量缺失 None]", ask_and_summarize(minimax, "no_usage"))

    # 依次向三家模型触发限流，验证外层只需抓同一个 ProviderRateLimitError
    for provider in [deepseek, glm, minimax]:
        # try / except ... as exc 等同于 JS / Java 的 try / catch (exc)
        try:
            ask_and_summarize(provider, "trigger_429")
        except ProviderRateLimitError as exc:
            # 括号内的换行字符串会自动拼成一段，再通过 {变量名} 填入实际值
            print(
                f"[1.2 统一限流异常] provider={exc.provider}, "
                f"retryable={exc.retryable}, msg={exc}"
            )


# 只有命令行直接运行本文件（如 python -m ...）时才跑 main()
# 必须放在文件最底部，这样运行 main() 时文件里所有函数都已加载完成
if __name__ == "__main__":
    main()
