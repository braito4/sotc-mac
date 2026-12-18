#include <SDL3/SDL_events.h>
#include "bbgpu.h"
#include "video_core/renderer_vulkan/vk_frame_capture.h"
#include "video_core/texture_cache/image_info.h"

static BbGpuEventFilter filter;
extern "C" void bbgpu_add_event_filter(BbGpuEventFilter callback) { filter = callback; }

static int key(SDL_Scancode code, bool repeat = false) {
    SDL_Event event{};
    event.type = SDL_EVENT_KEY_DOWN;
    event.key.scancode = code;
    event.key.repeat = repeat;
    return filter(&event, nullptr);
}

int main() {
    using Vulkan::FrameCapture;
    VideoCore::ImageInfo display{}, scene{};
    display.guest_address = 0x1000;
    scene.guest_address = 0x2000;
    const VideoCore::ImageInfo* screen = &display;
    const VideoCore::ImageInfo* target = &scene;
    FrameCapture::AddDisplayBuffer(display.guest_address);
    const auto flip = [&] { FrameCapture::OnFlip(display.guest_address); };
    flip();
    if (!filter || key(SDL_SCANCODE_A) || !key(SDL_SCANCODE_F8, true)) return 1;
    flip();
    if (FrameCapture::Active()) return 2;
    for (SDL_Scancode code : {SDL_SCANCODE_F8, SDL_SCANCODE_F9}) {
        if (!key(code)) return 3;
        flip();
        if (!FrameCapture::Active()) return 4;
        FrameCapture::BeginPass(&screen, 1, nullptr);
        FrameCapture::BeginPass(&target, 1, nullptr);
        FrameCapture::BeginCommand("draw", 12, 10);
        FrameCapture::Binding("index", 0, 2, code == SDL_SCANCODE_F8 ? 0x3000 : 0x4000,
                              6, 0x100, 0, false);
        FrameCapture::Draw(1, 2, 3, 1);
        key(SDL_SCANCODE_F9);
        FrameCapture::BeginPass(&screen, 1, nullptr);
        flip();
        if (FrameCapture::Active()) return 5;
    }
    return 0;
}
