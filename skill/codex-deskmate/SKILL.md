---
name: codex-deskmate
description: Use when configuring, diagnosing or verifying Codex Deskmate for two official Windows Codex windows with separate ChatGPT accounts, shared task directories and explicit desktop handoff.
---

# Codex Deskmate

Use the installed adapter source and its README. A skill by itself cannot synchronize official desktop windows: the local broker, CLI shim and native follower protocol are required.

## Preserve existing work

For repairs, create an independent candidate source directory and private runtime. Keep original chats, projects, auth homes and running release intact. Never copy whole project directories or merge authentication files. Do not publish local config, runtime, private history exports, logs or real acceptance screenshots.

## Inspect before changing

Read the actual adapter config without displaying secrets. Check worker routing, native versions and owned PIDs. Run doctor and read-only probe. Verify both refreshed identities and each account/rateLimits/read account ID; the profile label and displayed email alone do not prove inference attribution.

Treat quota exhaustion, invalid login and an active writer as different failures. Never retry a model request across identities implicitly, use quota reset credits automatically, or kill an unrelated writer.

## Desktop handoff

The receiving official window opens the stopped source chat, then uses Chat actions → Fork → Create chat branch. This explicit cross-profile thread/fork creates an associated continuation under the receiving backend and the original cwd. The original is read-only within the broker. Send the next prompt from that desktop window. Preserve source linkage and private durable fences.

Reject active or uncertain source state, unverified target identity, unavailable quota and unsupported history formats. A pending ambiguous fork must be reconciled against real target records before retry; do not simply delete its lock.

## Verify

Run Python and Node tests described in README. In both real official windows verify project groups, same chat/result, real row status, A→B and B→A context retention, actual creator-account/limits identity matching, restart and duplicate handoff behavior. CLI-only tasks and synthetic tests do not count as native GUI acceptance. Do not claim exact quota deductions from rounded percentages.

Project metadata merge is currently cold-start only. Explain this boundary and the scope of the single-writer fence; do not describe those unimplemented behaviors as complete.
