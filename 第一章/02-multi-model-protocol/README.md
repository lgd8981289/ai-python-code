# 第 1 章（1.2）：Python 工程体系下的多模型对接方案

本目录对应课程第 1 章 `1.2` 小节，全程采用 `LLM_MODE=mock` 纯本地模拟运行，零外部依赖与 API 费用。

## 环境初始化

```bash
cd 第一章/02-multi-model-protocol
uv sync --locked
```

## 运行与验证命令

- 运行三模型（DeepSeek / GLM / MiniMax）对接与 `None`/`0` 边界演示：

```bash
uv run python -m multi_model_protocol.providers
```

- 单独检查 `Protocol` 静态类型拦截反例（预期报错 1 条）：

```bash
uv run pyright examples/protocol_error_demo.py
```

- 运行完整规范检查、严格类型检查与单元测试：

```bash
uv run ruff check . && uv run ruff format --check . && uv run pyright && uv run pytest -v
```
