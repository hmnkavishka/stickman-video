# Stickman Shorts studio

Goal: 30 vertical "X vs Y vs Z" stickman Shorts (one per day). Plan: `content/plan.json` (+ `content/plan.md`).
Done: day 1 (mountain), day 2 (bar), day 3 (boulder), day 4 (swim), day 6 (barbell), day 5 (run: `scene` "run", also reusable for day 13). Render with `python3 render.py --day N [--full]` -> `out/day-NN.mp4`. Scenes implemented: `mountain`, `bar`, `boulder`, `swim`, `run`, `barbell` (static/scrolling; all use a scrolling-camera: world scrolls past a fixed-position character; reuse for running/pulling/digging scenes) (scrolling-hill camera: reuse this trick for running/pulling scenes); add new ones next to `bar_state`/`bar_joints` in render.py (dispatch on `SCENE`).

## When the user says "make video"
1. Pick the first plan entry with status "todo". Say in one line which day/topic.
2. Research (WebSearch): what is trending/viral in mindset & motivation Shorts; sharpen the title, hook and tags. Update that entry in `plan.json` if research improves it.
3. Build the scene for the entry's action in `render.py` (generalize it: `--day N` loads the plan entry; words, unit, thought lines come from plan.json; mountain scene already exists, add the new set: bar, boulder, water line, etc.). Keep the 5 rules: dark look + vignette + dust, three white stickmen (third red glow growing), HUD with DAY title + 3 counters, time jumps 30/100/365 days (first quits, second slower, third wins), final "WHICH ONE ARE YOU?" with YOU in red.
4. Render 720x1280 to `out/day-NN.mp4`, make `out/day-NN-preview.jpg` (8-frame contact sheet), look at it, fix, re-render.
5. Write `out/day-NN-upload.md`: title, description, tags, pinned comment. Mark entry "done", update `content/plan.md`, commit and push.
6. Reply short: path to video + upload pack.
Specs: 30 fps, 38-45 s, no audio, `--full` = 1080x1920. Replies in English, short.

## Series B: "3 stories" Shorts (2 per day, 60 total)
Plan: `content/stories_plan.json` (+ `stories_plan.md`), style: `content/stories_style.md` (copied from a reference Short). Ids `01A`, `01B` ... `30B`.
When the user says "make stories" (or "make 2 videos"): take the next two entries with status "todo", research a little (WebSearch), write the 3 story scenes for each id in `stories.py` (engine exists; add `s<ID>_1..3` functions and register them in `SCENES`), run `python3 stories.py --id ID [--full]`, render each to `out/stories-ID.mp4` + `out/stories-ID-preview.jpg` + `out/stories-ID-upload.md`, mark done, commit, push. Series A (X vs Y vs Z) continues with "make video".

Rule: never put a brand/footer text (e.g. "Daily Mindset") at the bottom of any video.

Style: `python3 stories.py --id ID` now defaults to `--style old` (original thin navy line art, the look the user wants for new videos). `--style new` = dark store-style look used for the re-renders of 01A, 01B, 02A, 03A.

Retention rules are built into `stories.py` and apply to every new stories video: hook question at 0:00 (plan field `hook`), gold wipe + ROUND 2 / FINAL ROUND chips + progress dots between stories, slow push-in zoom, rising gold light, pop-in punchline. Details in `content/stories_style.md`.
