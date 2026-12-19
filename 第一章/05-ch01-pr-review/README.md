# 1.5 第一章验收，供应商改了返回格式，AI 写的代码能合吗？

供应商现在可能只返回文字，末段没有 `usage`。AI 改了用量解析，又把聊天逻辑整理进了一个类。你来决定这次改动能不能合并。

本节固定使用 `LLM_MODE=mock`。用两家本地模拟供应商回放预设片段与用量，不联网调用模型，不需要密钥、容器或数据库。字段变化仅为本节练习设定。连接池模拟借还名额，`elapsed_ms` 是传入的模拟耗时。

## 先验收一条提问

从配套代码仓库根目录进入本节，使用 Python 3.12+ 和 uv。后续命令都在本节目录下执行。

```bash
cd 第一章/05-ch01-pr-review
uv sync --locked
uv run python -m pr_review.demo
uv run ruff check .
uv run pyright
uv run pytest -q --impl=candidate -k test_one_reply
```

先看 `src/pr_review/candidate.py`。如果只能再发两次请求，你打算让谁问什么？写下你准备检查的结果，再往下跑。

## 用同一批请求对照两份代码

```bash
uv run python -m pr_review.demo candidate
uv run pytest -q --impl=candidate --tb=short
```

上面第二条命令会返回非零退出码。待审查版有 5 条测试失败，6 条通过。想只看同一服务里连续两次提问的情况，可以运行 `uv run pytest -v --impl=candidate -k test_after_complete_reply`。

```bash
uv run python -m pr_review.demo fixed
uv run pytest -q --impl=fixed
```

修复版 11 条通过。`tests/conftest.py` 按 `--impl` 选择聊天服务和用量解析函数。每条测试单独创建服务，同一条测试内的多次提问共用这个服务。演示脚本也在每组实验开始时重新创建服务。

| 实验 | 需要检查的结果 |
| --- | --- |
| 甲查单号，乙问开票 | 甲正常结束、首段后停止或读取时出错，乙都只能收到本次开票的 3 段话 |
| 完整读到末段 | 没有用量时总数是 `None`，明确返回两个 0 时是 `0`。只给了一项就保留该项，总数未知 |
| 池子有 3 个名额 | 连续 3 次提前停止，第 4 次完整读取，第 5 次中途报错。每次结束占用归零，累计借出和归还各 5 次，调用方能收到异常 |
| 103 条慢请求 | 页面查询和后端队列都保留编号 4～103。耗时恰好 1000 毫秒的记录不算慢请求 |

`src/pr_review/models.py` 定义业务数据与 `StreamProvider`。`src/pr_review/providers.py` 存放本地回答和用量样本。`src/pr_review/resources.py` 负责连接与慢请求历史。对照 `src/pr_review/candidate.py` 和 `src/pr_review/fixed.py` 时，重点看 `parse_usage()` 和 `ChatService`。

## 只看甲、乙刚提问时的回答列表

打开 `src/pr_review/candidate.py`，在 `ChatService.chat()` 开头找到 `# print(request.tenant, self.chunks)`。去掉行首的 `# `，让 `print` 和下面的 `usage = TokenUsage()` 对齐。此时还没有读到本次回答的第一段。

```bash
uv run pytest -q -s --impl=candidate -k test_second_reply --tb=short
```

这条测试只让甲查快递、乙问开票。`-s` 直接显示打印内容，`--tb=short` 缩短失败时的报错信息。先看输出开头两个列表，再看乙的实际回答和预期回答差在哪儿。待审查版在这里会有 1 条测试失败。

观察完把 `print` 重新注释掉。完整演示还会跑 103 条慢请求，保留打印会输出大量列表。

## 复现面试追问

如果保留实例上的列表，每次成功返回前都把它清空，会怎样？可以在 `src/pr_review/candidate.py` 中暂时把 `chat()` 里返回结果的那行替换为下面三行，缩进保持不变。

```python
text = "".join(self.chunks)
self.chunks.clear()
return ChatResult(provider.provider_name, text, usage)
```

```bash
uv run pytest -v --impl=candidate -k "test_after_complete_reply or test_second_reply or test_reply_after_error"
```

观察哪条测试还过不了，再把这三行改回原来的返回语句。这里仅选择三条回答内容测试，用量解析保持不变。

## 检查修复版

```bash
uv run ruff check .
uv run ruff format --check .
uv run pyright
uv run pytest -v
```

默认只运行 `tests/` 下的测试，使用 `fixed`。上面的静态检查也覆盖独立挑战。

## 独立挑战

单独运行另一份候选代码的公开验收。第一次执行会出现失败。

```bash
uv run pytest -v challenges
```

甲公司收到第一段后上游报错。下一次请求来自乙公司，切换到另一家供应商。沿用同一个服务实例。另有连续提前停止、不同用量和慢请求样本。

- 保持 `challenges/submission.py` 的公开调用方式、模拟供应商和已有验收条件不变。
- 在 `challenges/` 补充至少一条自己的测试，修改 `challenges/submission.py`，说明你会不会同意合并。
- 调用方能收到原来的异常，下一位用户只能看到自己的回答。用量、连接和慢请求记录满足本节的验收条件。
- 重新执行修复版的四条检查命令和 `uv run pytest -v challenges`，全部通过。
