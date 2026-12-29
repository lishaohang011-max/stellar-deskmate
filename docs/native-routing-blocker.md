# Native Windows sender identity blocker

Status: unresolved. Do not advertise verified per-window billing or identical native sidebars.

## Reproduction and evidence

With native desktop build 26.1106.6628.0, an ordinary desktop instance and a managed instance can coexist. The ordinary instance bypasses the shared app-server adapter. Revealing that ordinary instance from the manager does not attach it to the shared catalog.

Read-only account and rate-limit queries against the two isolated profile homes returned distinct account fingerprints and distinct quota-account fingerprints. This establishes independent logins, not the identity of any earlier desktop model request.

Inspection of the installed application shows a global Windows named pipe, `\\.\pipe\codex-ipc`. The follower renderer sends `thread-follower-start-turn` to the thread owner. The owning renderer executes `startTurn` and makes the backend request. At the adapter boundary this looks like an ordinary request from the owner. Rejecting cross-profile writes inside the adapter cannot catch a request already forwarded by native IPC.

## What is working

The candidate backend tests cover separate account environments, merged catalogs, ownership checks, read-only foreign history, explicit fork handoff, writer fencing and connection tracking. All 69 existing Python tests passed during the investigation. These are not native dual-window acceptance tests.

## Required next architecture decision

To enforce originating-window billing, the sender must be identified before native follower forwarding. Either adapt the desktop send path in a separately validated candidate, or place the composer in a shared UI controlled by Deskmate. No supported Windows IPC isolation setting was found in this installed build. Modifying the stock application's resources is not a transparent configuration change and must not be silently presented as two untouched official clients.

Do not kill the active ordinary window, overwrite authentication, replay failed sends, patch the installed app, or replace a running broker to conceal this limitation. Preserve all source chats and working directories.

Acceptance still requires real desktop sends from both identities, account/usage attribution, synchronized history and events, genuine running status, takeover after exhaustion, reconnect and duplicate-send protection.
