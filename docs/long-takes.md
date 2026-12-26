# Long takes: a whole scene as one video

MiniMax H3 makes clips of up to 15 s, and every clip is a new roll of the dice for faces, light and
who stands where. The long-take models film a whole scene with its cuts inside one video, so all of
that holds from cut to cut. This is how okaypic's own Flow makes its more consistent dramas.

| Model | Length | Resolution | Pictures / voices | ~US$ per 10 s | Notes |
|---|---|---|---|---|---|
| `minimax-h3` (default) | 1–15 s | 480p 768p 1080p | 9 / 3 | 0.10 (768p) | cheapest, exact first frame, seeds |
| `muse-video-2.0` | 4–60 s | 720p | 20 / 5 | 0.16 | the cheapest long take; also 1:1, 4:3, 3:4, 21:9 |
| `happywan` | 4–45 s | 480p 720p 1080p | 50 / 10 | 0.27 (480p) 0.53 (720p) | many references |
| `seedance-2.6-flash` | 4–30 s | 480p 720p 1080p | 10 / 5 | 0.50 (480p) 0.82 (720p) | |
| `seedance-2.5` | 4–30 s | 480p 720p 1080p | 30 / 3 | 0.67 (480p) 1.40 (720p) | also 1:1 |
| `seedance-2.6` | 4–30 s | 720p 1080p | 30 / 3 | 1.12 (720p) | |

Prices of December 2026; `gen_clips.py <ep> --quote` asks the API for the real ones.

**When to use which.** Offer it to the user as a choice, with the cost:

- H3: establishing shots, single actions, exact first frames, two takes to pick from, tight budgets.
- A long take: a dialogue scene or a piece of action with several cuts in one place, where people must
  stay the same and keep their positions. Mixing both in one episode is normal.

## Writing one

```json
{
  "id": "05",
  "model": "muse-video-2.0",
  "refs": ["mira", "jon", "kitchen"],
  "voices": ["mira", "jon"],
  "board": true,
  "prompt": "The small kitchen at night, rain on the window, one warm lamp over the table.",
  "beats": [
    {"s": 3, "camera": "wide shot, slow push in", "action": "Mira from <Picture 1> stands at the sink with her back to the door, washing one cup over and over."},
    {"s": 3, "camera": "medium shot, static", "action": "The door opens. Jon from <Picture 2> stops in the doorway, soaked, breathing hard."},
    {"s": 4, "camera": "close-up, static", "action": "Mira does not turn around. Mira, tired, quiet: \"You're late.\""}
  ]
}
```

- **One place, one continuous stretch of time.** A new location or a jump in time is a new shot.
- **One beat = one cut**, `s` seconds. Dialogue beats 3–6 s (about 2.5 words a second, plus a
  breath); fast action such as a fight 1.2–2.5 s. The video's length is the sum. Up to 12 beats is
  comfortable; Muse carries up to 24 in a fast 60 s scene.
- One line per beat, and name the speaker right before it, in the same way every time. Say where
  people are ("Jon on the left, by the door") when it matters.
- Background people have to be written ("a few customers at the other tables"), or the place is empty.
- `refs` also takes the place sheet. That is what keeps the room the same.
- `voices` are optional 5–10 s samples at `refs/voices/<name>.mp3`, one per speaker, named like the
  character. They keep a character's voice the same across videos (only voices you may use). H3 shots
  take them too; there, write "in the voice of <Audio 1>" in the prompt yourself.
- `gen_clips.py` adds what each picture and voice is (from `cast.json`), the times of the cuts, and
  who may speak. These models read the prompt as it is: there is no `optimize_prompt` and no `seed`.
- One take by default, since a take costs as much as a scene of clips. `"seeds": [1, 2]` on the shot
  makes two.

## The storyboard

`"board": true` directs the video with a storyboard: `python scripts/longtake.py ep01` draws one page
per 12 beats, a numbered black-and-white sketch per beat, from the same sheets (US$0.03 a page). The
video model takes only composition, blocking, camera and order from it.

Look at each page, and show it to the user, before rendering: the number of panels must match the
beats, the right people must be in each panel and on the right side. To fix one, rewrite the beat
and run the script again (a changed prompt is redrawn), or force a new drawing with `05 --take 2`.
A US$0.03 page is a much cheaper place to find a mistake than the video.

It must stay a black-and-white sketch: a coloured or finished page leaks its look into the film.

## Continuing from the shot before

`"start_from": "21"` on an **H3** shot (5–15 s) locks the last frame of shot 21's picked take as its
first frame, so a camera move or an action goes on exactly where it stopped. Shot 21 may be a long
take. If shot 21 has several takes, pick one first (`edit.json` `picks`); the script says what it is
waiting for. If you later pick another take of 21, this shot no longer matches: render it again.

Don't chain more than three or four: every hop loses a little sharpness. For more, use a long take.

## When a long take fails

Muse videos over 30 s fail noticeably more often than shorter ones. Failures are refunded and
`gen_clips.py` retries once on its own. After that, ask the user what they prefer:

1. try once more (`gen_clips.py ep01 05 --retry`), or
2. split it: replace the shot with two shots of up to 30 s, cut at a beat near the middle, each with
   its own id, the same `refs` and `prompt`, and redraw the storyboard. Shorter videos
   go through more reliably.

`content_violation` is never worth a retry: rewrite the beat that caused it.
