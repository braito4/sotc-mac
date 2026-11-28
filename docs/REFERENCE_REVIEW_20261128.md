# Native renderer dependency review · 28 November 2026

## Integrated in the source build

| Upstream change | Integration on Apple Silicon |
| --- | --- |
| [Bloodborne runtime, disjoint GPU ranges](https://github.com/bloodborne-native/bloodborne-runtime/commit/7556913df5a43255684e12ece65050e4a04c844b) | Use the upstream ordered map for GPU-modified ranges, fault ranges, read traps and rasterizer mappings. Adding a span across several disjoint intervals must cover the entire union. Preserve the existing mapping locks and buffer-cache notifications. The original fix and randomized test are by Adam Durham. |
| [shadPS4, cleared CMask reads](https://github.com/shadps4-emu/shadPS4/commit/78a8a54dd5a25b05275d4918bd52d30f1511bbed) | When a buffer reads a CMask whose slices are all marked clear, fill the requested destination span with zeros. A partial mask follows the existing path. HTile retains its separate fill value. |

The upstream randomized interval test passed on both the previous and updated headers with this Mac's toolchain. The local metadata fixture exercises a fully cleared mask, partial masks, a different metadata type, an unknown address and HTile. Gameplay at the animation transition is still the deciding comparison for visual artifacts.

## Other changes reviewed

| Project | Decision |
| --- | --- |
| [SotC-PC 0.78](https://github.com/AjncSystem/ShadowOfTheColossus-PC/commit/c6f24fa9b4d414cd045bcf0b4b5ecaee189aa15e) | DrawReplay and FAST_BIND rely on descriptor invalidation after helper passes, GPU writes and rejected pipelines. The reviewed native implementation binds these resources differently. Porting the cache requires tracking those same invalidations and comparing the draws against the uncached path. |
| [PS4Recomp, Metal 3 draw boundaries](https://github.com/wie-project/PS4Recomp/commit/b5731b8bdb6924dce08a59b7a11429a7d28c95f6) | The earlier threshold commit in BeginPass could release an index allocation before its draw. The new upstream site precedes draw preparation. The experimental local pass-boundary option has been retired. The public renderer uses its ordinary submissions. |
| [shadPS4, gradient sampling](https://github.com/shadps4-emu/shadPS4/commit/0579998122d99fbd0cc0f371e096d210be3440bc) | The local SPIR-V gradient emitter accepts a minimum LOD parameter but omits it from the emitted operands. Adding the opcode alone would lose that part of the guest operation. |
| [SPIRV-Cross](https://github.com/KhronosGroup/SPIRV-Cross), [Pink](https://github.com/luizgustavs/Pink-shadPS4), [Bloodborne recomp](https://github.com/bloodborne-native/bloodborne-recomp) | SPIRV-Cross main has newer MSL work, including ordered floating-point comparisons. The selected SDK tag is still the newest in its series. Pink and the CPU recompiler matched the previously reviewed revisions. |

The dated entry in `tools/dependencies.json` records 15 reference heads and the tag comparison for 16 packages. Vulkan-Headers and Loader 1.4.369, SDL 3.4.20, fmt 12.2.1, magic_enum 0.10.0, Xbyak 7.46 and FFmpeg 9.1 are available. The two renderer backports use the existing dependency versions, so an M1 run can compare them against the previous toolchain.

SDL 3.4.20 includes controller-specific fixes and changes to SDL’s own Vulkan renderer. This port uses SDL for the window and input and its own Metal renderer for frames. SotC-PC’s SMT thread placement targets a different CPU topology from the M1. [SDL release notes](https://github.com/libsdl-org/SDL/releases/tag/release-3.4.20) · [SotC-PC release notes](https://github.com/AjncSystem/ShadowOfTheColossus-PC/releases/tag/v0.78)
