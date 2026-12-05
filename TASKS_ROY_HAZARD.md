# Roy: the hazard network

Brief for Roy and his agent. Written Saturday 5 December 2026, about 3pm Sydney
time. Read `PROJECT_CONTEXT.md` on `main` first for the whole picture.

Roy, your first part is done and it held up under real runs. This next part is
the centre of the project, not support work. You own the design. What is below
is the problem, what we know, and the questions we could not answer. Where you
think we are wrong, say so and change it.

## Why this exists

The robot now corrects itself mid-walk. A rule in memory watches one sensed
value, and when it crosses a threshold, the rule changes the walking policy's
output for about two seconds. One such rule passes all four saved cases at full
speed, including the 1000 N push that nothing had fixed before.

That works, and it is too simple. The rule is one hand-picked threshold on one
signal, with one fixed response. Nothing in it was learned. It does not
recognise "this feels like a failure I have had before".

We want the robot's long-term memory of its failures to be something it
learned from them. Your job is to make that real: a small network, trained on
dreamed failures, that runs on the robot and decides when it is in trouble.

## The goal

A network small enough to run 50 times a second inside the simulation. It reads
what the robot has sensed over the last moments and says whether a fall is
coming. Later, if the data supports it, it also says which kind of trouble it
is, so memory can pick the right fix.

The network decides when to act. It does not decide what the legs do. The
response stays a fix the verify gate has already passed. We chose that split so
a wrong call costs a moment of unneeded correction, not a new way to fall. If
you see a better split, argue for it.

## What you can build on

All real, on branch `brain/behaviour` (pull after Luke's next push):

- `sim/walk.py` senses three things 50 times a second, starting 0.5 s after the
  robot begins to walk: `side_speed` (sideways body speed, m/s), `tilt`
  (0 when upright) and `tilt_rate` (how fast it is tipping, rad/s).
- The `reflex` scenario parameter carries rules such as
  `side_speed>0.6:adapt_gain=1.2`. A rule that fires holds for 1 s after its
  signal clears.
- Each run's results include `reflex_fired`, `reflex_first_fired_s`,
  `reflex_active_s`, `peak_side_speed`, `peak_tilt` and `peak_tilt_rate`. Each
  log row has a `sensed` block.
- `fmo/dreamgrid.py` reruns one case across a grid of push force, direction and
  timing, under two memories, and writes every run to the journal
  (`memory/journal.jsonl`).
- `memory/active.json` has a `head` slot for trained weights, stored as plain
  lists. `fmo/head.py` holds an older logistic layer that predicts a fall from
  the push force we set. Yours replaces it: it should use what the robot feels,
  not what we know about the case.

Numbers from real runs, to calibrate against:

| Situation | Peak sideways speed | Result |
| --- | --- | --- |
| Plain walk, 1.0 m/s | 0.10 m/s | pass |
| Low friction walk | about 0.35 m/s | pass |
| 800 N side push, no rule | 4.9 m/s | falls at 3.976 s |
| 800 N side push, with the rule | 4.9 m/s | pass, rule fired 0.04 s after the push began |
| 1000 N side push, with the rule | 6.2 m/s | pass, base dipped to 0.31 m (fall line 0.25 m) |

The push lasts 0.2 s. Without help the robot falls about 1 s after it starts.

## The bar to clear

The hand threshold is your baseline, and it is a strong one on the pushes we
have tried. A network that only matches it on those pushes has not earned its
place. It earns it by doing at least one of these:

- Catching a failure the threshold misses. We have only pushed from the sides.
  A push from the front or back barely moves sideways speed.
- Staying quiet where the threshold would false-alarm. Turning, fast walking and
  low friction are the places to look.
- Holding on pushes it never trained on: other forces, directions and timings.
- Telling kinds of trouble apart, so that two different fixes can each be
  applied to the right one.

If the honest result is "the threshold is as good", that is a real finding and
we will show it. Do not tune the test until the network wins.

## Open questions, yours to decide

1. What goes in. Three signals now. Forward speed, height, joint data and the
   commanded speed are all available in the scenario. How long a window, and at
   what rate.
2. What it predicts. "Fall within 1 s" is the obvious label. A run that the
   reflex saved has no fall, so what is its label? Is "disturbance detected" a
   better target than "fall predicted"?
3. Where the data comes from. Every run is about 22 s and the account runs one
   at a time, so 100 runs is about 37 minutes. Which variations are worth the
   queue? How do you avoid a dataset that is all side pushes?
4. How you test it. Hold out whole forces or directions, not random rows, or
   the score will flatter it.
5. How small it can be. It runs inside the simulation next to the walking
   policy. Plain lists in `memory/active.json` are the easy path. Tell us if you
   need something else.
6. How its threshold is set. We suggest from the false-alarm rate on quiet
   walks. You may have a better rule.
7. Whether it should learn from near misses. The 1000 N run passed with 6 cm to
   spare. Is that a pass, or a warning?

## Where we expect you to push back

These are our assumptions. Each one is open.

- That one network is the right shape, and not a nearest-match lookup over
  stored failure signatures. A lookup needs no training and traces every firing
  to a named case. A network generalises. Which is right for this much data?
- That the response should stay fixed. A stronger push may need a stronger
  correction. We held back because the first search over responses found a
  narrow passing region, but you may find the data says otherwise.
- That "dreaming" means replaying one failure with variations. If a different
  way of generating variations teaches the network more per run, that changes
  our story for the better.
- That raising the output gain is the right fix at all. It passes, and we do not
  fully know why. If your data explains it, or shows where it stops working,
  that matters more than the network's score.

If you find something that changes the idea, tell Luke straight away. Do not
save it for the end.

## How it joins up

- You hand over: the weights, a short validation report with held-out results,
  and the list of run ids the network was trained and tested on.
- Luke loads the weights into the reflex in `sim/walk.py`, runs the verify gate
  on every saved case, and publishes only if nothing that passed now fails.
- Agree the input format with Luke before you train. He is adding a finer
  sensing log to the scenario (the current one saves 10 rows a second, which is
  two rows per push). Tell him the rate and fields you want.

## Ground rules

- One simulator, shared. Runs queue. Tell Luke before a long batch, and use
  `video=false` once the video scenario is merged.
- Do not weaken a case to make a result pass. Add cases freely.
- Label anything from the fake simulator as fake. The network must be trained
  and tested on real runs before it goes in the video.
- Work on your own branch and open a pull request. Tell Luke before changing
  `sim/walk.py`, `fmo/memory.py` or `fmo/loop.py`.
- Feature stop is 5:00pm. If the network is not through the gate by then, we
  ship the threshold rule and show the network's results as what comes next.

## Smaller things, if there is time

- Add the sensed fields to the training table in `fmo/process.py`, so the
  diagnosis model reads what the robot felt.
- Make the fake simulator react to the `reflex` parameter, so offline tests of
  rules mean something.
- The Alloy comparison of baseline, v1 and the sensed rule on the same push.
