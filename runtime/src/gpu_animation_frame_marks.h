#pragma once

#include <SDL3/SDL_events.h>
#include <chrono>
#include <cstdint>
#include <cstdio>
#include <mutex>

namespace AnimationFrameMarks {

struct Mark {
    const char* label{};
    std::int64_t wall_us{};
};

inline std::mutex mutex;
inline Mark pending;

inline std::int64_t wall_us() {
    return std::chrono::duration_cast<std::chrono::microseconds>(
        std::chrono::system_clock::now().time_since_epoch()).count();
}

inline int on_event(const void* raw, void*) {
    const auto& event = *static_cast<const SDL_Event*>(raw);
    if (event.type != SDL_EVENT_KEY_DOWN && event.type != SDL_EVENT_KEY_UP) return 0;
    const auto key = event.key.scancode;
    if (key != SDL_SCANCODE_F8 && key != SDL_SCANCODE_F9) return 0;
    if (event.type == SDL_EVENT_KEY_UP || event.key.repeat) return 1;
    std::scoped_lock lock{mutex};
    if (pending.label) {
        std::printf("Animation capture busy: pending=%s\n", pending.label);
    } else {
        pending = {key == SDL_SCANCODE_F8 ? "normal" : "artifact", wall_us()};
        std::printf("Animation capture requested: %s wall_us=%lld\n", pending.label,
                    static_cast<long long>(pending.wall_us));
    }
    std::fflush(stdout);
    return 1;
}

inline Mark snapshot() {
    std::scoped_lock lock{mutex};
    return pending;
}

inline void finish() {
    std::scoped_lock lock{mutex};
    pending = {};
}

} // namespace AnimationFrameMarks
