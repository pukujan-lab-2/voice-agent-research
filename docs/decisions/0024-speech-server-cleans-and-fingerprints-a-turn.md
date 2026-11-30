# 0024. The speech server can clean a turn and fingerprint its voice; projects decide what to drop

**Status:** Accepted · **Date:** 2026-11-29

## Decision

The speech server takes a second voice out of a turn and measures whose voice it is, when a request asks. Every project
reaches it through the gateway ([decision 0023](0023-one-speech-gateway.md)), so one tuned copy serves them all.

- `POST /stt?...&clean=1` runs Hush (Weya AI's DeepFilterNet3, fine-tuned to treat a second voice as noise) over the whole
  turn before it is recognised. The reply adds `cleaned` and `removed_db` (how much Hush took out).
- `POST /stt?...&embed=1` adds `voice` (the 192-number speaker embedding from 3D-Speaker's ERes2Net, unit length),
  `speech_s` (seconds of speech) and `voice_model` (the model and its checksum), all measured on **the turn as sent**, even
  with `clean=1`. `embed=cleaned` measures the turn after Hush instead.
- `POST /voice/embed[?clean=1]` returns the embedding alone, for a setup sentence. No stack is loaded for it.
- Both flags are off by default. `/stt` without them answers exactly as before.
- **The server and the gateway never keep a print or decide.** A project stores its own users' prints (Owlswift: per
  learner, in its database), compares each turn's `voice` with the print, and decides what to drop.
- The speaker model is pinned by checksum, and a file with any other checksum is refused. The reply names the model, so a
  project re-learns a print made by another one.
- Where Hush's library isn't built or its model is missing, `clean=1` passes the audio through, says `cleaned: false` and
  logs it once. It is never an error. The same holds for `embed=1` (`voice: null`); `/voice/embed` answers 503
  `voice_match_off`, since it has nothing else to give.

## Why

Owlswift's voice tutor answers whoever is talking in the room, because its browser speech detector sends any speech to
`/stt` (study-os `specs/voice-room-filter.md`). design-bakery's call worker already solved most of this with Hush and a
voice match, but only inside that worker. On 2026-11-29 the owner approved moving both into the shared speech gateway, so
that every project gets one tuned copy, with Owlswift keeping each learner's voiceprint in its own database (the spec's
owner decisions of that date).

The voice is measured before Hush because Hush works too well for it. Over a lone roommate's turn, Hush turns the roommate
down to a short scrap (often under the 1 s a project needs to judge a voice) that the recogniser still turns into words, so
fingerprinting the cleaned turn let 45% of the room's turns through at a 0.25 cut-off, against 9% measured on the turn as
sent (the scenario set, [docs/voice-room-filter.md](../voice-room-filter.md)). Hush still earns its place in the words: with
a roommate or a TV under the learner it keeps more of their words out of the transcript.

Keeping the decision out of the server keeps the gateway stateless (it pins calls, nothing more) and leaves each project its
own rules: Owlswift has signed-in learners and a setup sentence; design-bakery's visitors are anonymous and their print is
learnt from a call's first turns.

## Consequences

- The scenario set (`demo/live-site/speech/room_scenarios.py`) measures the drop rules a project would use, from files; its
  numbers are in [docs/voice-room-filter.md](../voice-room-filter.md). They come from macOS `say` voices, so they are a floor
  until real recordings join the set.
- Hush's library builds for arm64 macOS (built on a MacBook Air, 2026-11-29) as well as Linux (design-bakery's image builds
  the same commit), so the Pro can run it once
  `demo/live-site/speech/get_room_filter.sh` has built it there. The Windows PC has no build yet: `clean=1` passes through.
- `clean=1` costs about 0.25 ms per 10 ms of audio on an M-series CPU (87 ms for a 3.5 s turn), before recognition starts.
  `embed=1` runs beside recognition.
- The cut-off is each project's. On `say` voices only 0.32 met the spec's 2% targets both ways, and 0.32 is the cut-off that
  dropped the owner's real lines in design-bakery with a one-turn print, so it waits for real recordings.
- A merge restarts the Pro's speech server as every merge does; without the model files there, both flags degrade as above.
