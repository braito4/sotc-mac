# December 8 renderer update

The December source build adds model input interpolation for supported center-perspective fragment inputs, formatted-resource fixes, texture retirement ordering and Metal drawable access selection. The shader caches advance to 47/10 and the pipeline key to 7. A related December 1 development build was tested on M1. A visual and performance comparison for this source update is pending.

## Texture retirement

shadPS4 keeps evicted images tracked until readback has finished. Its implementation can recheck dirty images before publishing a deferred download. The local collector already uses a synchronous staged download and filters dirty images. The direct Metal route, however, could enqueue an image copy into imported guest memory and immediately return to the collector. The collector could then untrack and free the image while the copy was outstanding. [shadPS4 #5820](https://github.com/shadps4-emu/shadPS4/commit/9c7b73828ba60463ed0d81ce05f04aea9b60396c)

The renderer waits for the current submission before returning from an in-place download for eviction. Ordinary fence-triggered copies retain GPU stream ordering. A CPU test runs the actual direct-copy branch with a deliberately delayed completion. The previous branch overwrites a simulated guest write after page reuse. The new branch preserves that write. This verifies ordering in the fixture. The December 1 gameplay log does not identify this race as the cause of an observed artifact.

## Metal presentation

PS4Recomp enables framebuffer-only drawables for presentation. Our presenter samples the game frame, renders it into the drawable and renders the overlay there. Capturing the final screen additionally reads the drawable through a blit. The presenter requests framebuffer-only textures for normal presents and readable drawables for screen captures. It changes the layer property before acquiring the next drawable, and only when its required usage changes. A CPU test exercises consecutive ordinary frames, consecutive captures and resumption. Native visual and performance comparisons remain open. [PS4Recomp implementation](https://github.com/wie-project/PS4Recomp/commit/e23421a27b00afa94382688f5f06cfd45e9aab90)

## Other references

SotC-PC 0.79.1 disables its draw-thread replay shortcut by default after reports of sky and particle rectangles. Our active Metal renderer has no corresponding DrawReplay implementation. The model interpolation that the owner tried on December 1 remains active. SPIRV-Cross also fixed depth-comparison sampling through a copied SPIR-V object. Of 2,340 modules in the December 1 models cache, 22 contained depth-comparison instructions. None used an `OpCopyObject` result as the sampled-image operand of those instructions. [SotC-PC 0.79.1](https://github.com/AjncSystem/ShadowOfTheColossus-PC/commit/56c97b4bb0cced3ff72d65b375944a5cb3bf86a8) · [SPIRV-Cross #2775](https://github.com/KhronosGroup/SPIRV-Cross/commit/9386697ee5848b5244ebd39009568822a9d915bb)

## Revisions checked

The table records the observed default heads, except for bbport-mac, which tracks `macos-native-0.6`. The comparison baseline is the November 28 inventory. Implementation review focused on selected renderer changes.

| Repository | Revision |
| --- | --- |
| bloodborne-native/bloodborne-recomp | [`120424b5f6f2`](https://github.com/bloodborne-native/bloodborne-recomp/commit/120424b5f6f2c1adc0be5b6adb8ba25b1bf95db7) |
| shadps4-emu/shadPS4 | [`6e1902d9fd61`](https://github.com/shadps4-emu/shadPS4/commit/6e1902d9fd6176739b22c131e49d5584014f6fac) |
| bmy/bbport-mac | [`a69f56af2069`](https://github.com/bmy/bbport-mac/commit/a69f56af2069df45357e86c27396baa945b53231) |
| AjncSystem/ShadowOfTheColossus-PC | [`02b8702adfad`](https://github.com/AjncSystem/ShadowOfTheColossus-PC/commit/02b8702adfad5301a8b404c18945352826d9fadc) |
| KhronosGroup/SPIRV-Cross | [`41c2648c7d1d`](https://github.com/KhronosGroup/SPIRV-Cross/commit/41c2648c7d1d45b9c97922af2f6ad75e26802c29) |
| luizgustavs/Pink-shadPS4 | [`4a3511ba9aa3`](https://github.com/luizgustavs/Pink-shadPS4/commit/4a3511ba9aa33b59ab0e57048013b0b85d29402a) |
| KhronosGroup/MoltenVK | [`5189f8de86ec`](https://github.com/KhronosGroup/MoltenVK/commit/5189f8de86ec365860f63bf1da736815cfaea5cd) |
| bloodborne-native/bloodborne-runtime | [`c61d264e0e70`](https://github.com/bloodborne-native/bloodborne-runtime/commit/c61d264e0e7032cd095adca56985223af973410e) |
| boykopovar/AnyPS5 | [`7f6bdec752d3`](https://github.com/boykopovar/AnyPS5/commit/7f6bdec752d33a10df8e7ba17cfda9b94102dbed) |
| bloodborne-native/bbcpu | [`977fff40838f`](https://github.com/bloodborne-native/bbcpu/commit/977fff40838f27c7c5a6ea906c8360a01ffbd5f9) |
| shadexternals/mesa-kosmickrisp | [`89621426a239`](https://github.com/shadexternals/mesa-kosmickrisp/commit/89621426a2390cf94f07187cd99a3d158d4295f5) |
| ptitSeb/box64 | [`0df733f7490c`](https://github.com/ptitSeb/box64/commit/0df733f7490ced7ddbf7639df9ebbd1ac6f0bf6f) |
| bloodborne-native/bloodborne-mac | [`24e0708ebd84`](https://github.com/bloodborne-native/bloodborne-mac/commit/24e0708ebd84a2aa1d665a2f5a52a3db72fb2046) |
| wie-project/PS4Recomp | [`d04192fafaaa`](https://github.com/wie-project/PS4Recomp/commit/d04192fafaaa3eeeb224eec776ea67e7a74e04ae) |
| nacimoualla/orbis-on-macos | [`3743444d25ef`](https://github.com/nacimoualla/orbis-on-macos/commit/3743444d25effbfb7983348719caac2633cb1c10) |
