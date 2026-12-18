#pragma once
#include "gpu_animation_frame_marks.h"
#include "gpu_geometry_mark.h"

namespace SotcGeometry {
// Access the automatic and queued marks under the event handler's existing lock.
// Never label an unobserved picture "normal" or replace the active mark.
inline bool automaticRequested{};
inline AnimationFrameMarks::Mark queued{};

inline void RequestAutomatic() {
    if (!Enabled()) return;
    std::scoped_lock lock{AnimationFrameMarks::mutex};
    auto& mark = AnimationFrameMarks::pending;
    if (automaticRequested || mark.label) return;
    automaticRequested = true;
    mark = {"auto", AnimationFrameMarks::wall_us()};
    std::fprintf(stderr,"SOTC_GEOMETRY requested=auto wall_us=%lld\n",(long long)mark.wall_us);
}

inline int OnEvent(const void* raw, void*) {
    const auto& event = *static_cast<const SDL_Event*>(raw);
    if (event.type != SDL_EVENT_KEY_DOWN && event.type != SDL_EVENT_KEY_UP) return 0;
    const auto key = event.key.scancode;
    if (key != SDL_SCANCODE_F8 && key != SDL_SCANCODE_F9) return 0;
    if (event.type == SDL_EVENT_KEY_UP || event.key.repeat) return 1;
    std::scoped_lock lock{AnimationFrameMarks::mutex};
    auto& mark = AnimationFrameMarks::pending;
    auto& dst = mark.label ? queued : mark;
    // Preserve the first queued artifact if another key arrives before the flip.
    if (dst.label && (key != SDL_SCANCODE_F9 || !std::strcmp(dst.label,"artifact"))) return 1;
    dst = {key == SDL_SCANCODE_F8 ? "normal" : "artifact", AnimationFrameMarks::wall_us()};
    std::fprintf(stderr,"SOTC_GEOMETRY requested=%s wall_us=%lld queued=%d\n",
                 dst.label,(long long)dst.wall_us,int(&dst == &queued));
    return 1;
}
inline void FinishMark() {
    std::scoped_lock lock{AnimationFrameMarks::mutex};
    AnimationFrameMarks::pending = queued;
    queued = {};
}
} // namespace SotcGeometry
