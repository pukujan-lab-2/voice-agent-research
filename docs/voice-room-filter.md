# Hearing the caller, not the room

A learner says "What is seven times eight?" while their roommate asks across the room whether the cat was fed. Both are
speech, so a browser speech detector sends both to `/stt`, and a tutor answers both. The speech server can now help a project
tell them apart: it takes a second voice out of a turn (Hush) and says whose voice the turn is in, as numbers (a speaker
embedding). The project keeps each user's voice print and decides what to drop. The server and the gateway keep nothing
([decision 0024](decisions/0024-speech-server-cleans-and-fingerprints-a-turn.md)).

This is step 1 of Owlswift's voice plan (study-os `specs/voice-room-filter.md`). It ports the two layers design-bakery's call
worker already runs (`voice-agent/hush.py`, `voice-agent/voiceprint.py` there) into the shared speech server.

## The API

| Request | Reply adds |
|---|---|
| `POST /stt?...&clean=1` | `cleaned`: true when Hush ran over the turn before it was recognised, false when Hush is off on this server (the audio is recognised as it came). |
| `POST /stt?...&clean=1` (also) | `removed_db`: how much Hush took out of the turn, in dB. |
| `POST /stt?...&embed=1` | `voice`: the speaker embedding of the turn as sent, even with `clean=1` (192 numbers, unit length; `null` when the model is off here). `speech_s`: seconds of speech in the turn as sent. `voice_model`: the model and the start of its checksum. `embed=cleaned` measures the turn after Hush instead; the results below say why that is not the default. |
| `POST /voice/embed[?clean=1]` | Only `voice`, `speech_s`, `voice_model`, `ms`: a setup sentence's embedding, with no recognition and no stack loaded (`clean=1` embeds it after Hush, to compare with `embed=cleaned` turns). 503 `voice_match_off` when the model is missing. |

Without `clean` or `embed`, `/stt` answers exactly as before. The body is the same as `/stt`'s: a WAV, or 16 kHz mono float32.
Through the gateway, both go to the call's server like any speech request (`X-Speech-Call` pins them).

A project compares a turn's `voice` with its stored print by a dot product (both are unit length, so it is the cosine). It
should store `voice_model` with the print and re-learn a print made by another model.

## Setting it up on a speech server

```bash
demo/live-site/speech/get_room_filter.sh
```

It fetches the speaker model (3D-Speaker ERes2Net, VoxCeleb English) and Hush's model (the 8 MB ONNX bundle from
huggingface.co/weya-ai/hush), checks each against the checksum pinned in `voiceprint.py` and `hush.py`, and builds Hush's
library from its source at the pinned commit when `cargo` (Rust 1.85 or newer) is installed. Then restart the speech server;
its log says `hush on` and `voice match on: eres2net-sv-en-voxceleb-16k@c4947caf150b`, and `GET /health` has `hush` and
`voice_match`.

- **The speaker model's pin** is the file sherpa-onnx re-uploaded on 2026-11-19 (re-exported with a newer PyTorch; its weights
  and graph are the same as before). A pin on the older checksum broke a design-bakery deploy (TASK-DB-0167 there).
- **Hush's library** builds on arm64 macOS (3 min 27 s on a MacBook Air with Rust 1.85, 2026-11-29) as well as Linux, where
  design-bakery's image builds it. Where it isn't built (the Windows PC today, or a host with no Rust), `clean=1` passes the
  audio through and says so once in the log. It is never an error.
- Settings: `HUSH=off`, `HUSH_LIB`, `HUSH_MODEL`, `HUSH_ATTEN_DB` (default 100, no limit), `HUSH_DELAY_SAMPLES` (default 160),
  `VOICE_MATCH_MODEL`.

Hush runs over the finished turn in 10 ms hops on a session of its own, then the clip is lined up again: its output trails its
input by one hop (160 samples). Measured on a `say` sentence: lined up at 160 samples the cleaned clip correlates 0.998 with
the input; at 0 or 320 it doesn't line up at all.

## How we know it works

`demo/live-site/speech/room_scenarios.py` makes a room from files and scores it. Nothing is played aloud: every clip is written
as a WAV, its RMS level is logged, and the turns go to a local speech server (never a production one).

```bash
demo/live-site/speech/.venv/bin/python demo/live-site/speech/room_scenarios.py --url http://127.0.0.1:8899 --out /tmp/room --json room.json
```

Per learner voice (four macOS `say` voices: Samantha, Daniel, Karen, Rishi; other people are six other `say` voices), 91 turns:

- the learner alone: 12 lines, and 6 short answers ("Yes.", "Seven.")
- the learner 6 dB quieter, the same 12 lines: design-bakery's TASK-DB-0158 failure, where the owner's own lines were dropped
- a second person across the room at two volumes (about 10 and 18 dB under the learner), 6 lines each
- a TV: speech over music and hiss, 4 lines
- the tutor's own voice coming back, from the server's real `/tts` voice, 4 lines
- the learner talking to someone by name ("Hey Campos, can you grab me a coffee?"), 2 lines
- the learner talking over the roommate, 3 lines
- the metamorphic set: 4 learner lines, each with a second person, a TV or the tutor's echo mixed in at three levels (16, 10
  and 6 dB under the learner), 36 turns. Each must get the same decision as the line alone and nearly the same words (word
  error rate against the line alone at most 0.2).

Every clip has a small room's reverb and a laptop mic's hiss. Each turn goes through the server three ways: raw
(`embed=1`), clean (`clean=1&embed=1`) and clean voice (`clean=1&embed=cleaned`). A kept turn whose text is empty gets no
answer, so it counts as dropped. The decision is the one Owlswift's spec proposes (part 2):
under 1 s of speech a turn is kept unjudged; under the cut-off (0.18) it is dropped as another voice; three words or fewer
that the recogniser was unsure of (confidence under 0.7) are dropped unless the voice scores 0.4 or more; otherwise kept.
The learner's print is made two ways: a 10 s setup sentence through `/voice/embed`, and the mean of their first three turns.

### Results (2026-11-29, a local server on a MacBook Air: 364 turns each way through the server, 1,092 in all)

Measured on the turn as sent, a learner's voice and other voices sit far apart, and Hush helps the words but must not be what
the voice is measured on. With Hush for the words and a 10 s setup sentence for the print:

| Cut-off | Learner turns wrongly dropped | Room turns wrongly answered |
|---|---|---|
| 0.18 (design-bakery's, the spec's start) | 1 of 276 (0.4%) | 16 of 80 (20.0%) |
| 0.25 | 1 of 276 (0.4%) | 7 of 80 (8.8%) |
| 0.32 | 1 of 276 (0.4%) | 1 of 80 (1.2%) |

The three ways through the server, at the 0.25 cut-off with the setup print (the full table for every cut-off and both
prints is in [voice-room-filter-results.json](voice-room-filter-results.json), and `room_scenarios.py --analyse` prints it from a run's JSON):

| Way | Learner wrongly dropped | Room wrongly answered | Metamorphic word checks failed |
|---|---|---|---|
| raw: `embed=1` | 0 of 276 | 9 of 80 (11.2%) | 44 of 144 |
| clean: `clean=1&embed=1` (Hush for the words, the voice of the turn as sent) | 1 of 276 | 7 of 80 (8.8%) | 27 of 144 |
| clean voice: `clean=1&embed=cleaned` (the voice after Hush too) | 1 of 276 | 36 of 80 (45.0%) | 27 of 144 |

What the numbers say:

1. **The quieter learner is never dropped.** All 48 lines 6 dB down were kept in every way and at every cut-off; they scored
   0.73 to 0.89 against the setup print, the same as at full volume (0.75 to 0.90). TASK-DB-0158's failure came from a
   print learnt from one 1.5 s turn; a 10 s setup print, or the mean of three turns (0.72 to 0.95), doesn't show it here.
2. **Fingerprint the turn as sent, not the cleaned one.** Over a lone roommate, Hush turns them down to a scrap under the 1 s a
   voice needs to be judged, and the recogniser still finds words in it ("Did you feed the cap already?"). Measured after
   Hush, 45% of the room got answered. That is why `embed=1` measures the turn as sent even with `clean=1`.
3. **Hush keeps the room out of the learner's words.** With a second person, a TV or the tutor's echo mixed under a learner
   line, the decision never changed (144 of 144 the same as the line alone), but the transcript picked up the background's
   words ("What is 7 times 8? The storm is expected to reach the coast by Friday."). A word error rate over 0.2 against the
   line alone happened in 44 of 144 raw and 27 of 144 with Hush, mostly with the background only 6 dB under the learner.
4. **The margin is thin when the room is under the learner.** Other voices alone scored at most 0.37 (a roommate across the
   room); the learner with a TV under them scored as low as 0.45. A cut-off between suits these voices; real people are
   closer together than `say` voices, so the cut-off needs real recordings before it is set.
5. **Voices can't catch the learner talking to someone else.** "Hey Campos, can you grab me a coffee?" is the learner's own
   voice (0.78 to 0.88): all 8 were answered in every way. That needs the wake word or the addressee check (spec part 4).
6. **Hush lost one short answer.** Karen's "Forty two." was recognised raw and came back empty after Hush (1 of 24 short
   answers). The other 23 were kept.

Score spread against the setup print, turns with at least 1 s of speech (the clean way; raw is the same, since the voice is
measured on the same audio):

| Who | Turns | Lowest | Median | Highest |
|---|---|---|---|---|
| learner alone | 48 | 0.75 | 0.84 | 0.90 |
| learner 6 dB quieter | 48 | 0.73 | 0.83 | 0.89 |
| learner over the roommate | 12 | 0.58 | 0.79 | 0.87 |
| learner + second person under them | 48 | 0.57 | 0.79 | 0.90 |
| learner + TV under them | 48 | 0.45 | 0.72 | 0.87 |
| learner + tutor's echo under them | 48 | 0.52 | 0.78 | 0.89 |
| second person, loud | 21 | 0.07 | 0.17 | 0.32 |
| second person, quiet | 24 | 0.03 | 0.15 | 0.37 |
| TV | 16 | 0.02 | 0.10 | 0.27 |
| tutor's echo | 16 | 0.03 | 0.08 | 0.16 |

Against the spec's proposed targets (at most 2% of the learner's turns wrongly ignored, at most 2% of other turns wrongly
answered), only the 0.32 cut-off meets both on these voices, and 0.32 is the cut-off that dropped the owner's real lines in
design-bakery with a one-turn print. Real recordings decide it.

How much Hush took out (`removed_db`): a learner at the laptop 0.3 to 10.9 dB, a second person across the room 3.9 to 42.4 dB
(a quiet one 15.5 or more). It overlaps too much to drop on alone. Hush cost 0.25 ms per 10 ms of audio here (87 ms for a
3.5 s turn); a turn's recognition took a median 368 ms with Hush and 431 ms without on this machine.

### Caveats

- Every voice is a macOS `say` voice in a simulated room. A speaker model separates those more easily than two real people,
  and Hush may treat a real room differently. The first try of this set had a far too reverberant "near" room (its tail 7 dB
  louder than the direct sound); Hush took most of that tail out and with it the learner's level. The room now has the
  direct sound 8 dB over the tail near the mic and level with it across the room.
- "Said again within 30 s" and "Answer this" (spec part 2) are not in the set: they need a conversation, not single turns.
- The 80 room turns make a 1.2% rate one turn; the rates move in steps that size.
- Next: real recordings of the owner (and Teresa if she agrees) on a phone and a laptop mic, which the script can't read yet,
  and a hidden holdout set that tuning never sees.
