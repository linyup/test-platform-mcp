# Test platform MCP contract

This repository contains a clean-room safety contract for exposing test-platform operations to an Agent. It does not contain a company platform implementation, business tool names, private endpoints, or production data.

## Why a gate

An Agent can describe an operation correctly and still send a destructive request with the wrong parameters. Exposing a normal write API as an MCP tool is not enough. The platform adapter needs a stateful gate that can answer:

- Is this tool allowed in the current mode?
- What exactly will change?
- Did a human confirm this operation and these arguments?
- Is the confirmation still valid and unused?
- Can the operation be rolled back?
- Who did what, and in which order?

## Tool surface

| Group | Generic tool | Behavior |
|---|---|---|
| Read | `case.read` | Allowlisted read-only access; no confirmation |
| Preview | `case.preview_update` | Return before/after, risks, rollback plan and a one-time token |
| Confirm | `case.confirm_update` | Verify actor, arguments, TTL and token; consume the token |
| Execute | `case.execute_update` | Execute only a confirmed operation |
| Rollback | `case.rollback_update` | Execute the recorded inverse plan after a successful operation |
| Audit | `case.audit` | Return an append-only event sequence |

The names are examples. The contract is the state machine and evidence, not a fixed business taxonomy.

## State machine

```text
read-only call -> allowed

write call
  -> previewed
  -> confirmed
  -> executed
  -> rolled_back

failure paths
  previewed -> expired
  previewed -> rejected
  confirmed -> execution_failed
```

Every transition must append an audit event. A confirmation token is bound to the operation, tool, normalized arguments, actor, and expiry.

## Required controls

### Read-only allowlist

Only declared read tools can run without preview. An unknown tool fails closed with `TOOL_NOT_ALLOWED`.

### Preview

Preview must return:

- operation ID
- tool name
- normalized arguments or their digest
- before/after or the projected effect
- risk summary
- rollback strategy
- expiry
- one-time confirmation token

The token is returned only to the caller. The server stores a digest, not the raw token.

### Confirmation

Confirmation fails when:

- the operation is unknown
- the actor differs
- the arguments differ
- the token is invalid
- the token is expired
- the token was already consumed

All comparisons happen before execution. A failed confirmation must not execute the operation.

### Rollback

A write tool is not eligible for preview without a rollback plan. A plan may be `inverse_patch`, `restore_snapshot`, `compensating_action`, or an explicit `none` with a reason for non-destructive operations.

Rollback is available only after a successful execution. It creates a new audit event and does not erase the original operation.

### Audit

Audit events must include:

- event type
- operation ID
- tool
- actor
- timestamp
- arguments digest
- expiry or status transition
- result reference when execution or rollback occurs

Do not store raw secrets, tokens, customer data, or private request bodies in the audit stream.

## Host integration

An Agent host must prove:

1. It exposes only the intended platform tools.
2. The nested preview/confirm schemas survive injection.
3. The actor and tenant are stable across preview and confirm.
4. The model does not invent an operation ID or token.
5. The preview card is readable and reflects the raw response.
6. A new turn does not silently resend a consumed confirmation.

If direct MCP calls work but the host dialog loses the token or shows a stale preview, classify the issue as a host/session failure, not a platform contract failure.

## Non-goals

- No production platform client
- No company business schema
- No real credentials, tokens, users, tenants, or records
- No claim that a UI confirmation is equivalent to a server-side gate
