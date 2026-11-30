# TASK-WCP-0128 — Room Filter

<!-- continuity:task {"acceptance":["POST /stt?...&clean=1 runs Hush over the whole turn before it is recognised","POST /stt?...&embed=1 adds voice, speech_s and voice_model","POST /voice/embed returns the embedding alone and the gateway forwards it","Both flags off by default; /stt without them answers exactly as before","The gateway and server never keep a print","The speaker model is pinned by checksum","Where Hush is not built, clean=1 is a logged no-op","The scenario set's numbers are written in docs/voice-room-filter.md","Decision record 0024","npm run check passes"],"depends_on":[],"goal":"The speech server can clean a turn with Hush and fingerprint its voice, behind flags, so projects can ignore the room","id":"WCP-0128","issue_url":"https://github.com/pukujan-lab-2/voice-agent-research/issues/192","next_action":"Owner reviews and merges the pull request; then run get_room_filter.sh on the Pro","owner":"Claude","priority":"P1","protocol_version":"0.1.0-draft","schema":"project-continuity.task.v1","status":"active","why":"Owlswift's voice tutor answers a roommate, a TV or its own echo, because any speech becomes a turn; design-bakery's fix lives only in its call worker"} -->

- Status: active
- Owner: Claude
- Priority: P1
- Depends on: none

## Goal

The speech server can clean a turn with Hush and fingerprint its voice, behind flags, so projects can ignore the room

## Why

Owlswift's voice tutor answers a roommate, a TV or its own echo, because any speech becomes a turn; design-bakery's fix lives only in its call worker

## Allowed files

- `demo/live-site/speech/`: `server.py`, new `hush.py`, `voiceprint.py`, `room_scenarios.py`, `get_room_filter.sh`, `tests/test_room_filter.py`
- `demo/live-site/speech/gateway/gateway.py` (`FORWARDED`) and its test
- `docs/voice-room-filter.md`, `docs/speech-gateway.md`, `docs/decisions/0024-*.md` and the decisions index

## Human outcome

Any project behind the speech gateway can ask for a turn with the room taken out (`clean=1`) and for the voice it is in (`embed=1`, `/voice/embed`), and decide for itself which turns to ignore. Owlswift's tutor is the first: it will stop answering a roommate, a TV or its own echo. Nothing changes for a caller that sends neither flag.

## Scope and boundaries

- In scope: the speech server's two flags and the new endpoint, the gateway forwarding it, the scenario set and its numbers, a decision record.
- Out of scope: Owlswift app changes, the wake word, LiveKit, design-bakery, routing in `routes.toml`, any deploy or restart of a speech server.
- Dependencies/uncertainty: the numbers come from macOS `say` voices with a simulated room; real phone and laptop recordings are not in the set yet.

## Acceptance criteria

- [x] POST /stt?...&clean=1 runs Hush over the whole turn before it is recognised.
- [x] POST /stt?...&embed=1 adds voice, speech_s and voice_model.
- [x] POST /voice/embed returns the embedding alone and the gateway forwards it.
- [x] Both flags off by default; /stt without them answers exactly as before.
- [x] The gateway and server never keep a print.
- [x] The speaker model is pinned by checksum.
- [x] Where Hush is not built, clean=1 is a logged no-op.
- [x] The scenario set's numbers are written in docs/voice-room-filter.md.
- [x] Decision record 0024.
- [x] npm run check passes.

## Evidence and sources

Link repository state at a revision and cite external factual claims directly. Record commands and results for claims that need verification.

## Reproduction details (only when needed)

Starting revision, material inputs/configuration, runtime, exact command or prompt, observed result, and limitations.

## Related records

- Required leaf owning issue, parent ancestry and dependencies (or explicitly none): pukujan-lab-2/voice-agent-research#192 is the leaf; parent: none; dependencies: none.
- Primary writer / branch / source issue revision / as-of status: Claude / `voice-gateway` / #192 as filed 2026-11-29 / pull request open, not merged.
- Related PR/CI evidence and push receipt (request ID / SHA):

## Checkpoint log

No checkpoints yet.

### 2026-11-30 02:31:10 UTC — Claude

<!-- continuity:checkpoint {"agent":"Claude","blocked":["The cut-off needs real recordings of the owner before a project sets it"],"changed":["demo/live-site/speech/{server,hush,voiceprint,room_scenarios}.py, get_room_filter.sh, tests/test_room_filter.py, gateway/gateway.py, docs/voice-room-filter.md, docs/decisions/0024"],"completed":["A tutor could not tell a learner from the room; the speech server now cleans a turn with Hush (clean=1) and returns the voice of the turn as sent (embed=1, POST /voice/embed), both off by default, and the gateway forwards /voice/embed"],"decisions":["embed=1 measures the turn as sent, not the cleaned turn (decision 0024)"],"evidence":["npm run check exits 0 on 123b68c (2026-11-29). Scenario set on a local server, 4 say learner voices, 364 turns each way: with Hush for the words and a setup print, cut-off 0.25 wrongly dropped 1 of 276 learner turns and wrongly answered 7 of 80 room turns; 0.32: 1 of 276 and 1 of 80. Measuring the voice after Hush answered 36 of 80. No learner line 6 dB quieter was dropped (0 of 48). Hush libweya_nc built for arm64 macOS in 3 min 27 s"],"next_action":"Owner reviews and merges the pull request; then run get_room_filter.sh on the Pro","protocol_version":"0.1.0-draft","schema":"project-continuity.checkpoint.v1","task_id":"WCP-0128","timestamp":"2026-11-30T02:31:10Z"} -->
<!-- continuity:checkpoint-operation {"payload_sha256":"29861f31e93717b57749a4720f5afc3943ffefed3cd9cab1cddf4fa11b934fb5","request_id":"88ceba3db3464777b408d1a212549fa5","schema":"project-continuity.checkpoint-operation.v1","task_id":"WCP-0128"} -->

Completed:
- A tutor could not tell a learner from the room; the speech server now cleans a turn with Hush (clean=1) and returns the voice of the turn as sent (embed=1, POST /voice/embed), both off by default, and the gateway forwards /voice/embed

Evidence:
- npm run check exits 0 on 123b68c (2026-11-29). Scenario set on a local server, 4 say learner voices, 364 turns each way: with Hush for the words and a setup print, cut-off 0.25 wrongly dropped 1 of 276 learner turns and wrongly answered 7 of 80 room turns; 0.32: 1 of 276 and 1 of 80. Measuring the voice after Hush answered 36 of 80. No learner line 6 dB quieter was dropped (0 of 48). Hush libweya_nc built for arm64 macOS in 3 min 27 s

Decisions:
- embed=1 measures the turn as sent, not the cleaned turn (decision 0024)

Changed:
- demo/live-site/speech/{server,hush,voiceprint,room_scenarios}.py, get_room_filter.sh, tests/test_room_filter.py, gateway/gateway.py, docs/voice-room-filter.md, docs/decisions/0024

Blocked/uncertain:
- The cut-off needs real recordings of the owner before a project sets it

Next:
- Owner reviews and merges the pull request; then run get_room_filter.sh on the Pro

## Handoff

Read PROJECT → CURRENT → this task → minimum relevant spec. Checkpoint before stopping.
