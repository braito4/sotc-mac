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

## Joint surface writeback

The source launcher accepts `SOTC_SURFACE_MODE=both` for two independently
reviewed scatter entries and the corresponding five writeback records.
Supply these through `SOTC_SCATTER_GUARD` and `SOTC_FRAGMENT_WRITEBACK`.
The two surface records must reference the reviewed entries. The selector
retains the initializer, both producers and the 1 MiB threshold. It pairs
attribute slot 10 with position slot 13 for both surfaces. The existing
renderer validates each fallback and submits the eligible outputs as a group.
Direct pool bindings retain their original storage.

Use `SOTC_SURFACE_MODE=positions` for the position-only comparison. With the
mode unset, the launcher preserves existing choices. The public checkout
contains no game-specific profiles. The new selector stops on missing or
inconsistent inputs. The downloaded binary predates this source change.

With geometry diagnostics enabled, `surface_writeback` distinguishes the
selected slots from sampled completed transfers. The counts alone cannot
establish which draw consumed a transfer. In each of three completed joint
M1 runs, the marked draw preserved all 19,908 index words, 3,917 positions
and 3,917 attributes. No nonfinite attribute record was observed in those
draws. The owner reported no visible polygon artifacts in these runs.
This is evidence for the tested route and private configuration only.

## Earlier position-only observations

The owner reported stray polygons on the fourth run with the revised recorder.
In the marked affected draw, all 19,908 index words and all 3,917 shared
positions matched the guarded producer output. All 3,917 eight-byte attribute
records differed. Interpreting each record as four half floats, 369 drawn
vertices had at least one nonfinite component. The matching producer sample
had none. The automatic sample four seconds earlier showed the same attribute
bytes. Other sessions also showed attribute changes.

The earlier private comparison updated positions only. Stale or aliased attributes
are a candidate for a controlled comparison. The samples cannot identify
the original writer or establish the cause of the visible polygons. Subsequent
vertex transformations and other draws remain untested.

The timing work draws on the [runtime long-frame review](https://github.com/bloodborne-native/bloodborne-runtime/commit/1b0808d6dca5516a2f4d1e34ab2d64b94f9fef0e).
The PM4 padding handling follows the [PS4Recomp packet review](https://github.com/wie-project/PS4Recomp/commit/ff1fc43b5196703784cb9afe26188600655756b0).
