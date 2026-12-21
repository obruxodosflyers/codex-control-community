# Architecture

The browser UI talks only to an HTTP server bound to `127.0.0.1`. A random capability in
the URL fragment is sent as a request header and is never persisted by the server.

The Python backend serializes App Server operations through worker queues. Each authorized
profile has its own local Codex home. Profile credentials are sealed with user-scoped Windows
DPAPI while idle and materialized only for the lifetime of the official Codex child process.

Application data lives under `%LOCALAPPDATA%\CodexControl`, independently of program files.
The installer and uninstaller preserve this directory. Account switching backs up the shared
Codex credential material and rolls back if activation fails.
