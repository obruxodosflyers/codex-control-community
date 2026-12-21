# Privacy

## Local token fallback

When the official Codex aggregate is unavailable, Codex Control may inspect local
session JSONL files. It reads only `creator_account_id` and cumulative numeric
`token_usage_record` fields. Prompts, responses, tool output, project names and
paths are ignored. Account identifiers and file paths are stored only as SHA-256
hashes in the local incremental cache. Nothing is transmitted.

Codex Control has no telemetry. Account profiles, quota samples, settings and activity stay
on the user's Windows computer under `%LOCALAPPDATA%\CodexControl`.

The application talks to the locally installed official Codex CLI/App Server. It does not
proxy credentials through a project-owned server. Removing the application does not remove
the user's official Codex conversation history.
