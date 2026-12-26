# okaypic-video-skill

A [Claude Code](https://claude.com/claude-code) skill for making short films, episodic series and
ads with AI video through the [okaypic.com](https://okaypic.com) API — plus the small toolchain
we use ourselves: reference sheets, batch rendering, a local editing UI with English/Chinese
captions, and a one-command final cut.

It is the workflow behind **GOBLIN CITY**, an 11-episode urban-legend series whose first episode
(28 shots rendered, two takes each, cut to 3:52) cost about US$6 in API calls and an afternoon.
`examples/goblin-city-ep01/` has the real shot list and edit decisions.

## Watch: GOBLIN CITY · Episode 1 · The Liquidation

[![GOBLIN CITY episode 1](docs/goblin-city-ep01.jpg)](https://okaypic.com/agent-skill)

A founder bets his last payroll on a meme coin, is liquidated at 3:33 a.m., wakes up as a goblin
and is led down a manhole into Undertown. Every shot, voice and sound effect was generated with
MiniMax H3 through this skill; the cut and captions are `edit.py`.

**Watch:** [full episode, English captions](https://okaypic.b-cdn.net/marketing/goblin-city/goblin-city-ep01-en.mp4) (3:52) ·
[中文字幕](https://okaypic.b-cdn.net/marketing/goblin-city/goblin-city-ep01-zh.mp4) ·
[50-second teaser](https://okaypic.b-cdn.net/marketing/goblin-city/goblin-city-ep01-teaser-en.mp4)

```
plan  →  shot list  →  reference sheets  →  storyboards  →  takes  →  pick & cut  →  EN / ZH export
         shots.json    cast.json            longtake.py     gen_clips.py  editor.py     edit.py
```

**Whole scenes in one video.** Shots are MiniMax H3 clips of up to 15 s by default. A shot can also be
a long take: a scene with all its cuts as one video of up to 60 s (Muse Video 2.0, HappyWan,
Seedance), directed by a storyboard page drawn from your character sheets, so people, clothes and
light stay the same from cut to cut. See [docs/long-takes.md](docs/long-takes.md).

## Install the skill

```bash
npx skills add okaypic/okaypic-video-skill          # any agent that reads SKILL.md (skills.sh)
# or by hand, for one project
git clone https://github.com/okaypic/okaypic-video-skill .claude/skills/okaypic-video
# or for every project
git clone https://github.com/okaypic/okaypic-video-skill ~/.claude/skills/okaypic-video
```

Then in Claude Code: *"use the okaypic-video skill to make a 60-second ad for …"* or just
describe the video you want; the skill triggers on okaypic / AI video requests.

**Codex** reads the same `SKILL.md` (clone it into `~/.codex/skills/okaypic-video`). Codex draws
the character sheets with its own built-in image model, so only the video clips go through the
okaypic API.

New okaypic accounts get US$0.30 of free credit — enough for a few test clips. After that, top up
from US$5 by card; `python scripts/gen_clips.py ep01 --quote` shows exactly what a batch will cost first.

Requirements: Python 3.9+, `ffmpeg` + `ffprobe` on PATH, an okaypic API key
(`OKAYPIC_API_KEY` in the environment or a `.env` file). Get a key and read the API reference at
https://okaypic.com/api-docs .

No account? An agent with a USDC wallet (x402: Base, Solana, Polygon, Arbitrum, Avalanche or
Monad) can buy credit itself with `POST https://api.okaypic.com/api/agent/topup?amount=5` and save
the returned key with `python scripts/okaypic_api.py save-key okpk_...`. The skill never touches
wallet keys. Spending stops at `OKAYPIC_MAX_SPEND_USD` (default US$5 per project) until the user
says to go on. Details in SKILL.md.

## Use the scripts without Claude

```bash
export OKAYPIC_API_KEY=...
python scripts/fetch_fonts.py assets              # caption fonts (Noto, OFL)
python scripts/gen_sheets.py ep01                 # cast.json  -> ep01/refs/sheets/*.png
python scripts/gen_clips.py ep01                  # shots.json -> ep01/takes/*.mp4 (+ contact sheets)
python scripts/edit.py ep01 --autotime            # guess caption timings from the audio
python scripts/editor.py ep01                     # local editing UI at http://127.0.0.1:8765
python scripts/edit.py ep01 --lang zh             # or export from the command line
```

## What each piece does

| File | Role |
|---|---|
| `SKILL.md` | The skill: the workflow Claude follows, prompting rules, guardrails |
| `scripts/okaypic_api.py` | Minimal API client: `.env` key, idempotent submits, polling, inline base64 media |
| `scripts/gen_sheets.py` | Character sheets (front/profile close-ups + front/side/back full body) and location sheets from `cast.json` |
| `scripts/longtake.py` | Storyboard pages for long takes, and what each video model can do |
| `scripts/gen_clips.py` | Batch rendering from `shots.json`, MiniMax H3 or a long-take model per shot: 2 seeds per H3 shot, ≤18 in flight, resumable, `--quote` prices only what is left, 5-frame contact sheet per take |
| `scripts/edit.py` | Final cut: picks, trims, burned-in captions (en/zh), end card, per-clip levelling + −14 LUFS |
| `scripts/editor.py` + `editor.html` | Local editing UI: pick takes, trim, nudge captions while watching, write translations, export |
| `docs/` | File formats, H3 prompting guide, long takes, API cheat-sheet, editor manual |
| `examples/goblin-city-ep01/` | A finished episode's `shots.json`, `cast.json`, `edit.json` |

## The editing UI

`python scripts/editor.py ep01` serves a single page from the Python standard library — no npm,
no build step. Every shot is a card: the take video with the live caption overlay, take selector,
skip toggle, trim in/out (type or "set from playhead"), and the caption table with ±step nudges,
"start = playhead" buttons and English / Chinese text side by side. Changes save to `edit.json`
as you type; **Export EN** / **Export ZH** render `<output>_en.mp4` / `<output>_zh.mp4` in the
background and link the result when done.

![editor](docs/editor.jpg)

## Costs (okaypic list prices, Dec 2026)

| Step | Price |
|---|---|
| MiniMax H3 clip, 768p | US$0.01 per second → US$0.10 for 10 s |
| MiniMax H3 clip, 480p | US$0.007 per second |
| Long take, Muse Video 2.0, 720p | about US$0.016 per second → US$0.47 for 30 s |
| Character sheet or storyboard page, Nano Banana 3 or GPT Image 2.6 @ 2k | US$0.03 |
| Character sheet, Gemini 3.1 Flash | US$0.02 |

A 25-shot episode at two takes per shot is ~US$5. Failed tasks are refunded; retrying a request
with the same `client_request_id` never charges twice.

**Resuming a batch that died halfway** (`gen_clips.py` keeps its state in `takes/state.json`):
finished takes are skipped, takes already submitted are polled rather than resubmitted, and only
what is left is quoted and submitted. A submit whose response was lost is resent with the same
`client_request_id`, so the API returns the original task instead of charging again. A failed
take was refunded; it is retried once under a new id.

## Related

[okaypic-music-video-skill](https://github.com/okaypic/okaypic-music-video-skill): music videos cut to
your song, with lip-sync. [okaypic-ads-skill](https://github.com/okaypic/okaypic-ads-skill): product ads.

## License

MIT. Fonts fetched by `fetch_fonts.py` are Noto (SIL Open Font License).
