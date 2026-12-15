# Test Platform MCP｜Agent 可安全调用的测试平台工具面

[English summary](#english-summary)

一个 clean-room 的测试平台 MCP 安全契约：把“预览 → 人工确认 → 参数绑定校验 → 执行 → 回滚 → 审计”做成可复用、可测试的状态机，而不是把平台写接口直接暴露给 Agent。

## 解决什么问题

- Agent 生成的写操作参数与用户确认时看到的参数可能不一致
- 确认 token 可能过期、被重放或被另一个操作复用
- 删除、批量更新、任务取消等操作缺少统一回滚策略
- 模型自述“已经确认”不能作为服务端证据
- 只读工具与写工具混在一个权限面，容易越权
- 平台已有审计日志，但缺少 Agent 调用的统一操作链

## 核心设计

```text
read-only allowlist
        |
write tool -> preview -> one-time token -> confirm -> execute -> rollback
                 |            |              |          |
                 +------ audit event --------+----------+
```

- 只读工具必须显式白名单，未知工具 fail closed
- 写操作必须先预览，并给出 before/after、风险和回滚计划
- token 与 operation、tool、归一化参数、actor、TTL 绑定
- token 一次性消费，参数或 actor 变化立即失败
- 执行前再次校验状态，失败确认绝不触发写操作
- 回滚只在执行成功后可用，并保留原操作审计
- 服务端只保存 token 摘要，不保存原始 token

## 快速开始

```bash
python -m venv .venv
source .venv/bin/activate
pip install -e .
PYTHONPATH=src python -m unittest discover -s tests -v
```

用法示例：

```python
from test_platform_mcp import ConfirmationGate

gate = ConfirmationGate(
    secret="replace-with-a-long-random-secret",
    allowed_tools={"case.read", "case.update"},
    read_only_tools={"case.read"},
)

preview = gate.preview(
    "case.update",
    {"case_id": "CASE-001", "priority": "P1"},
    "Update one synthetic case",
    {"strategy": "inverse_patch", "artifact": "synthetic-patch"},
    "reviewer-synthetic",
)

gate.confirm(
    preview["operation_id"],
    preview["confirmation_token"],
    {"case_id": "CASE-001", "priority": "P1"},
    "reviewer-synthetic",
)
gate.execute(preview["operation_id"], {"updated": 1})
gate.rollback(preview["operation_id"])
```

## 可验证的失败码

```text
TOOL_NOT_ALLOWED
PREVIEW_REQUIRED
READ_ONLY_TOOL
SUMMARY_REQUIRED
ACTOR_REQUIRED
ROLLBACK_REQUIRED
OPERATION_NOT_FOUND
INVALID_STATE
EXPIRED
ACTOR_MISMATCH
ARGUMENT_MISMATCH
INVALID_TOKEN
ALREADY_CONSUMED
ROLLBACK_NOT_AVAILABLE
```

## 当前边界

- 只提供通用 gate 和状态机，不包含任何公司平台客户端
- 不包含内部工具名、业务数据、账号、Token、租户或地址
- 示例均为合成数据
- 接入真实平台时，需要在该 gate 后实现实际 read/preview/execute/rollback adapter
- MCP transport 由使用方选择；本仓库不绑定具体 SDK

详细契约见 [docs/PLATFORM-MCP.md](docs/PLATFORM-MCP.md)。

## English summary

Test Platform MCP is a clean-room safety contract for exposing test-platform operations to Agents. It implements a preview, one-time parameter-bound confirmation, execution, rollback, and audit state machine with a fail-closed read-only allowlist. It contains no company implementation or production data.

## License

MIT
