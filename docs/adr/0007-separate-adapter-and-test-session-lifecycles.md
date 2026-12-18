# 0007 - Keep adapter and test session lifecycles separate

- **Status:** Accepted
- **Related:** [Adapter session profiles](0006-adapter-session-profiles.md)

## Context

The [adapter](../../src/debugpy/adapter/components.py) and the
[test harness](../../tests/debug/session.py) use the Debug Adapter Protocol
(DAP). Both use [`JsonMessageChannel`](../../src/debugpy/common/messaging.py)
to send and receive messages. The adapter handles requests. The test harness
acts like an editor and checks replies, events, and program behavior.

The [VS Code Node language client and server](https://github.com/microsoft/vscode-languageserver-node)
use a [shared JSON-RPC connection](https://github.com/microsoft/vscode-languageserver-node/blob/b5b1a2d1976641f5c6971e572ee61189a218207b/jsonrpc/src/common/connection.ts#L650).
The connection routes messages and matches replies to requests. The client
sends `initialize` and `shutdown`. The server decides how to handle them.
DAP uses a different message format, but the same division applies.

## Decision

Share message handling, not session rules. The adapter owns the rules for
launch, attach, launch without debugging, and cleanup when startup fails.
The test harness owns its fixtures and checks what an editor can observe.
Do not add a shared session state machine.

## Consequences

For example, the adapter decides whether the program continues after a
disconnect. In [`test_reattach`](../../tests/debugpy/test_attach.py), the harness
checks that the program stays alive, accepts a second attach, and stops again.
The test does not use the adapter's decision code to set those expectations.

This decision does not call for a refactor. Consider a smaller helper only if it removes
duplicated code without making session decisions or setting test expectations.
