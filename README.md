# Shadow of the Colossus on Apple Silicon

Native ARM64 / Metal port based on bloodborne-native and shadPS4.

This is an independent, unofficial project. It is not affiliated with, sponsored
by, endorsed by, or otherwise associated with Sony or Sony Interactive
Entertainment. All trademarks belong to their respective owners.

**Playable on Apple M1 with 16 GB RAM, with visual artifacts and low frame rates.**
Stray geometry, incomplete rendering and memory exhaustion remain possible.
Save persistence is still experimental.

The December 25 [source update](docs/TEMPLE.md) adds two opt-in profiles.
22i checks for overlapping texture writes. 22j adds render completion waits,
ordered compute releases and automatic pipeline warmup. In a first-colossus
trial, long frame intervals became less frequent. Dark patches and colored
noise remained visible. Rebuild from source to try these profiles.

The December 22 [temple profiles](docs/TEMPLE.md) bound particle writes,
restore indexed curve reads for four recognized shaders and measure frame
pacing. Profile 22h removes the extra GPU progress probes used by 22g.
The downloadable build predates these changes.

The December 20 source update adds [sampled parameter snapshots](docs/GEOMETRY.md)
and separates invalid compute output from changes during transfer. In a private
M1 run the tester defeated the first colossus and reported a smooth statue
collapse. Both combat captures show rendering defects. The session later
ended with a Metal out-of-memory error. The downloadable build predates
these diagnostics.

The December 19 source update adds [temple diagnostics and experimental
saves](docs/TEMPLE.md). It can isolate repeated compute dispatches after a
slow Metal encoder and start with a cold cache when no compatible cache is
available. Gameplay performance and save persistence still need testing.

The December 18 update includes paired attribute and position writeback for
reviewed surface profiles. Three completed M1 trials had matching geometry
and no reported stray polygons on the tested route. Wider visual validation
remains open. [Capture results and limitations](docs/GEOMETRY.md)

## Apple Silicon executable

Download the runtime ZIP, extract it, then open **Jugar.command**. It uses your own decrypted game and original system modules. [ARM64 download](https://github.com/braito4/sotc-mac/releases/download/metal-arm64-2026-11-22/SotC-Mac-arm64.zip) · [Launch instructions](docs/BINARY.md)

## Build and run

Requires Apple Silicon, macOS 15 or newer, Xcode Command Line Tools, Python 3,
CMake, Ninja, pkg-config and glslang. Use a native ARM64 Terminal.

```sh
git clone https://github.com/braito4/sotc-mac.git
cd sotc-mac
bash build.sh
bash run.sh /absolute/path/to/CUSA08809
```

Supply your own decrypted game (CUSA08809, update 1.01), assets and required
original system modules. None are included here. See [BUILD](docs/BUILD.md)
for tool installation, module locations and settings.

The launcher defaults to a three-minute run. For manual closing:

```sh
SOTC_RUN_SECONDS=0 bash run.sh /absolute/path/to/CUSA08809
```

## What is included

- Pinned dependency recipes, native host adapters and checked renderer patches.
- Index-buffer corrections for offsets above 4 GiB, staging/lifetime safeguards,
  texture-cache corrections, audio and gamepad support.
- Generic fragmented-buffer and region support. Shader-specific propagation
  requires a separately reviewed private profile and is disabled by default.
- Build instructions, licenses and small source/build regression checks.

The repository uses a single `main` branch. Historical trial launchers, duplicate
trial patches, captures and generated builds are excluded from the current tree.
Input snapshots require a reviewed local profile and explicit opt-in.

[Corrections and validation limits](docs/CORRECTIONS.md) ·
[Credits and licenses](docs/CREDITS.md)
