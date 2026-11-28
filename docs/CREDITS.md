# Credits and licenses

This project is built on the work of:

- [Wooloomooloo2/bloodborne_mac_port](https://github.com/Wooloomooloo2/bloodborne_mac_port)
  `4565225`, through bloodborne-runtime
  [`dcaf50060880`](https://github.com/bloodborne-native/bloodborne-runtime/commit/dcaf500608806c5811dc35273125614a6ee7dae9):
  native Metal instanced tessellation routing and deferred base-instance replay,
  adapted under GPL-2.0-or-later. The CPU regression fixture is original.
- [luizgustavs/Pink-shadPS4](https://github.com/luizgustavs/Pink-shadPS4): permanent
  SotC/shadPS4 investigation reference for memory writeback/order and optional
  floating-point semantics. No Pink implementation is imported by this review.
- [MoltenVK PR #2860](https://github.com/KhronosGroup/MoltenVK/pull/2860) by
  **jamesdolan**: reference for the distinction between Vulkan timeline signaling
  and Metal command-buffer completion. Our local native-Metal retention overlay
  applies that lifetime principle at its two command-buffer creation sites;
  it does not import or replace the driver. The ownership fixture is original.
- [bloodborne-native](https://github.com/bloodborne-native): macOS ARM64 runtime and bbcpu.
  [bloodborne-mac](https://github.com/bloodborne-native/bloodborne-mac) also provides the README
  presentation used as this repository's reference.
  The pinned runtime's protected fault-field/stack diagnostics inform the local
  bounded CPU fault context; no game-specific layout is imported.
- [bbport / bloodborne_pc](https://github.com/deadinside28/bloodborne_pc) by **deadinside28**:
  foundational native PS4 game runtime and porting work.
- [bmy/bbport-mac](https://github.com/bmy/bbport-mac): reviewed buffer-copy batching
  and stale reduced-scene proxy detection, adapted through checked local overlays.
  The proxy correction adds deferred ownership and cache invalidation specific to
  this integration; see the source review.
- [shadPS4](https://github.com/shadps4-emu/shadPS4): PS4 runtime foundations and API reference,
  including the fiber HLE on which the SotC reference is based, the internal module-loader
  ABI, DiscMap query/error definitions, event-flag contracts, and dialog and network ABI/error
  definitions, UserService error definitions, GNM ABI/error definitions, SystemService safe-area layouts/errors, and VideoOut ABI/errors. Unavailable-service error policies
  are specific to this diagnostic.
- [AjncSystem/ShadowOfTheColossus-PC](https://github.com/AjncSystem/ShadowOfTheColossus-PC):
  SotC input preparation, module linking and runtime reference, including fiber API layouts
  and behavior, direct-memory availability handling and the C event-flag reference.
- [Zydis](https://github.com/zyantific/zydis) and [Zycore](https://github.com/zyantific/zycore-c):
  instruction decoding dependencies, under their upstream MIT licenses.
- [Intel Software Developer's Manual, Volume 2B](https://cdrdv2-public.intel.com/774487/253667-sdm-vol-2b.pdf):
  section 4.1 and the PCMPISTRM instruction entry define the string-mask extension's semantics.
- [AMD64 Architecture Programmer's Manual, Volume 4, revision 3.27](https://docs.amd.com/v/u/en-US/26568_3.27_APM_Vol4_PUB):
  the EXTRQ and INSERTQ entries define the SSE4a field extension and its synthetic oracle.
- [QEMU v10.1.0 SSE helpers](https://github.com/qemu/qemu/blob/v10.1.0/target/i386/ops_sse.h):
  reference for the explicit shift/mask/truncate compatibility policy when AMD leaves
  EXTRQ/INSERTQ overrunning fields undefined. This policy is not a hardware guarantee.
- [OpenOrbis PS4 Toolchain](https://github.com/OpenOrbis/OpenOrbis-PS4-Toolchain):
  [user type definitions](https://github.com/OpenOrbis/OpenOrbis-PS4-Toolchain/blob/master/include/orbis/_types/user.h)
  and [UserService declarations](https://github.com/OpenOrbis/OpenOrbis-PS4-Toolchain/blob/master/include/orbis/UserService.h)
  provide the local user adapter's guest ABI reference.

The local typed-integer blit overlay extends bloodborne-runtime's native Metal
fullscreen-triangle blit implementation. Its integer shader bodies and synthetic
fixtures are original local additions, scoped against the
[Vulkan blit contract](https://docs.vulkan.org/refpages/latest/refpages/source/vkCmdBlitImage.html).
No AnyPS5 or game shader code is copied.

The local binding-copy sharing and staging-tail overlays and their fixtures are
original additions to bloodborne-runtime's unified-memory fallback and
staging-pool contracts.
The regression compiles the credited upstream methods with synthetic CPU
doubles; no game code or data is included.

## Pinned source revisions

| Project | Revision |
|---|---|
| bloodborne-runtime | `994846bb7bb5c017761df407973f53ff8db726d5` |
| bloodborne-recomp | `4d9c38444cac9b58c088685042665b8dd5314b54` |
| ShadowOfTheColossus-PC | `75b48137bc33c3f26242ed064a53cff28916c88f` |
| README layout reference: bloodborne-mac | `134780d9544dc726061a21993011434c9d746406` |
| Zydis | `v4.1.1` |

The version lock in `tools/dependencies.json` lists selected library,
submodule and host-tool versions. The nested-command coroutine correction is
adapted from AjncSystem's `c9be8142ac76`, extending completed-frame cleanup to our
two analogous self-test scopes. bmy's proxy detection and our local deferred
ownership/cache invalidation remain. Earlier per-commit backports are now part
of the selected runtime base; the consolidated checked overlay preserves their
credits and the independent SotC/ARM64 adaptations.

The project code is licensed under **GNU GPL version 2 or later**; see [LICENSE](../LICENSE).
Upstream submodules retain their own license files and attribution. The memory, CPU context
and vector adapters reuse pinned upstream implementations rather than copying them into a
competing runtime. The memory adapter now includes a digest-checked private copy with growable
GPU notification storage; its allocator and hook dispatch stay upstream. The source checkout
remains unchanged. Fiber adapter comments identify its upstream reference.

No game code, assets, generated game functions, saves or executable images are distributed in the source repository. Private portable packages created by the owner contain their supplied game files.

The isolated GPU builder uses bloodborne-runtime's pinned renderer and macOS dependency
recipes (including the bbport and shadPS4 foundations), with a checked build-only subset for
ARM64 renderer dependencies. It excludes the app-bundle runtimes and does not alter or claim
authoring of the upstream renderer, shader recompiler, FSR-Vulkan or Dear ImGui sources.

The isolated renderer now includes three reviewed upstream backports for auxiliary
tessellation locations, cache invalidation and Metal resource lifetime. Their exact
commits, adaptations and regression evidence are recorded in the
upstream review; patch files preserve upstream license notices.

The shader-slice bounds and private failure-provenance overlay is original local
work on the selected shadPS4 decoder (GPL-2.0-or-later). Its synthetic instructions
and protected-page fixture contain no extracted game code. Upstream decoder
source retains its original copyright and license notices.

The native Metal command-admission gate is original local code. Its CPU/Fundation
fixtures exercise the selected runtime commit wrapper without a Metal device or
game content; they do not establish native memory savings or title compatibility.

The SotC overlay also includes shadPS4 commit `ca36c7e31e9edb958db8d2b94a0721e58eca9daf`
(PR #5524, DanielSvoboda): independent mip-level and array-layer containment checks
in texture-cache overlap and reuse decisions.

November 2 selective backports: shadPS4 `3b53747` (LRU early termination);
bloodborne-runtime `44de77d` (renderer QoS subset) and `1117dda` (GPU-only texture retention).

- Standalone CPU candidate: [bloodborne-native/bbcpu](https://github.com/bloodborne-native/bbcpu),
  commit `3f9b6c1a11d5a443ee2e556a0d1f3aec4a73f0ca`. Extracted CPU project,
  uncached recompilation hashing, guest return recovery and shared trap handling;
  native ARM64 JIT and interpreter retained with checked SotC adapters.

The GPU range tracker and its randomized test are by Adam Durham and were
adapted from the GPL-2.0-or-later Bloodborne runtime. The cleared CMask behavior
comes from shadPS4. [Upstream revisions and integration details](REFERENCE_REVIEW_20261128.md)
