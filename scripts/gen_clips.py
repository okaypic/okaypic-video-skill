"""Render an episode's shots through the okaypic API: MiniMax H3, or a long-take model per shot.

    python gen_clips.py <episode_dir>              # every shot x every seed
    python gen_clips.py <episode_dir> 01 03 17     # only these shot ids
    python gen_clips.py <episode_dir> --quote      # price what is left to render, submit nothing
    python gen_clips.py <episode_dir> 05 --retry   # one more try for takes that failed for good

<episode_dir>/shots.json:
    {
      "style": "Photorealistic cinematic near-future urban drama, moody low-key lighting.",
      "seeds": [1, 2],                       # takes per shot: a, b, ... (seed = 1000 + 10*shot + n)
      "duration": 10, "resolution": "768p", "ratio": "16:9",
      "shots": [
        {"id": "01", "refs": ["victor_human", "kessler"], "prompt": "... the man from <Picture 1> ..."},
        {"id": "22", "refs": ["victor_goblin"], "first_frame": "frames/22.png", "prompt": "..."}
      ]
    }

`refs` name sheets in <episode_dir>/refs/sheets/<name>.png; they are inlined (downscaled to
2048 px) and become <Picture 1>, <Picture 2>... in that order. A shot with `first_frame`
(a local image or https URL) is rendered in ref_mode "okay": that frame is locked as the opening
frame while the sheets are still used as references (locked frames are not numbered).
`"start_from": "21"` does the same with the last frame of shot 21's picked take, so the action or
camera move carries on exactly where it stopped. It waits until shot 21 is rendered and, when that
has several takes, picked in edit.json.

`"model"` (per shot, or for the whole episode) switches from minimax-h3 to a long-take model:
muse-video-2.0 (up to 60 s), happywan (45 s), seedance-2.6-flash / seedance-2.6 / seedance-2.5 (30 s). Such a shot is a
whole scene, written as `beats` and optionally directed by a storyboard (see longtake.py). It gets
one take unless the shot has its own "seeds". `voices` name refs/voices/<name>.mp3 (timbre
references, <Audio 1>, <Audio 2>...).

Resumable: state lives in <episode_dir>/takes/state.json. Re-running skips finished takes and
keeps polling submitted ones (both already paid), and quotes and submits only what is left.
Failed renders are refunded by the API; a retryable failure is resubmitted once under a new
client_request_id. A submit whose answer was lost (crash, timeout) is resent with the same
client_request_id, which the API answers with the original task instead of charging again.
Before submitting, the balance is checked against the remaining cost; on HTTP 402 the script
stops submitting, prints the top-up link and keeps polling what is already in flight. At most MAX_INFLIGHT generations run at once (the account cap is
20). Each finished take gets a 5-frame contact sheet (<take>.jpg) next to the mp4 so you can
pick takes without watching every clip.
"""
import json
import os
import subprocess
import sys
import time

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from okaypic_api import TOP_UP_URL, X402_DOCS, balance_cents, budget_left_cents, budget_limit_cents, claim_url, data_uri, download, h3_cost_cents, quote_cents, record_spend, project_tag, request, usd  # noqa: E402
from edit import level_take  # noqa: E402
import longtake as lt  # noqa: E402

MAX_INFLIGHT = 18
POLL_SECONDS = 20
INFLIGHT = ("pending", "processing", "queued", "submitted")


def contact_sheet(mp4):
    subprocess.run(["ffmpeg", "-y", "-loglevel", "error", "-i", mp4, "-vf", "fps=1/2,scale=320:-1,tile=5x1",
                    "-frames:v", "1", mp4[:-4] + ".jpg"])


def main():
    args = [a for a in sys.argv[1:] if not a.startswith("--")]
    quote_only = "--quote" in sys.argv
    ep = args[0]
    only = set(args[1:])
    spec = json.load(open(os.path.join(ep, "shots.json"), encoding="utf-8"))
    cast = lt.load_cast(ep)
    by_id = {s["id"]: s for s in spec["shots"]}
    # what the API would refuse, caught here instead of a 400 per take
    bad = []
    for s in spec["shots"]:
        if only and s["id"] not in only:
            continue
        bad += [f"shot {s['id']}: {x}" for x in lt.problems(spec, s)]
        if s.get("start_from") and s["start_from"] not in by_id:
            bad.append(f"shot {s['id']}: start_from {s['start_from']!r} is not a shot")
        if s.get("board") and s.get("beats") and not quote_only:
            missing = [os.path.basename(f) for f in lt.board_files(ep, s) if not os.path.exists(f)]
            if missing:
                bad.append(f"shot {s['id']}: storyboard not drawn yet ({', '.join(missing)}): run longtake.py first")
    if bad:
        raise SystemExit("\n".join(bad))
    takes_dir = os.path.join(ep, "takes")
    os.makedirs(takes_dir, exist_ok=True)
    state_path = os.path.join(takes_dir, "state.json")
    state = json.load(open(state_path, encoding="utf-8")) if os.path.exists(state_path) else {}
    tag = project_tag(ep)

    def save():
        json.dump(state, open(state_path, "w", encoding="utf-8"), indent=1)

    def seeds_of(shot):
        # a long take costs as much as several clips: one unless the shot asks for more
        return shot.get("seeds") or (spec.get("seeds", [1])[:1] if lt.is_long(spec, shot) else spec.get("seeds", [1]))

    work = []
    for shot in spec["shots"]:
        if only and shot["id"] not in only:
            continue
        for i, n in enumerate(seeds_of(shot)):
            work.append((f"{shot['id']}_{'abcdef'[i]}", shot, 1000 + int(shot["id"]) * 10 + n))

    prices, waiting = {}, {}

    def shot_cost(shot):
        model, res, secs = lt.model_of(spec, shot), lt.resolution_of(spec, shot), lt.seconds_of(spec, shot)
        if model == lt.H3:
            return h3_cost_cents(res, secs, shot.get("effort", spec.get("effort", "1x")))
        key = (model, res, secs)
        if key not in prices:
            # the free quote endpoint; pictures and voices don't change the price
            prices[key] = quote_cents("video", {"model": model, "prompt": "quote", "duration": secs, "resolution": res,
                                                "ratio": spec.get("ratio", "16:9"), "tier": "third-party"})
            if prices[key] is None:
                raise SystemExit(f"could not get a price for {model} {res} {secs} s; nothing was charged, try again")
        return prices[key]

    def source_frame(shot):
        """The last frame of the take this shot starts from, or why it can't be had yet."""
        src = by_id[shot["start_from"]]
        picks_path = os.path.join(ep, "edit.json")
        picks = json.load(open(picks_path, encoding="utf-8")).get("picks", {}) if os.path.exists(picks_path) else {}
        take = picks.get(src["id"]) or ("a" if len(seeds_of(src)) == 1 else None)
        if not take:
            return None, f"pick a take of shot {src['id']} first (edit.json picks)"
        mp4 = os.path.join(takes_dir, f"{src['id']}_{take}.mp4")
        if not os.path.exists(mp4):
            return None, f"shot {src['id']} is not rendered yet"
        png = os.path.join(takes_dir, "last", f"{src['id']}_{take}.png")
        if not os.path.exists(png) or os.path.getmtime(png) < os.path.getmtime(mp4):
            os.makedirs(os.path.dirname(png), exist_ok=True)
            subprocess.run(["ffmpeg", "-y", "-loglevel", "error", "-sseof", "-0.25", "-i", mp4, "-update", "1", png], check=True)
        return png, None

    # a failed take is tried twice; --retry allows one more, always under a new client_request_id
    tries = {k: st.get("attempt", 1) + 1 for k, st in state.items() if st.get("status") == "failed"} if "--retry" in sys.argv else {}

    def given_up(k):
        st = state.get(k, {})
        if st.get("status") != "failed":
            return False
        if k in tries:
            return st.get("attempt", 1) >= tries[k]
        return st.get("attempt", 1) >= 2 or st.get("retryable") is False

    def to_submit():
        out = []
        for k, shot, _ in work:
            st = state.get(k, {})
            if st.get("status") == "completed" or st.get("status") in INFLIGHT:
                continue
            if given_up(k):
                continue
            out.append((k, shot))
        return out

    # quote only what is left: finished and in-flight takes are already paid
    left = to_submit()
    cost = sum(shot_cost(s) for _, s in left)
    done = sum(1 for k, _, _ in work if state.get(k, {}).get("status") == "completed")
    flying = sum(1 for k, _, _ in work if state.get(k, {}).get("status") in INFLIGHT)
    bal = balance_cents()
    print(f"{len(work)} takes: {done} done, {flying} in flight (already paid), {len(left)} to render = {usd(cost)}"
          + (f"; balance {usd(bal)}" if bal is not None else ""), flush=True)
    if quote_only:
        return
    out_of_funds = False
    if left and bal is not None and bal < cost:
        print(f"Not enough balance for the remaining takes ({usd(cost)} needed, {usd(bal)} left). "
              f"Top up from US$5 at {TOP_UP_URL} or with USDC (x402, {X402_DOCS}) and re-run; "
              "finished takes are kept.", flush=True)
        if not flying:
            return
        out_of_funds = True  # just finish what is in flight
    budget = budget_left_cents()
    if left and not out_of_funds and budget is not None and cost > budget:
        print(f"Budget stop: {usd(cost)} to render but only {usd(budget)} left of this project's "
              f"OKAYPIC_MAX_SPEND_USD={usd(budget_limit_cents())}. Ask the user before spending more; to go on, "
              "re-run with a higher OKAYPIC_MAX_SPEND_USD. Finished takes are kept.", flush=True)
        if not flying:
            return
        out_of_funds = True

    ref_cache = {}

    def ref(name):
        if name not in ref_cache:
            ref_cache[name] = data_uri(os.path.join(ep, "refs", "sheets", f"{name}.png"))
        return ref_cache[name]

    while True:
        for k in [k for k, s in state.items() if s.get("status") in INFLIGHT]:
            code, r = request("GET", f"/api/video/tasks/{state[k]['taskId']}")
            if code != 200:
                print(f"poll {k}: http {code} {r}", flush=True)
                continue
            if r.get("status") == "completed":
                mp4 = os.path.join(takes_dir, f"{k}.mp4")
                download(r["resultUrls"][0], mp4)
                contact_sheet(mp4)
                try:
                    level_take(mp4)  # -16 LUFS copy in takes/leveled/ for the editor and the cut
                except Exception as e:
                    print(f"level {k}: {e}", flush=True)
                state[k].update(status="completed", url=r["resultUrls"][0])
                print(f"done {k}", flush=True)
            elif r.get("status") == "failed":
                state[k].update(status="failed", error=r.get("errorCode"), retryable=r.get("retryable"))
                print(f"FAILED {k}: {r.get('errorCode')} {r.get('errorMessage', '')} retryable={r.get('retryable')}", flush=True)
            else:
                state[k]["status"] = r.get("status") or "pending"
            save()

        inflight = [k for k, s in state.items() if s.get("status") in INFLIGHT]
        for k, shot, seed in ([] if out_of_funds else work):
            st = state.get(k, {})
            if st.get("status") == "completed" or k in inflight:
                continue
            if given_up(k):
                continue
            if len(inflight) >= MAX_INFLIGHT:
                break
            frame = shot.get("first_frame")
            if frame and not frame.startswith("https://"):
                frame = os.path.join(ep, frame)
            if shot.get("start_from"):
                frame, why = source_frame(shot)
                if why:
                    waiting[k] = why
                    continue
                waiting.pop(k, None)
            attempt = st.get("attempt", 0) + 1
            long = lt.is_long(spec, shot)
            body = {
                "model": lt.model_of(spec, shot),
                "prompt": lt.long_prompt(spec, cast, shot) if long else lt.h3_prompt(spec, shot),
                "duration": lt.seconds_of(spec, shot),
                "ratio": spec.get("ratio", "16:9"), "resolution": lt.resolution_of(spec, shot),
                "client_request_id": f"{tag}-{k}-{attempt}",
            }
            # only H3 takes a seed and has the prompt optimizer; the others read the prompt as it is
            body.update({"tier": "third-party"} if long else {"ref_mode": "omni", "optimize_prompt": True, "seed": seed})
            # `effort` buys more sampling steps. Only send a non-default tier:
            # omitting it is exactly 1x, and an older API would reject the field.
            effort = shot.get("effort", spec.get("effort", "1x"))
            if effort != "1x" and not long:
                body["effort"] = effort
            media = [{"type": "image", "url": ref(n)} for n in shot.get("refs", [])]
            if shot.get("board"):
                media += [{"type": "image", "url": data_uri(f)} for f in lt.board_files(ep, shot)]
            media += [{"type": "audio", "url": data_uri(os.path.join(ep, "refs", "voices", f"{v}.mp3"))} for v in shot.get("voices", [])]
            if media:
                body["media"] = media
            if frame:
                body["ref_mode"] = "okay"
                body["first_frame"] = frame if frame.startswith("https://") else data_uri(frame, max_px=0)
            code, r = request("POST", "/api/video/generate", body, body["client_request_id"])
            if code in (200, 201, 202) and r.get("taskId"):
                state[k] = {"status": "submitted", "taskId": r["taskId"], "seed": seed, "attempt": attempt}
                inflight.append(k)
                record_spend(body["client_request_id"], shot_cost(shot))
                print(f"submitted {k}" + ("" if long else f" seed={seed}"), flush=True)
            elif code == 402:
                out_of_funds = True
                print(f"Balance ran out ({usd(r.get('balanceCents', 0))} left, this take costs "
                      f"{usd(r.get('costCents', 0))}). Top up from US$5 at {TOP_UP_URL} or with USDC (x402, {X402_DOCS}) "
                      "and re-run; "
                      "nothing already rendered or in flight is charged again.", flush=True)
                break
            else:
                state[k] = {"status": "failed", "attempt": attempt, "retryable": True, "error": r}
                print(f"SUBMIT ERROR {k}: http {code} {r}", flush=True)
                if code == 429:
                    break
            save()

        inflight = [k for k, s in state.items() if s.get("status") in INFLIGHT]
        remaining = [k for k, _, _ in work if state.get(k, {}).get("status") != "completed"]
        if not inflight:
            held = [k for k in remaining if k in waiting]
            failed = [k for k in remaining if k not in waiting]
            print(f"ALL DONE. completed={len(work) - len(remaining)}/{len(work)} failed={failed}", flush=True)
            for k in held:
                print(f"waiting {k}: {waiting[k]}, then re-run", flush=True)
            for k, shot, _ in work:
                if k in failed and lt.model_of(spec, shot) == "muse-video-2.0" and lt.seconds_of(spec, shot) > 30:
                    print(f"{k} is a Muse video of more than 30 s, and those fail more often (failures are refunded). Try once more with --retry, or "
                          "split the shot into two of up to 30 s at one of its beats.", flush=True)
            claim = claim_url()
            if claim:
                print(f"To see these takes on okaypic.com and keep the balance in your own account, open {claim} "
                      "and sign in with Google.", flush=True)
            break
        print(f"... {len(inflight)} in flight, {len(remaining)} remaining", flush=True)
        time.sleep(POLL_SECONDS)


if __name__ == "__main__":
    main()
