# Changelog

## 0.1.0-beta.1 — unreleased

- Initial sanitized community beta.
- Local quota dashboard for five-hour and weekly windows.
- Authorized profile separation with Windows DPAPI.
- Manual and reserve-aware automatic profile switching with rollback.
- Automatic Plus and Workspace detection from official account metadata.
- Windows portable executable and per-user installer.
- Original brain identity, Windows icon and Bruxo Dev authorship.
- Reliable reconnect flow that opens the allow-listed official login directly.
- Automatic task continuation through the authorized `codex exec resume` command.
- Account ordering considers both quota windows and the configured reserve.
- Healthy quota balances use the dashboard cyan; history rows no longer overlap.
- Environmental impact page with official aggregate token totals per account.
- Transparent low/central/high energy and water estimates adapted from Soif 2026.08.
- Replaces decorative account sparklines with readable tokens, energy, water and API-equivalent values.
- Distinguishes missing token synchronization from a genuine zero-token total.
- Uses the app logo across account avatars and shows the total API-equivalent value in BRL on the dashboard.
- Adds an incremental, privacy-preserving local token fallback when the official aggregate is missing.
- Labels local totals and API equivalents as partial and never treats prior observed use as zero.
- Adds official switching between personal and Workspace contexts when both are reported by Codex.
- Archives account identity and usage summaries when credentials are removed.
- Makes free, critical and awaiting-confirmation account categories mutually exclusive.
- Adds sanitized desktop and mobile screenshots for public documentation.
