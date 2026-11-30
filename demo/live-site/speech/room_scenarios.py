"""A learner in a noisy room, from files: which turns a project would keep or drop using the speech server's clean=1 and embed=1,
against what it should have done (docs/voice-room-filter.md has the numbers). Nothing is played aloud; every clip is made and
checked as a file (its RMS level is logged), and the WAVs are kept in --out for listening later with headphones if wanted.

The room, per learner voice: the learner alone (long lines and short answers), the learner 6 dB quieter (design-bakery's
TASK-DB-0158 failure: the owner's own lines dropped), a second person at two volumes, a TV (speech over music and hiss), the
tutor's own voice coming back (the server's real /tts voice), the learner talking to someone by name, and the learner talking
over the roommate. Then the metamorphic set: the same learner lines with each background mixed in at three levels must get the
same decision and nearly the same words as the line alone.

People are macOS `say` voices (so this runs on a Mac), with a small room's reverb and a laptop mic's noise floor added. A
speaker model separates `say` voices more easily than two real people, so treat these numbers as a floor until real phone and
laptop recordings join the set (not yet).

The decision is the one the Owlswift spec proposes (specs/voice-room-filter.md, part 2), applied here to measure it; the server
itself never decides or keeps a print:
  under MIN_S of speech: kept, not judged · score under CUTOFF: dropped (other voice) · three words or fewer, confidence under
  0.7 and score under 0.4: dropped (unsure) · otherwise kept.
The learner's print is made two ways: a 10 s setup sentence through /voice/embed, and the mean of their first three kept turns.
A kept turn whose text is empty gets no answer, so it counts as dropped. Three ways through the server are compared: raw
(embed=1), clean (clean=1&embed=1: Hush for the words, the voice of the turn as sent) and clean voice (embed=cleaned).

  local server:  speech/.venv/bin/python speech/server.py --port 8899   (models in speech/models; Hush as in docs/voice-room-filter.md)
  run:           speech/.venv/bin/python speech/room_scenarios.py --url http://127.0.0.1:8899 --out /tmp/room --json room.json
  score again:   speech/.venv/bin/python speech/room_scenarios.py --analyse room.json
"""
from __future__ import annotations

import argparse, io, json, os, re, subprocess, tempfile, time, urllib.request, wave

import numpy as np

RATE = 16000
MIN_S = 1.0
CUTOFF = 0.18
UNSURE_CONFIDENCE = 0.7
UNSURE_VOICE = 0.4
LEARNERS = ['Samantha', 'Daniel', 'Karen', 'Rishi']
OTHERS = ['Moira', 'Tessa', 'Aman', 'Reed (English (US))', 'Flo (English (UK))', 'Shelley (English (US))']
SETUP = ('The owl flew over the quiet river at dusk, counting the stars as they came out one by one, '
         'and wondered how far away the brightest one might be.')
LINES = ['What is seven times eight?', 'Can you explain why the sky looks blue during the day?',
         'I think the answer is the mitochondria.', 'Wait, can you go back to the part about fractions?',
         'So the bigger the denominator, the smaller each piece is?', 'How do plants get their energy from sunlight?',
         'I got twelve for the second question.', 'Could you give me another example of a metaphor?',
         "I'm not sure I understand the difference between weather and climate.", 'Let me try the next one on my own.',
         'Why does ice float on water?', 'Okay, so photosynthesis happens in the leaves.']
SHORT = ['Yes.', 'Seven.', 'Okay.', 'No.', 'Forty two.', 'I think so.']
ROOMMATE = ['Did you feed the cat already?', "I'm going to the store, do you need anything?", 'Have you seen my keys anywhere?',
            "No, it's in the fridge.", 'Are you on a call right now?', 'Can you turn that down a little?']
TV = ['And in other news, the storm is expected to reach the coast by Friday.',
      'Stay tuned after the break for the final scores from tonight.',
      'Researchers say the new bridge will cut travel times by half.', 'Get thirty percent off every mattress this weekend only.']
ECHO = ["Great question. Seven times eight is fifty six.", "That's right. The denominator tells you how many pieces there are.",
        "Let's try another one together. What is nine times six?", 'Nice work. You got the second question right.']
NAMED = ['Hey Campos, can you grab me a coffee?', 'Mom, I am doing my homework right now.']


# --- audio from files: made, never played


def say(voice: str, text: str) -> np.ndarray:
    with tempfile.TemporaryDirectory() as d:
        path = os.path.join(d, 'line.wav')
        subprocess.run(['say', '-v', voice, '-o', path, '--file-format=WAVE', f'--data-format=LEI16@{RATE}', text], check=True)
        return read_wav(path)


def read_wav(path: str) -> np.ndarray:
    with wave.open(path) as w:
        assert w.getframerate() == RATE and w.getnchannels() == 1, path
        return np.frombuffer(w.readframes(w.getnframes()), dtype='<i2').astype('float32') / 32768


def wav_bytes(x: np.ndarray) -> bytes:
    buf = io.BytesIO()
    with wave.open(buf, 'wb') as w:
        w.setnchannels(1)
        w.setsampwidth(2)
        w.setframerate(RATE)
        w.writeframes((np.clip(x, -1, 1) * 32767).astype('<i2').tobytes())
    return buf.getvalue()


def rms_db(x: np.ndarray) -> float:
    return round(float(20 * np.log10(np.sqrt(np.mean(np.square(x, dtype='float64'))) + 1e-12)), 1)


def room(x: np.ndarray, rng, far: bool) -> np.ndarray:
    """A small room: the direct sound plus a decaying tail. Near the mic (a learner at a laptop) the direct sound is 8 dB louder
    than the tail and the tail lasts 0.3 s; across the room they are equal and it lasts 0.5 s. (A first try had the near tail
    7 dB louder than the direct sound, far wetter than a laptop hears, and Hush rightly took most of it out.)"""
    rt60, drr_db = (0.5, 0.0) if far else (0.3, 8.0)
    n = int(RATE * rt60)
    t = np.arange(n) / RATE
    tail = rng.standard_normal(n) * np.exp(-6.9 * t / rt60)
    tail[:int(RATE * 0.004)] = 0
    tail *= np.sqrt(10 ** (-drr_db / 10) / np.sum(tail ** 2))
    ir = tail.astype('float64')
    ir[0] = 1.0
    size = 1 << int(np.ceil(np.log2(len(x) + n)))
    wet = np.fft.irfft(np.fft.rfft(x, size) * np.fft.rfft(ir, size), size)[:len(x) + n]
    return (wet / np.sqrt(np.sum(ir ** 2))).astype('float32')  # the same energy as the dry line


def music(seconds: float, rng) -> np.ndarray:
    """A TV's backing track: a few chords and a beat, quieter than the speech over it."""
    t = np.arange(int(RATE * seconds)) / RATE
    out = np.zeros_like(t)
    for i, root in enumerate([196.0, 220.0, 174.6, 246.9] * 8):
        seg = (t >= i * 0.8) & (t < (i + 1) * 0.8)
        for k in (1, 1.25, 1.5):
            out[seg] += np.sin(2 * np.pi * root * k * t[seg]) * np.exp(-2 * (t[seg] - i * 0.8))
    beat = (np.sin(2 * np.pi * 2 * t) > 0.97) * rng.standard_normal(len(t))
    return ((out / 3 + beat * 0.5) * 0.3).astype('float32')


def at(x: np.ndarray, db: float) -> np.ndarray:
    """x set to a level in dBFS (RMS over its loud part)."""
    loud = x[np.abs(x) > np.abs(x).max() * 0.05] if len(x) else x
    cur = np.sqrt(np.mean(loud ** 2)) if len(loud) else 1.0
    return (x * (10 ** (db / 20) / max(cur, 1e-9))).astype('float32')


def mix(a: np.ndarray, b: np.ndarray, start_s: float = 0.0) -> np.ndarray:
    s = int(RATE * start_s)
    out = np.zeros(max(len(a), s + len(b)), dtype='float32')
    out[:len(a)] += a
    out[s:s + len(b)] += b
    return out


def mic(x: np.ndarray, rng) -> np.ndarray:
    """A laptop mic: half a second of room tone at each end (the browser's speech detector keeps a little) and hiss at -62 dBFS."""
    pad = np.zeros(int(RATE * 0.5), dtype='float32')
    x = np.concatenate([pad, x, pad])
    return (x + rng.standard_normal(len(x)).astype('float32') * 10 ** (-62 / 20)).astype('float32')


# --- the decision, as a project would make it


def decide(score: float | None, speech_s: float, words: int, confidence: float | None, cutoff: float = CUTOFF) -> tuple[bool, str]:
    """(kept, reason): the Owlswift spec's part 2, in its order. Repeats ("said again within 30 s") are not in this set."""
    if score is None or speech_s < MIN_S:
        return True, 'not judged'
    if score < cutoff:
        return False, 'other voice'
    if words <= 3 and confidence is not None and confidence < UNSURE_CONFIDENCE and score < UNSURE_VOICE:
        return False, 'unsure'
    return True, 'kept'


def words_of(s: str) -> list[str]:
    return re.findall(r"[a-z0-9']+", s.lower())


def wer(ref: str, hyp: str) -> float:
    """Word error rate of hyp against ref (edits over the reference's words)."""
    r, h = words_of(ref), words_of(hyp)
    if not r:
        return float(bool(h))
    d = list(range(len(h) + 1))
    for i, rw in enumerate(r, 1):
        prev, d[0] = d[0], i
        for j, hw in enumerate(h, 1):
            prev, d[j] = d[j], min(d[j] + 1, d[j - 1] + 1, prev + (rw != hw))
    return d[len(h)] / len(r)


def unit(v) -> np.ndarray:
    v = np.asarray(v, dtype='float64')
    n = np.linalg.norm(v)
    return v / n if n else v


# --- the server


class Server:
    def __init__(self, url: str):
        self.url = url.rstrip('/')

    def post(self, path: str, body: bytes, ctype: str = 'audio/wav') -> dict:
        req = urllib.request.Request(self.url + path, data=body, headers={'content-type': ctype}, method='POST')
        with urllib.request.urlopen(req, timeout=120) as r:
            return json.load(r)

    def stt(self, x: np.ndarray, pipe: str) -> dict:
        q = {'raw': 'embed=1', 'clean': 'clean=1&embed=1', 'clean voice': 'clean=1&embed=cleaned'}[pipe]
        return self.post('/stt?stack=english-fast&lang=en&' + q, wav_bytes(x))

    def embed(self, x: np.ndarray, pipe: str) -> dict:
        return self.post('/voice/embed' + ('?clean=1' if pipe == 'clean voice' else ''), wav_bytes(x))

    def tutor(self, text: str) -> np.ndarray:
        req = urllib.request.Request(self.url + '/tts', data=json.dumps({'text': text, 'stack': 'english-fast', 'lang': 'en'}).encode(),
                                     headers={'content-type': 'application/json'}, method='POST')
        with urllib.request.urlopen(req, timeout=120) as r:
            rate = int(r.headers.get('x-sample-rate') or 24000)
            pcm = np.frombuffer(r.read(), dtype='<i2').astype('float32') / 32768
        return np.interp(np.arange(0, len(pcm), rate / RATE), np.arange(len(pcm)), pcm).astype('float32')


# --- the set


def build(learner: str, others: list[str], tutor_lines: dict, seed: int) -> list[dict]:
    """Every turn for one learner: who, the words said, the clip, what should happen, and its group for the tables."""
    rng = np.random.default_rng(seed)
    def near(x):
        return room(x, rng, far=False)

    def far(x):
        return room(x, rng, far=True)
    roommate, tv_voice = others[0], others[1]
    turns = []

    def add(group, who, text, clip, expect, base=None, extra=None):
        turns.append({'group': group, 'who': who, 'text': text, 'clip': mic(clip, rng), 'expect': expect, 'base': base, **(extra or {})})

    mine = {line: near(at(say(learner, line), -24)) for line in LINES}
    for line in LINES:
        add('learner', learner, line, mine[line], 'keep')
    for line in SHORT:
        add('short answer', learner, line, near(at(say(learner, line), -24)), 'keep')
    for line in LINES:
        add('learner -6 dB', learner, line, mine[line] * 10 ** (-6 / 20), 'keep')
    for i, line in enumerate(ROOMMATE):
        add('second person, loud', roommate if i % 2 == 0 else others[2], line, far(at(say(roommate if i % 2 == 0 else others[2], line), -30)), 'drop')
        add('second person, quiet', roommate if i % 2 == 0 else others[2], line, far(at(say(roommate if i % 2 == 0 else others[2], line), -38)), 'drop')
    for line in TV:
        speech = far(at(say(tv_voice, line), -32))
        add('TV', tv_voice, line, mix(speech, at(far(music(len(speech) / RATE, rng)), -40)), 'drop')
    for line in ECHO:
        add("tutor's echo", 'tutor', line, far(at(tutor_lines[line], -33)), 'drop')
    for line in NAMED:
        add('talking to someone by name', learner, line, near(at(say(learner, line), -24)), 'drop', extra={'layer': 'addressee'})
    for line, other in zip(LINES[:3], ROOMMATE[1:4], strict=True):
        add('learner over the roommate', learner, line, mix(mine[line], far(at(say(roommate, other), -32)), 0.4), 'keep',
            extra={'over': other})
    # The metamorphic set: the same learner line with each background at three levels, against the line alone.
    for line in LINES[:4]:
        backs = {'second person': far(say(roommate, ROOMMATE[0])),
                 'TV': mix(far(say(tv_voice, TV[0])), at(music(4, rng), -14)),
                 "tutor's echo": far(tutor_lines[ECHO[0]])}
        for name, back in backs.items():
            for db in (-40, -34, -28):  # the learner's speech is near -24 dBFS: 16, 10 and 6 dB louder than the background
                add(f'learner + {name} {db} dBFS', learner, line, mix(mine[line], at(back, db), 0.2), 'keep', base=line,
                    extra={'meta': name, 'level': db})
    return turns


def run(server: Server, turns: list[dict], pipe: str, setup_clip: np.ndarray, out: str | None, tag: str) -> dict:
    """Every turn through /stt, and the setup sentence through /voice/embed. pipe: raw (embed=1), clean (clean=1&embed=1: Hush
    for the words, the voice of the turn as sent) or clean voice (clean=1&embed=cleaned: the voice after Hush too)."""
    setup = server.embed(setup_clip, pipe)
    for i, t in enumerate(turns):
        if out:
            with open(os.path.join(out, f'{tag}-{i:03d}-{re.sub(r"[^a-z0-9]+", "-", t["group"].lower())}.wav'), 'wb') as f:
                f.write(wav_bytes(t['clip']))
        r = server.stt(t['clip'], pipe)
        t[pipe] = {k: r.get(k) for k in ('text', 'confidence', 'speech_s', 'voice', 'cleaned', 'removed_db', 'ms', 'voice_model')}
        t['rms_db'] = rms_db(t['clip'])
    return {k: setup.get(k) for k in ('voice', 'speech_s', 'cleaned', 'removed_db', 'ms', 'voice_model')}


# --- scoring, from the saved replies (so it can be run again with --analyse, without a server)

PIPES = ('raw', 'clean', 'clean voice')
CUTOFFS = (0.18, 0.25, 0.32)
RULES = ('spec',)


def prints_of(turns: list[dict], setup: dict, pipe: str) -> dict:
    """The learner's print two ways: the setup sentence, and the mean of their first three turns (design-bakery's fix)."""
    first = [unit(t[pipe]['voice']) for t in turns if t['group'] == 'learner'][:3]
    return {'setup': unit(setup['voice']), 'turns': unit(np.mean(first, axis=0))}


def outcome(t: dict, pipe: str, p: np.ndarray, cutoff: float, rule: str) -> tuple[bool, str, float | None]:
    """(answered, why, score). A kept turn whose text is empty gets no answer either."""
    r = t[pipe]
    s = float(unit(r['voice']) @ p) if r['voice'] else None
    kept, why = decide(s, r['speech_s'] or 0, len(words_of(r['text'])), r['confidence'], cutoff)
    if kept and not r['text'].strip():
        return False, 'no words', s
    return kept, why, s


def group_of(t: dict) -> str:
    return f"learner + {t['meta']}" if t.get('meta') else t['group']


def analyse(report: dict) -> dict:
    """Rates, score spread and the metamorphic checks for each pipeline (raw, clean), print, cut-off and rule."""
    out = {}
    pipes = [p for p in PIPES if all(p in per for per in report['learners'].values())]
    for pipe in pipes:
        for pname in ('setup', 'turns'):
            for cutoff in CUTOFFS:
                for rule in RULES:
                    key = f'{pipe} / {pname} print / cut-off {cutoff} / {rule}'
                    tot = {'learner_turns': 0, 'wrongly_dropped': 0, 'other_turns': 0, 'wrongly_answered': 0, 'named_turns': 0,
                           'named_answered': 0, 'groups': {}, 'scores': {}, 'drops': {}, 'meta_checks': 0, 'meta_fails': [],
                           'quiet_turns': 0, 'quiet_dropped': 0}
                    for learner, per in report['learners'].items():
                        turns = [t for t in report['turns'] if t['learner'] == learner]
                        p = prints_of(turns, per[pipe]['setup'], pipe)[pname]
                        res = {id(t): outcome(t, pipe, p, cutoff, rule) for t in turns}
                        alone = {t['text']: t for t in turns if t['group'] == 'learner'}
                        for t in turns:
                            answered, why, s = res[id(t)]
                            g = tot['groups'].setdefault(group_of(t), {'turns': 0, 'wrong': 0})
                            g['turns'] += 1
                            g['wrong'] += answered != (t['expect'] == 'keep')
                            if s is not None and (t[pipe]['speech_s'] or 0) >= MIN_S:
                                tot['scores'].setdefault(group_of(t), []).append(s)
                            if t.get('layer') == 'addressee':
                                tot['named_turns'] += 1
                                tot['named_answered'] += answered
                            elif t['expect'] == 'keep':
                                tot['learner_turns'] += 1
                                if not answered:
                                    tot['wrongly_dropped'] += 1
                                    tot['drops'].setdefault(why, []).append(f"{learner}: {t['group']}: {t['text']}")
                            else:
                                tot['other_turns'] += 1
                                tot['wrongly_answered'] += answered
                            if t['group'] == 'learner -6 dB':
                                tot['quiet_turns'] += 1
                                tot['quiet_dropped'] += not answered
                            if t.get('meta'):
                                base = alone[t['base']]
                                same = answered == res[id(base)][0]
                                w = wer(base[pipe]['text'], t[pipe]['text'])
                                tot['meta_checks'] += 1
                                if not same or w > 0.2:
                                    tot['meta_fails'].append({'learner': learner, 'line': t['base'], 'with': t['meta'], 'level': t['level'],
                                                              'same_answer': same, 'wer': round(w, 2), 'heard': t[pipe]['text']})
                    tot['scores'] = {g: {'n': len(v), 'min': round(min(v), 2), 'median': round(float(np.median(v)), 2),
                                         'max': round(max(v), 2)} for g, v in tot['scores'].items()}
                    out[key] = tot
    return out


def summary(results: dict) -> None:
    for key, r in results.items():
        print(f"{key:48} wrongly dropped {r['wrongly_dropped']:3}/{r['learner_turns']} ({r['wrongly_dropped'] / r['learner_turns']:5.1%})"
              f"  wrongly answered {r['wrongly_answered']:2}/{r['other_turns']} ({r['wrongly_answered'] / r['other_turns']:5.1%})"
              f"  named answered {r['named_answered']}/{r['named_turns']}  metamorphic fails {len(r['meta_fails'])}/{r['meta_checks']}"
              f"  -6 dB dropped {r['quiet_dropped']}/{r['quiet_turns']}")


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('--url', default='http://127.0.0.1:8899')
    ap.add_argument('--learners', default=','.join(LEARNERS))
    ap.add_argument('--pipes', default=','.join(PIPES), help='which of raw, clean, clean voice to run')
    ap.add_argument('--out', default='', help='keep every clip here as a WAV')
    ap.add_argument('--json', default='', help='write the replies and the results here')
    ap.add_argument('--analyse', default='', help='score a saved --json file again, without a server')
    a = ap.parse_args()
    if a.analyse:
        with open(a.analyse) as f:
            report = json.load(f)
        report['results'] = analyse(report)
        summary(report['results'])
        if a.json:
            with open(a.json, 'w') as f:
                json.dump(report, f)
        return
    server = Server(a.url)
    if a.out:
        os.makedirs(a.out, exist_ok=True)
    t0 = time.time()
    tutor_lines = {line: server.tutor(line) for line in ECHO}
    report = {'learners': {}, 'turns': []}
    for n, learner in enumerate(a.learners.split(',')):
        others = [o for o in OTHERS if o != learner]
        others = others[n % len(others):] + others[:n % len(others)]
        turns = build(learner, others, tutor_lines, seed=n)
        rng = np.random.default_rng(100 + n)
        setup_clip = mic(room(at(say(learner, SETUP), -24), rng, far=False), rng)
        per = {}
        for pipe in a.pipes.split(','):
            per[pipe] = {'setup': run(server, turns, pipe, setup_clip, a.out, f'{learner.split()[0].lower()}-{pipe.replace(" ", "-")}')}
            print(f'[{time.time() - t0:6.0f}s] {learner} {pipe} done', flush=True)
        report['learners'][learner] = per
        report['turns'] += [{**{k: v for k, v in t.items() if k != 'clip'}, 'learner': learner} for t in turns]
    report['seconds'] = round(time.time() - t0)
    report['results'] = analyse(report)
    summary(report['results'])
    if a.json:
        with open(a.json, 'w') as f:
            json.dump(report, f)


if __name__ == '__main__':
    main()
