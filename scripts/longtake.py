"""Long takes: a whole scene as one video, and the storyboard pages that direct it.

    python longtake.py <episode_dir>              # draw the missing storyboard pages (shots with "board")
    python longtake.py <episode_dir> 05 --take 2  # draw shot 05's pages again
    python longtake.py <episode_dir> --quote      # how many pages, what they cost, draw nothing
    python longtake.py <episode_dir> --prompts-only   # for agents that draw images themselves

MiniMax H3 makes 1-15 s clips. The long-take models make a scene of up to 30-60 s in one video, so
people, clothes, light and positions hold across its cuts. A long-take shot in shots.json:

    {"id": "05", "model": "muse-video-2.0", "refs": ["mira", "jon", "kitchen"], "board": true,
     "prompt": "The same kitchen at night, rain on the window.",
     "beats": [
       {"s": 3, "camera": "wide shot, slow push in", "action": "Mira stands at the sink, her back to the door."},
       {"s": 4, "camera": "medium shot, static", "action": "Jon walks in, soaked. Mira, not turning, tired: \\"You're late.\\""}
     ]}

`beats` are the cuts inside the video, in order, `s` seconds each; the shot's length is their sum.
`board: true` directs it with a storyboard: one page per 12 beats, a numbered black-and-white sketch
per beat, drawn from the same sheets into <episode_dir>/refs/boards/<shot>_<page>.png. The video model
reads it for composition, blocking, camera and order only. gen_clips.py sends the pages after the
shot's own refs, so the <Picture N> numbers of `refs` never move.
"""
import argparse
import hashlib
import json
import math
import os
import re
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from okaypic_api import data_uri, download, poll, project_tag, submit_image, usd  # noqa: E402

H3 = "minimax-h3"

# What each video model takes. `price`: about what 10 s costs at `res`, for reading only — gen_clips.py
# asks the API for the real price.
MODELS = {
    H3: {"min": 1, "max": 15, "resolutions": ["480p", "768p", "1080p"], "default": "768p",
         "ratios": ["16:9", "9:16"], "images": 9, "audios": 3},
    "muse-video-2.0": {"min": 4, "max": 60, "resolutions": ["720p"], "default": "720p",
                       "ratios": ["16:9", "9:16", "1:1", "4:3", "3:4", "21:9"], "images": 20, "audios": 5},
    "happywan": {"min": 4, "max": 45, "resolutions": ["480p", "720p", "1080p"], "default": "480p",
                 "ratios": ["16:9", "9:16"], "images": 50, "audios": 10},
    "seedance-2.6-flash": {"min": 4, "max": 30, "resolutions": ["480p", "720p", "1080p"], "default": "480p",
                           "ratios": ["16:9", "9:16"], "images": 10, "audios": 5},
    "seedance-2.6": {"min": 4, "max": 30, "resolutions": ["720p", "1080p"], "default": "720p",
                     "ratios": ["16:9", "9:16"], "images": 30, "audios": 3},
    "seedance-2.5": {"min": 4, "max": 30, "resolutions": ["480p", "720p", "1080p"], "default": "480p",
                     "ratios": ["16:9", "9:16", "1:1"], "images": 30, "audios": 3},
}

PAGE_PANELS = 12  # more panels on one page get too small to read
MAX_BOARD_REFS = 6  # image models take up to 6 reference pictures
IMAGE_CENTS = 3


# ---- the shot ----

def model_of(spec, shot):
    return shot.get("model") or spec.get("model") or H3


def is_long(spec, shot):
    return model_of(spec, shot) != H3


def resolution_of(spec, shot):
    """The shot's own resolution, else the episode's when this model has it, else the model's default."""
    m = MODELS[model_of(spec, shot)]
    if shot.get("resolution"):
        return shot["resolution"]
    return spec["resolution"] if spec.get("resolution") in m["resolutions"] else m["default"]


def seconds_of(spec, shot):
    if shot.get("duration"):
        return shot["duration"]
    if shot.get("beats"):
        return max(1, round(sum(b["s"] for b in shot["beats"])))
    return spec.get("duration", 10)


def shot_text(shot):
    """Everything written for a shot, in order: where the captions' quoted lines come from."""
    return " ".join([shot.get("prompt", "")] + [b.get("action", "") for b in shot.get("beats", [])]).strip()


def problems(spec, shot):
    """What the API would refuse, said before anything is paid for."""
    model = model_of(spec, shot)
    if model not in MODELS:
        return [f"unknown model {model!r} (use one of: {', '.join(MODELS)})"]
    m, out = MODELS[model], []
    secs, res, ratio = seconds_of(spec, shot), resolution_of(spec, shot), spec.get("ratio", "16:9")
    top = 10 if model == H3 and res == "1080p" else m["max"]
    if not m["min"] <= secs <= top:
        out.append(f"{model} makes {m['min']}-{top} s videos, this one is {secs} s")
    if res not in m["resolutions"]:
        out.append(f"{model} has {' / '.join(m['resolutions'])}, not {res}")
    if ratio not in m["ratios"]:
        out.append(f"{model} has {' / '.join(m['ratios'])}, not {ratio}")
    locked = shot.get("first_frame") or shot.get("start_from")
    if locked and model != H3:
        out.append("only minimax-h3 can start on an exact frame (first_frame / start_from)")
    if locked and model == H3 and not 5 <= secs <= 15:
        out.append("with first_frame / start_from the duration must be 5-15 s")
    if shot.get("first_frame") and shot.get("start_from"):
        out.append("use first_frame or start_from, not both")
    if shot.get("board") and (model == H3 or not shot.get("beats")):
        out.append("a storyboard needs a long-take model and beats")
    if not shot_text(shot):
        out.append("no prompt and no beats")
    pics = len(shot.get("refs", [])) + (len(board_pages(len(shot["beats"]))) if shot.get("board") and shot.get("beats") else 0)
    if pics > m["images"]:
        out.append(f"{model} takes {m['images']} pictures, this shot has {pics}")
    if len(shot.get("voices", [])) > m["audios"]:
        out.append(f"{model} takes {m['audios']} voices, this shot has {len(shot['voices'])}")
    return out


# ---- storyboard pages ----

def board_pages(n):
    """Panels per page: as few pages as possible, spread evenly (18 beats -> 9 + 9, not 12 + 6)."""
    if n <= 0:
        return []
    pages = math.ceil(n / PAGE_PANELS)
    return [n // pages + (1 if i < n % pages else 0) for i in range(pages)]


def board_files(ep, shot):
    return [os.path.join(ep, "refs", "boards", f"{shot['id']}_{i + 1}.png") for i in range(len(board_pages(len(shot["beats"]))))]


def load_cast(ep):
    p = os.path.join(ep, "cast.json")
    return json.load(open(p, encoding="utf-8")) if os.path.exists(p) else {}


def ref_line(cast, name):
    """What a reference picture is, from cast.json."""
    label = name.replace("_", " ")
    if name in cast.get("places", {}):
        return f'the place "{label}": several views of the same place'
    look = cast.get("cast", {}).get(name, {}).get("look", "").rstrip(". ")
    if name in cast.get("cast", {}):
        return f"{label}: several angles of the same ONE person. {look}"
    return f'the reference "{label}"'


def board_prompt(spec, cast, shot, page):
    """The image request for one storyboard page (page = 0, 1, ...)."""
    counts = board_pages(len(shot["beats"]))
    offset, n = sum(counts[:page]), counts[page]
    first, last = offset + 1, offset + n
    cols, ratio = max(1, math.ceil(math.sqrt(n))), spec.get("ratio", "16:9")
    panels = "\n".join(
        # the spoken words stay out: image models would letter them into speech bubbles
        f"Panel {offset + i + 1} [{b.get('camera', 'medium shot')}]: " + re.sub(r'"[^"]*"', "(speaks)", b["action"])
        for i, b in enumerate(shot["beats"][offset:last]))
    refs = shot.get("refs", [])[:MAX_BOARD_REFS]
    return "\n\n".join(x for x in [
        f"Create one {ratio} storyboard page with exactly {n} panel{'s' if n > 1 else ''}, one per beat below, in reading order, "
        f"in about {cols} column{'s' if cols > 1 else ''} (the last row may be partial), with thin white gutters and the panel "
        f"number {first}..{last} in each panel's top-left corner. Exactly {n} panels: no extra, blank or filler panels. Each panel is {ratio}."
        + (f" This is page {page + 1} of {len(counts)} of one continuous scene, so the panels start at {first}." if len(counts) > 1 else ""),
        "The drawing is pure black and white: rough pencil lines, minimal detail, simple gesture anatomy and clear, strong "
        "silhouettes, like an early pre-visualisation sketch. People are recognisable from the references by hair, clothing and "
        "build; do not render fine facial features.",
        f"Give the people the body proportions of the film's style ({spec.get('style', 'realistic').rstrip('. ')}), but keep the page itself a "
        "black-and-white pencil sketch whatever that style is.",
        "It is one continuous scene in one place: the same room or location, the same light direction and the same people in every "
        "panel; people keep their positions unless a panel moves them.",
        "Under each panel, a small caption with the shot size and camera move. Draw arrows for movement: red for body movement, "
        "blue for camera movement. No speech bubbles and no other text.",
        ("References (numbered in attachment order): " + "; ".join(f"Image {i + 1} = {ref_line(cast, r)}" for i, r in enumerate(refs))
         + ". In the panels, <Picture N> means Image N. Do not copy the reference sheets' layout into the panels.") if refs else "",
        f"Scene: {re.sub(chr(34) + '[^' + chr(34) + ']*' + chr(34), '(speaks)', shot['prompt'])}" if shot.get("prompt") else "",
        f"Panels:\n{panels}",
    ] if x)


# ---- the video request ----

def fmt(t):
    return f"{t:.1f}"


def beat_lines(shot, seconds):
    """The beats with their times, scaled to the video's length."""
    beats = shot.get("beats", [])
    scale, t, out = seconds / (sum(b["s"] for b in beats) or 1), 0.0, []
    for i, b in enumerate(beats):
        a, t = t, t + b["s"] * scale
        end = seconds if i == len(beats) - 1 else t
        cam = f" · {b['camera'].rstrip('. ')}" if b.get("camera") else ""
        out.append(f"[Shot {i + 1}] {fmt(a)}–{fmt(end)} s{cam}. {b['action'].strip()}")
    return out


def h3_prompt(spec, shot):
    """H3's plain-English prompt (okaypic's optimize_prompt structures it)."""
    parts = [spec.get("style", ""), shot.get("prompt", "")]
    if shot.get("beats"):
        parts += beat_lines(shot, seconds_of(spec, shot))
    return " ".join(p for p in parts if p)


def long_prompt(spec, cast, shot):
    """A long-take model reads the prompt as it is, so it says what every reference is, the cuts with
    their times, and who may speak."""
    seconds, refs, lines = seconds_of(spec, shot), shot.get("refs", []), []
    for i, r in enumerate(refs):
        lines.append(f"<Picture {i + 1}> is {ref_line(cast, r)}.")
    if shot.get("board"):
        n = len(board_pages(len(shot["beats"])))
        a = len(refs) + 1
        which = (f"<Picture {a}> is the storyboard of this video" if n == 1 else
                 f"<Picture {a}> to <Picture {a + n - 1}> are the storyboard of this video, {n} pages in order")
        lines.append(f"{which}: {len(shot['beats'])} numbered black-and-white sketch panels, panel N = [Shot N] below. Use it only for "
                     "composition, blocking, camera and shot order, and play every panel in order. Faces and clothes come from the "
                     "character references, the place from the place reference. The arrows, numbers and captions in it are directions, "
                     "not picture content, and the video is never a black-and-white sketch.")
    for i, v in enumerate(shot.get("voices", [])):
        who = v.replace("_", " ")
        lines.append(f"<Audio {i + 1}> is {who}'s voice: every line {who} speaks uses this voice (timbre only, not its words).")
    speaks = re.search(r'["“][^"”]{2,}["”]', shot_text(shot))
    return "\n\n".join(x for x in [
        f"One continuous {seconds}-second video of a single scene. {spec.get('style', '')} Aspect ratio {spec.get('ratio', '16:9')}. It is one "
        "scene in one place: the same space, light, positions and clothes across every cut"
        + ("; cut between shots exactly at the times below." if shot.get("beats") else "."),
        "\n".join(lines),
        shot.get("prompt", ""),
        "Shots:\n" + "\n".join(beat_lines(shot, seconds)) if shot.get("beats") else "",
        # without this the models make people talk in silent shots
        ("Sound: the words in quotes are spoken exactly as written, in the language they are written in, lip-synced, by the person "
         "named. Nobody else speaks." if speaks else
         "Sound: nobody speaks: no dialogue, no narration, no singing; mouths stay closed.")
        + " Natural ambient sound of the place. No background music.",
        "Not in the video: subtitles, captions, speech bubbles or any other text, logos or watermarks; storyboard marks (arrows, panel "
        "numbers, borders); the same person twice in one frame; a character whose face, hair or clothes change.",
    ] if x)


# ---- drawing the pages ----

def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("episode_dir")
    ap.add_argument("ids", nargs="*")
    ap.add_argument("--model", default="nano-banana-3", help="nano-banana-3 (default), gpt-image-2.6, gpt-image-2.5")
    ap.add_argument("--take", type=int, default=1, help="2, 3, ... draws the pages again")
    ap.add_argument("--quote", action="store_true")
    ap.add_argument("--prompts-only", action="store_true", help="write refs/boards/<shot>_<page>.prompt.txt, do not call the API")
    a = ap.parse_args()
    ep = a.episode_dir
    spec, cast = json.load(open(os.path.join(ep, "shots.json"), encoding="utf-8")), load_cast(ep)
    os.makedirs(os.path.join(ep, "refs", "boards"), exist_ok=True)

    todo = []
    for shot in spec["shots"]:
        if not shot.get("board") or (a.ids and shot["id"] not in a.ids):
            continue
        bad = problems(spec, shot)
        if bad:
            raise SystemExit(f"shot {shot['id']}: " + "; ".join(bad))
        for i, path in enumerate(board_files(ep, shot)):
            prompt, note = board_prompt(spec, cast, shot, i), path[:-4] + ".prompt.txt"
            same = os.path.exists(note) and open(note, encoding="utf-8").read() == prompt
            if os.path.exists(path) and same and a.take == 1:
                continue
            todo.append((shot, i, path, note, prompt))
    print(f"{len(todo)} storyboard page(s) to draw" + ("" if a.prompts_only else f" = {usd(IMAGE_CENTS * len(todo))}"), flush=True)
    if a.quote:
        return
    jobs = []
    for shot, i, path, note, prompt in todo:
        if a.prompts_only:
            open(note, "w", encoding="utf-8").write(prompt)
            print(f"prompt {note} (attach, in order: {', '.join(shot.get('refs', [])[:MAX_BOARD_REFS])})")
            continue
        body = {"model": a.model, "prompt": prompt, "ratio": spec.get("ratio", "16:9"), "resolution": "2k",
                "images": [data_uri(os.path.join(ep, "refs", "sheets", f"{r}.png")) for r in shot.get("refs", [])[:MAX_BOARD_REFS]]}
        # the prompt is part of the id: rewritten beats are a new page, not the old one handed back
        h = hashlib.sha1((a.model + prompt).encode()).hexdigest()[:8]
        jobs.append((submit_image(body, f"{project_tag(ep)}-board-{shot['id']}-{i + 1}-{h}-{a.take}"), path, note, prompt))
        print("submitted", os.path.basename(path), flush=True)
    for tid, path, note, prompt in jobs:
        r = poll("image", tid)
        if r.get("status") == "completed":
            download(r["resultUrls"][0], path)
            open(note, "w", encoding="utf-8").write(prompt)
            print("done", path, flush=True)
        else:
            print("FAILED", os.path.basename(path), r.get("errorCode"), r.get("errorMessage"),
                  f"(refunded; draw it again with --take {a.take + 1})", flush=True)


if __name__ == "__main__":
    main()
