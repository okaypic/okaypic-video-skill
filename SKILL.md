---
name: okaypic-video
description: Make short films, episodic series and ads with AI video through the okaypic.com API (MiniMax H3 clips with generated voices; long takes of up to 60 s with Muse Video 2.0, HappyWan or Seedance; Nano Banana / GPT Image for character sheets and storyboards). Use when the user wants to write, generate, assemble or edit an AI-generated video, series episode, promo or ad with okaypic, or asks about okaypic's API. Covers planning the shot list, character reference sheets, storyboards, whole scenes as one video, batch rendering takes, picking takes from contact sheets, burned-in captions in English and Chinese, a local editing UI, and cost control.
---

# okaypic video skill

You are producing a video with the okaypic.com API: images for character/location reference
sheets, MiniMax H3 for 1–15 s clips with generated dialogue and sound, long-take models for whole
scenes of up to 30–60 s in one video, ffmpeg to cut it together. The scripts in `scripts/` do the mechanical work; your job is the creative work and
quality control. Everything below has been used to ship real episodes; follow it unless the user
asks for something else.

For a music video use the sister skill,
[okaypic-music-video](https://github.com/okaypic/okaypic-music-video-skill): it cuts to the song and
lip-syncs the singer.

## Setup (once)

- An API key: `OKAYPIC_API_KEY` in the environment or a `.env` file in the project, or the file
  `~/.okaypic/key` (never print it, never commit it). Keys: https://okaypic.com/api-docs .
  Prices: https://okaypic.com/pricing .
- No account? An agent with a USDC wallet can pay instead (x402, no sign-up): see "Paying with
  USDC" below.
- `ffmpeg` and `ffprobe` on PATH. Python 3.9+, stdlib only.
- Fonts for captions: `python scripts/fetch_fonts.py <project>/assets` (Noto Sans + Noto Sans SC,
  OFL). Optional `<project>/assets/logo.png` for the end card.
- Project layout the scripts expect:

```
project/
  .env                     OKAYPIC_API_KEY=...
  assets/fonts/            captions fonts (+ optional logo.png)
  ep01/
    cast.json              who/where to draw          -> refs/sheets/<name>.png
    shots.json             style + ordered shots      -> takes/<shot>_<take>.mp4 (+ .jpg contact sheet)
    edit.json              picks, trims, captions     -> <output>_en.mp4 / <output>_zh.mp4
```

## Workflow

Costs are small but real: one 10 s clip at 768p is US$0.10, a sheet US$0.02–0.03. Tell the user
the estimate before each paid step and **get their OK on the plan before generating anything**.

1. **Plan with the user.** Concept, tone, language, aspect ratio (16:9 unless they say
   otherwise; 9:16 for vertical dramas), length, and how to film it: short H3 clips, long takes, or
   both (see "Long takes" below). For a series, write an outline first (world, characters, per-episode hook
   and ending) and iterate until they sign off. Keep a `outline.md` in the project.
2. **Script as a shot list.** One shot = one H3 clip of 5–10 s, or one long take of a whole scene. For each shot: location, action
   beat by beat, the exact spoken lines in double quotes, the voice (age, accent, mood), sound.
   Write it in `docs/shots-format.md` form (`shots.json`). Put the hook in shot 1: the first three
   seconds decide whether anyone keeps watching. ≤ 12 words per line of dialogue; H3 is most
   reliable with short lines. Avoid on-screen text in prompts; overlay text in post instead.
3. **Reference sheets.** Write `cast.json` (see `docs/cast-format.md`) and run
   `python scripts/gen_sheets.py ep01`. Show the user the sheets (they are the faces every clip
   will inherit) and regenerate until approved.
   **If you have your own image tool, use it for the sheets** (e.g. Codex, which has
   an image model built in): run `python scripts/gen_sheets.py ep01 --prompts-only`, render each
   `refs/sheets/<name>.prompt.txt` with your tool as a 16:9 image (attach the entry's `ref` photo
   when it has one) and save it as `refs/sheets/<name>.png`. That costs the user nothing on
   okaypic. Fall back to the API (`gen_sheets.py ep01 --missing`) for anything your tool can't do.
   Agents without an image tool (Claude Code and most others) use `gen_sheets.py` directly.
   A user's photo of a person is the entry's `ref`, not the sheet itself: one photo shows one angle and
   one outfit, and the face drifts from the second clip on. Draw the sheet from it.
   Rules that matter:
   - State ethnicity, age, build and height explicitly; models default to a generic face otherwise.
   - One retained visual anchor per character (a tie, a scar, a hat) survives across styles.
   - A character who changes form (human → creature) needs one sheet per form.
   - Write positive descriptions only ("clean white background"), never "no text / no watermark":
     naming a thing summons it.
4. **Storyboards** (only for long takes with `"board": true`). `python scripts/longtake.py ep01`, then
   check every page and show it to the user before the video is paid for.
5. **Render takes.** `python scripts/gen_clips.py ep01` renders every shot × every seed (2 seeds
   is the sweet spot). Run it detached and tail `takes/run.log`; with 18 in flight a clip takes
   10–20 min, so a 25-shot episode is 30–60 min. Review the 5-frame contact sheets
   (`takes/<shot>_<take>.jpg`), not the videos: pick on character consistency first, then energy.
   Re-run only the shots that failed or misfired (`gen_clips.py ep01 07 12`); the script is
   resumable and never charges twice for the same `client_request_id`.
6. **Cut.** `python scripts/edit.py ep01 --autotime` fills caption timings from the audio; then
   `python scripts/editor.py ep01` opens the local editing UI (pick takes, trim heads/tails,
   nudge captions while watching, write Chinese captions, export EN/ZH). Or edit `edit.json` by
   hand and run `python scripts/edit.py ep01 --lang en`. Output: 720p in the `shots.json` ratio, CRF 20, loudness
   −14 LUFS, `+faststart`.
7. **Verify.** Make a frame sheet of the final file
   (`ffmpeg -i out.mp4 -vf "fps=1/8,scale=256:-1,tile=8x4" -frames:v 1 sheet.jpg`) and look at
   it. You cannot hear the audio: say so, and ask the user to listen once before posting,
   especially for caption timing.

## Prompting H3 (the part that decides quality)

- Start with the style sentence (`shots.json` "style" is prepended to every shot), then place,
  then action beat by beat, then dialogue in quotes with the voice described, then sound.
- Refer to reference sheets as "the man from <Picture 1>", in the order of the shot's `refs`.
  Say "the same ... lounge" in later shots for continuity.
- Keep `optimize_prompt: true` (okaypic rewrites plain English into H3's structured format using
  your references; no extra charge). Do not hand-write the structured format.
- Different seeds give different takes; the same seed does **not** reproduce a clip. Keep the
  takes you like.
- H3 writes real text on screens and signs sometimes, but not reliably; plan overlays.
- Crowds, exact blocking, or strict continuity with the previous shot: render the opening frame
  as an image first (reference sheets as `images`), then lock it with `first_frame` in the shot
  (ref_mode "okay"). See `docs/prompting-h3.md`. To carry on exactly where the previous shot stopped,
  set `"start_from": "<its id>"` instead: its last frame becomes this shot's first.
- Say it when nobody speaks ("No dialogue. Only the rain."), or H3 may make people talk. Lines are
  spoken in the language they are written in.
- Pace: a calm beat takes 3–5 s, a blow in a fight 1–2.5 s. Five actions in a 5 s clip come out as mush.
- Describe background people if the place should have any; otherwise it is empty.
- Loudness of generated takes varies by 15 dB. Every take gets a levelled copy
  (`takes/leveled/`, −16 LUFS) as soon as it is downloaded; the editor previews and `edit.py`
  renders from those copies, then normalises the programme to −14 LUFS. If a narration is still
  buried, set the clip's volume slider in the editor (or `"gain": {"02": 4}` in `edit.json`).

## Long takes (a whole scene as one video)

Many short clips drift: a new room, a new light, people swapping sides. For a scene that stays in one
place, set `"model"` on the shot and write its cuts as `beats`; the scene comes back as one video.
Full guide, models and prices: `docs/long-takes.md`. In short:

- `muse-video-2.0` (up to 60 s, 720p, ~US$0.16 per 10 s) is the one to start with; `happywan` goes to
  45 s, the `seedance-2.x` models to 30 s and cost several times more.
- `"board": true` draws a black-and-white storyboard from the sheets first (US$0.03 a page).
- Muse videos over 30 s fail more often. They are refunded and retried once; after that ask the user:
  one more try (`--retry`), or split into two of up to 30 s.
- One take per long shot unless it has its own `"seeds"`.

## Balance and top-ups

- Before a batch: `python scripts/gen_clips.py ep01 --quote` prints what is done, what is in
  flight (already paid) and what is left to render, with its cost and the current balance.
  Quote that line to the user. After a crash or a stopped run, quote again: a resume only
  charges for what is left.
- The scripts check the balance and stop with a top-up link when it won't cover the batch, or when
  the API answers 402 mid-batch (in-flight takes keep rendering and are downloaded). Tell the user
  plainly: what it costs, what is left, that they can top up from US$5 at
  https://okaypic.com/billing (card or WeChat Pay) or with USDC (below), and that re-running
  continues where it stopped.
  New accounts start with a small free credit that runs out after a few clips; say so before
  their first paid batch rather than after it fails.
- `GET /api/balance` returns `{"balanceCents": ...}` for the key.

### Paying with USDC (x402, no account)

If the user has no okaypic account but the agent has an x402-capable wallet tool (for example the
agentcash MCP server, or a script using `@x402/fetch`), the agent can buy credit itself:

1. Ask the user how much to load (US$1–500) and on which chain; spending their money needs a yes.
2. `POST https://api.okaypic.com/api/agent/topup?amount=5` through the wallet tool. The first
   answer is HTTP 402 with the price; the tool signs a USDC payment and resends. Accepted: USDC on
   Base, Solana, Polygon, Arbitrum, Avalanche or Monad. Pick the chain the wallet actually holds
   USDC on: some clients just take the first option offered (Base) without checking balances.
3. The answer carries an `apiKey`, shown once. Save it at once with
   `python scripts/okaypic_api.py save-key okpk_...` (writes `~/.okaypic/key`), then use the
   scripts as normal. `GET /api/agent/account` shows the balance; top up again the same way.
4. The answer also has a `claimUrl`. Give it to the user: opening it and signing in with Google
   shows everything the agent made on okaypic.com and moves the balance and the key to their
   account (the key keeps working). `gen_clips.py` prints the link again when a batch is done.

The skill never asks for, reads or stores a wallet's private key: signing stays in the wallet tool.
A lost key can be replaced by signing a message with the same wallet (`POST /api/agent/key/recover`,
https://okaypic.com/api.md).

### Spending limit

Every paid call is priced first with the free `POST /api/quote`, and the scripts keep a per-project
ledger (`.okaypic-spend.json` in the working directory, reset after 12 hours). When the next call
or batch would push spending past `OKAYPIC_MAX_SPEND_USD` (default 5.00) they stop with
"Budget stop" and charge nothing. Then ask the user, and continue only with their yes by re-running
with a higher limit, e.g. `OKAYPIC_MAX_SPEND_USD=10`. Never raise it on your own. `python
scripts/okaypic_api.py budget` prints what was spent and what is left.

## Guardrails

- Never put the API key in a prompt, a log, a commit, or a file you did not create for it.
- Before any paid batch, state the number of calls and the cost, and wait for approval unless the
  user already approved that batch.
- Keep `client_request_id` unique per take (`<project id>-<shot>_<take>-<attempt>`; the project id lives in
  `<ep>/.okaypic-id` — never copy that file into another project); retrying a timed-out
  request with the same id is free.
- Failed tasks are refunded; `content_violation` is never retryable — rewrite the prompt.
- Do not watch full videos to judge takes; use contact sheets, then only open the finalists.

## Files

- `scripts/okaypic_api.py` – API client (env/.env key, idempotency, inline base64 media, curl fallback)
- `scripts/gen_sheets.py` – character and location reference sheets from `cast.json`
- `scripts/longtake.py` – storyboard pages for long takes; model limits and long-take prompts
- `scripts/gen_clips.py` – batch rendering from `shots.json` (H3 and long takes), resumable, contact sheets
- `scripts/edit.py` – assemble, captions (en/zh), end card, loudness
- `scripts/editor.py` + `editor.html` – local editing UI on http://127.0.0.1:8765
- `scripts/fetch_fonts.py` – download the caption fonts
- `docs/` – formats, prompting guide, API cheat-sheet, worked example
- `examples/goblin-city-ep01/` – a real 28-shot episode: shots.json and edit.json with en/zh captions
