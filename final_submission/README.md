# Final submission: 3-minute video

Clips for the judges' video, numbered in the order they appear. Every clip is
from a real Antioch run; the run IDs are listed so anyone can check them in the
console (`https://console.antioch.com/scenarios/<run id>?org_id=org_HnzN6KJUhcYpReO2`).

## Outline (3:00)

| Time | Section | Clips |
|---|---|---|
| 0:00–0:20 | Hook: Spot gets pushed and falls | `01` |
| 0:20–0:45 | Problem: robots repeat failures; fixes break old cases | `02` (to record) |
| 0:45–1:45 | The loop: failure, model proposal, gate on every case, publish | `03` |
| 1:45–2:20 | Proof: same push without and with memory; then the gust | `04`, `05` |
| 2:20–2:45 | How it is built, and what is not solved yet (case_001) | `06` |
| 2:45–3:00 | Close: memory timeline v0 → v1 → v2 | `06` |

## Clips

| File | What it shows | Run |
|---|---|---|
| `clips/01_hook_800N_push_fall.mp4` | 800 N push from the left, Spot falls at 3.98 s (7 s, follow camera, captions) | `0bdad87c46f84a52967f4ab8c4ec496d` |
| `clips/03_brain_loop_live.mp4` | 40 s: the brain loop run live on Antioch at 16:36-17:02, shown 43x faster. Left: its terminal output. Right: the journal events as they happened (failure, the OpenAI model's proposal and reason, the gate's 4 results, the publish) | gate runs `948efdd8`, `f8a502b3`, `7837c0f5`, `823a87e5`; raw log and journal in `clips/03_brain_loop_live.log`, `clips/03_brain_loop_journal.jsonl` |
| `clips/04_proof_before_after_1000N.mp4` | Side by side, 1920x1080: no memory falls at 3.38 s; memory v2 stays up | `3845dfd22cd04627847c9b95f8f25c57` vs `7312c24d18914050bb2dadc6e4d44bbe` |
| `clips/04a_before_no_memory_1000N.mp4` | The no-memory run alone | `3845dfd22cd04627847c9b95f8f25c57` |
| `clips/04b_after_memory_v2_1000N.mp4` | The memory v2 run alone; the reflex fires at 3.02 s | `7312c24d18914050bb2dadc6e4d44bbe` |

| `clips/05_generalise_gust_before_after.mp4` | Side by side, 1920x1080: a 250 N wind gust held for 1.5 s. No memory falls at 4.90 s; memory v2 stays up | `65de58d887cf4b15ae3f398440b2cf51` vs `002d6c31e62b400590a6861535c4c041` |
| `clips/05a_gust_no_memory.mp4` | The gust without memory alone | `65de58d887cf4b15ae3f398440b2cf51` |
| `clips/05b_gust_memory_v2.mp4` | The gust with memory v2 alone; the reflex fires at 3.10 s | `002d6c31e62b400590a6861535c4c041` |

| `clips/07_long_walk_three_hits.mp4` | 15 s side by side: one 14 s walk with three hits (1000 N shove from the left at 3 s, 250 N gust from the left at 7-8.5 s, 1000 N shove from the right at 11 s). No memory falls at 3.38 s; memory v2 stays up through all three | `6331bb75b5d145d2819e5f7afe64b00d` vs `36f256c41f884995b2fadeb28aec62f4` (branch `sim/multi-push`) |
| `clips/07a_long_walk_no_memory.mp4`, `clips/07b_long_walk_memory_v2.mp4` | The two long-walk runs on their own (14 s); `07b` is the success walk alone | `6331bb75…`, `36f256c4…` |
| `clips/08_fails_then_one_long_success.mp4` | 33 s: card, then each hit alone without memory (shove from the left falls at 3.38 s, gust falls at 4.90 s, shove from the right falls at 3.48 s), card, then the full 14 s memory v2 walk standing through all three | `3845dfd2`, `65de58d8`, `2eb3a371`, `36f256c4` |
| `clips/08a_right_shove_no_memory.mp4` | 1000 N shove from the right, no memory: falls at 3.48 s | `2eb3a37169054660a3a68b40a0952ca1` |
| `clips/06_diagram_and_timeline.mp4` | 26 s: the loop diagram builds up step by step (14 s), then the memory timeline v0 → v1 → v2, what carried over and what is not solved (12 s) | from `memory/MEMORY_CARD.md` and `memory/journal.jsonl` |
| `clips/06a_diagram.png`, `clips/06b_timeline.png` | Still images of both, for slides | — |

Facts for the voice-over on `03`: case_004 (800 N push) starting from empty memory, with a scratch copy of memory so the team's memory was not changed. The OpenAI model's first proposal was kept: widen the stance (`adapt_stance` 0.3) when sideways speed passes 0.12 m/s, "the normal peak of 0.097 m/s" in its words. The gate: case_004 now passes, case_003 still passes, and case_001 (timeout) and case_002 (fall) failed before too, so nothing broke. This is a different lesson from the team's v2 reflex (gain 1.2 above 0.6 m/s); it fixes the 800 N push but not the 1000 N one. The 26 minutes were mostly waiting for Antioch capacity: the run sat queued for about 12 of them. Rebuild with `make_loop_clip.py LOG MEMORY_DIR`.

Facts for the voice-over on `07`: every push landed in both runs (100, 750 and 100 physics steps). With memory v2 the reflex fired 3 times, once per hit, and Spot never fell (lowest `up_z` 0.89). It is carried about 17 m sideways by the two hits from the left, so say "stays upright through all three", not "walks straight through". The shove from the right was never trained on either.

Facts for the voice-over on `06`: v1 (max speed 0.7 m/s) was proposed by the
OpenAI model (journal E000033). v2 (the sideways reflex) was found by a search
over a sensed signal and checked on 6 dreamed pushes (E000073), not proposed by
the model; then the gate passed it 4 of 4. Say so if asked. Rebuild the clip
with `uv run --with imageio-ffmpeg python final_submission/make_diagram_clip.py`
after the memory changes; its numbers are typed in, not read live.

Facts for the voice-over on `05`: the brain never saw a gust. Every push in its
journal and in the saved cases lasted 0.2 s; this one is a quarter of the force
(250 N) held 7.5 times as long (1.5 s). The reflex learned from the shove still
fired (at 3.10 s, 0.1 s into the gust) and Spot walked on 4.8 m. Without memory
it is blown 9.9 m sideways and ends upside down. One case, not a sweep: say "it
carried over to a gust", not "it handles all wind".

Facts for the voice-over on `04`: same 1000 N push from the left at 3.0 s, same
code (`main` at 5b1a97e). Memory v2 holds one learned reflex: when sideways body
speed passes 0.6 m/s, raise the walking policy's output gain to 1.2. It fired
0.02 s after the push started. Without it Spot ends upside down; with it Spot
walks on 4.0 m.

## To record (screen captures)

- `02`: a failed run's page in the Antioch console, and its Telemetry tab (3D
  view with the push arrow and the "fell at" marker). Use run `3845dfd2`.

## Make another side-by-side

```bash
uv run antioch scenario download RUN_ID --artifact walk_smoke_video_frames.zip --output outputs/video_RUN_ID.zip
uv run --with imageio-ffmpeg python final_submission/side_by_side.py LEFT.zip RIGHT.zip OUT.mp4 "Left label" "Right label" "Footer text"
```
