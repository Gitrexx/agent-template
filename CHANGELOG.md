# Changelog

All notable changes to this agent. Mark every state-schema change as breaking or not
(breaking changes need at least a minor version bump, see AGENTS.md).

## 0.1.0

- Initial `example-agent`: `classify` → optional `approve` (interrupt) → `respond`.
- State: `messages`, `category`, `approved`.
- Configurable keys: `require_approval`, `reply_style`.
