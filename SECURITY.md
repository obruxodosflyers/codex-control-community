# Security policy

Do not report credentials, OAuth URLs, access tokens, `auth.json`, `auth.dpapi`, databases,
or diagnostic bundles in public issues.

Security reports should be sent privately through GitHub Security Advisories. Until a
repository owner configures that channel, public releases remain beta and unsupported.

Codex Control binds its web interface to `127.0.0.1`, uses a random session capability,
stores application data under `%LOCALAPPDATA%\CodexControl`, and protects saved profile
credentials with Windows DPAPI. Users remain responsible for their own authorized accounts.
