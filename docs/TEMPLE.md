# Temple diagnostics and experimental saves

These options require a source build on Apple Silicon. The November binary
release does not include them. Follow the [build guide](BUILD.md) first.

## December 25 texture and synchronization trials

Rebuild once with the updated source. Run each comparison separately.

```sh
bash build.sh
SOTC_IDOL_PROFILE=22i SOTC_SHADER_SEED=cold SOTC_RUN_SECONDS=1800 bash run.sh
SOTC_IDOL_PROFILE=22j SOTC_RUN_SECONDS=1800 bash run.sh
```

22i extends 22h with bounded checks for writable ranges that overlap sampled
images. A partial write cannot replace a GPU-owned render target. The
`texture-overlap.json` report lists sampled decisions and upload requests.
A binding describes a potential write. It does not identify a corrupt pixel.

22j also waits for a submitted frame's render tick before the presentation
thread can recycle the frame. Physical scanout remains unmeasured. Scalar
compute releases and interrupts use the GPU completion queue. A pending
interrupt can trigger a submission. GDS copies retain the recorder path.
The design draws on [armGT release ordering](https://github.com/0xbiel/armGT/commit/6c5c959c86a956d76ba306c0fd190d210b09759d)
and [shader preparation](https://github.com/0xbiel/armGT/blob/732f14caf1310b65cd62e53378266d3cc7c8d4ff/metal-backend/src/metal_shader_preparation.mm).

With automatic cache selection, 22j prefers a complete compatible cache.
When the Metal archive is missing it can instead stage a single completed
shader database and translated Metal sources. Both profiles use the same
public renderer binary. The game image, renderer digest, system and shader
settings must match. A rebuild may require a cold start. The private
`ordered.json` report separates the cache source from the pipeline count
accepted by the renderer. It also includes sampled waits, queued interrupts
and slow compilation events. Queue counters do not verify delivery.

Press F8 on a clean frame and F9 when the defect appears. On the M1 test
route, a development build loaded 2,058 of 2,059 pipeline keys in 1.76 s.
The game spent another 126 s initializing. The cause of that delay remains
open. After the first 30 s, the 22j run had three intervals over 500 ms
compared with seven in 22i. The runs used different scenes and cache states.
The marked frame still showed colored noise and black regions. No individual
change has been established as the cause of the timing difference.

## December 22 temple profiles

Build the updated source before trying either profile. Start with a cold
application cache to compare the same route through the first colossus.
Each command starts a separate run. Keep the temple sequence playing.

```sh
SOTC_IDOL_PROFILE=22h SOTC_SHADER_SEED=cold SOTC_RUN_SECONDS=1800 bash run.sh
SOTC_IDOL_PROFILE=22g SOTC_SHADER_SEED=cold SOTC_RUN_SECONDS=1800 bash run.sh
```

Both profiles keep two submissions in flight, a 120-second watchdog and a
600-second background archive interval. Only 22g enables detailed CPU submission
records and Metal progress signals. These signals can affect timing. Omit
`SOTC_SHADER_SEED=cold` for automatic reuse of an independently copied compatible
cache. Short sessions can end before a new archive is written.

The renderer bounds particle output by the remaining capacity of each
recognized kernel. For four matching compute modules, a checked portable
resource-table walker copies the curve keys and the selected component.
The Metal shader uses the broadcast relative displacement to read each
key. Unknown layouts retain the prior read path. The profiles also enable
on-demand pool imports and tightly packed linear 2D/3D transfers. Finite
geometry capture requires the private guard and input records described in
[geometry diagnostics](GEOMETRY.md). They are optional and are not distributed.

In the private run directory, inspect these reports.

- `frame-pacing.json` measures changes between adjacent frame intervals
  and counts frames longer than 250 ms per minute after the first 30 seconds.
- `gpu-wait.json` records watchdog events, archive writes and any retained
  progress evidence. An operation next to a missing signal does not identify
  the cause of the delay.
- `idol-curve.json`, `idol-bounds.json` and `idol-trace.json` record matched
  shader tables, conversion inputs, loop counts and dispatch coverage.

The local M1 22g trial ended normally after 867 seconds. All 390 sampled
dispatches used the four recognized curve variants, with zero extreme
totals and zero unsafe conversions. The owner reported uneven motion.
The prior stall coincided with an archive write, but its cause is unknown.
The public adaptation uses the pinned renderer's explicit staging buffer
interface. Its gameplay and the performance impact of 22h are unverified.

## Compute timing

Use the same route through the first colossus and the return to the temple
for each run. Keep the camera, cutscene skips and save decisions comparable.

```sh
bash build.sh
SOTC_TEMPLE=1 SOTC_RUN_SECONDS=1800 bash run.sh
SOTC_ISOLATE_COMPUTE=1 SOTC_RUN_SECONDS=1800 bash run.sh
```

The first run measures whole encoders. When a completed buffer's longest
sampled stage is a compute encoder lasting at least 250 ms, the log includes
its recorded dispatch names, threadgroup sizes and direct grid dimensions.
Indirect grid dimensions are unknown. Each buffer retains up to 256 records.

The second mode also learns direct entry names from a compute peak of at
least one second with no omitted dispatch records for that encoder. For up
to 15 seconds or 1,024 matching selections, it requests separate Metal
encoders for subsequent matching direct dispatches when counters and
recording space are available and no draws are pending. It adds no command
buffer submissions or CPU waits. A later peak can open another window.
Splitting encoders changes timing and may add overhead.

In the printed private run directory, inspect `temple-report.json`. Its
`isolation.ranked` section counts recorded individual intervals of at least
25 ms, ordered first by the number lasting at least one second. A shader
present in a slow batch may be unrelated to the delay. Counter coverage
can be incomplete. Missing samples cannot establish that a shader was
fast. Do not add a measured interval to its enclosing buffer duration.

Press F8 for a clean comparison or F9 for a visual artifact. Alongside
[geometry diagnostics](GEOMETRY.md), manual marks request up to 12 private
drawable captures. Draw traces and images can correspond to different
frames. Cache pressure totals cover a reporting interval and cannot
identify a corrupt texture. Keep captures, logs, caches and saves private.

## Optional local save trial

```sh
SOTC_SAVE_TRIAL=1 bash build.sh
SOTC_SAVE_TRIAL=1 SOTC_ISOLATE_COMPUTE=1 SOTC_RUN_SECONDS=1800 bash run.sh
```

The trial uses `work/saves-local` across sessions. Back up existing saves
before testing. Use the game's save prompts and check `save-report.json`
for successful file commits. Initializing a save root or accepting a dialog
does not establish that progress was written. Verify progress through Load
Game after restarting. Persistence in a full playthrough remains unverified.

Both diagnostics and the save trial default to automatic shader cache
selection. They start cold when no compatible completed cache is available,
including after a renderer change. For an explicit warm-only comparison,
set `SOTC_SHADER_SEED=best`. That mode fails if it cannot prepare a compatible
cache. Set `SOTC_SHADER_SEED=cold` for a fresh cache. Only successful runs
receive a completion marker.

## December 20 route and memory observations

The M1 tester defeated the first colossus and reported the statue collapse
played without perceptible lag. No sampled compute peak reached 250 ms.
This leaves the isolation trigger untested on this run. Both manual
combat captures show incomplete rendering. See [geometry](GEOMETRY.md)
for the scope of the comparison.

At 698.546 s the session stopped with Metal command buffer error 8
(out of memory) and exit 23. The last two allocation samples went from
7,852 to 11,832 MiB against a recommended working set of 12,124 MiB.
The increase alone cannot identify the responsible allocation. There
was no save commit in this run.

Temple diagnostics now write `texture-report.json` from existing frame
counters. The report retains the largest registration sample from the
first 60 seconds and omits the 30–90 second comparison on failed runs.
Candidate image bytes may include mip levels skipped during upload.
