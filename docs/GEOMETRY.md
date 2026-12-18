# December 18 Metal geometry diagnostics

This source update adds opt-in capture for indexed indirect geometry. The
default launch keeps diagnostics off and CPU texture snapshots enabled. Set
`SOTC_TEX_GATHER=1` to test GPU gathers. The existing downloadable binary
predates these changes.

## Capture a run

Build from source as described in [BUILD.md](BUILD.md), then run

```sh
SOTC_GEOMETRY_MARK=1 SOTC_RUN_SECONDS=0 bash run.sh /absolute/path/to/CUSA08809
```

The launcher prints the private run directory under `work`. The first
matching indirect draw requests a subsequent display frame marked `auto`.
Press F9 when distortion appears. F8 marks a visually clean comparison.
Use Fn if needed. Keep the camera steady for a few seconds and close normally.
A manual request during automatic capture can wait for the next frame.
An automatic frame has no visual classification.

Review `geometry-report.json` in the run directory. Keep raw captures private.
The report lists matching command pairs and overlapping shader/index bindings,
as well as sampled Metal admission, queue, GPU and callback delays. The matching
logic requires the same mark, shader pair, slots, buffer lengths and three guest
addresses. The copy budget is twelve snapshots per process and four in flight.
A copy may split a render pass and affect timing.

The public default can capture command metadata and draw buffers. Comparing
compute output bytes also requires an independently validated scatter guard
profile. The project does not distribute game-specific propagation profiles.
Missing or ambiguous matches appear as gaps. A missing comparison gives no
evidence that buffers agreed. Never publish raw buffers, game files or logs.

## M1 observations

The owner reported stray polygons on the fourth run with the revised recorder.
In the marked affected draw, all 19,908 index words and all 3,917 shared
positions matched the guarded producer output. All 3,917 eight-byte attribute
records differed. Interpreting each record as four half floats, 369 drawn
vertices had at least one nonfinite component. The matching producer sample
had none. The automatic sample four seconds earlier showed the same attribute
bytes. Other sessions also showed attribute changes.

The private comparison updated positions only. Stale or aliased attributes
are a candidate for a controlled comparison. The samples cannot identify
the original writer or establish the cause of the visible polygons. Subsequent
vertex transformations and other draws remain untested.

The timing work draws on the [runtime long-frame review](https://github.com/bloodborne-native/bloodborne-runtime/commit/1b0808d6dca5516a2f4d1e34ab2d64b94f9fef0e).
The PM4 padding handling follows the [PS4Recomp packet review](https://github.com/wie-project/PS4Recomp/commit/ff1fc43b5196703784cb9afe26188600655756b0).
