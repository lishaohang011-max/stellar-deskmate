# Codex Deskmate Implementation Plan

> For agentic workers: implement inline with superpowers:executing-plans. Check each stage against design.md; never substitute a separate dashboard.

**Goal:** Native Codex windows with separate accounts and a shared observable workspace.

**Architecture:** Authenticated loopback JSON-RPC broker with one native app-server worker per account. Merge metadata catalogs, route reads by ownership, fence writes, preserve native desktop IPC follower streams. Skills manage installation and inspection.

**Tech Stack:** Python 3.11+ standard library; Node.js standard library for the native pipe adapter; C#/.NET Framework compiler for the tiny Windows CLI entrypoint.

**Spec:** design.md

## Constraints and review focus

- No project copies, no auth file copies, no app binary patches, no external network listener.
- Credentials and account events stay per profile; no message payload logging.
- Native owner/follower state is authoritative; do not invent running/success events.
- Same IDs from different stores are ambiguous, not proof of identical data.
- Failure, timeout and partial account availability must not silently hide data or claim completion.

## Tasks

- [ ] Write and run failing tests for merged catalogs, pagination, ownership routing, status broadcasts, account isolation and single-writer fencing.
- [ ] Implement the tested protocol core and native subprocess transport; verify against synthetic backends.
- [ ] Add the loopback broker and CLI shim; validate authentication and concurrent JSON-RPC IDs.
- [ ] Add native IPC inspection/status adapter from observed framing; verify read-only against native Codex.
- [ ] Build Windows wrapper and reversible profile launchers. Verify two native profiles retain different account identities.
- [ ] Run native GUI acceptance for equal catalogs, following chat content and real running indicators. Record unresolved behavior explicitly.
- [ ] Package the skill, source, MIT license, examples and validation report; inspect for private paths/tokens before publication.
