# Temple diagnostics and experimental saves

These options require a source build on Apple Silicon. The November binary
release does not include them. Follow the [build guide](BUILD.md) first.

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
