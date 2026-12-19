// SPDX-License-Identifier: GPL-2.0-or-later
// Learn only from completed compute encoders. Keep guest memory and driver objects out of the filter.
#pragma once
#include "gpu_temple_trace.h"
#include <atomic>
#include <chrono>
#include <cstdlib>
#include <mutex>
#include <set>
#include <string_view>

namespace SotcIsolation {
using Clock = std::chrono::steady_clock;
inline bool Enabled() {
    static const bool enabled = [] {
        const auto* flag = std::getenv("SOTC_ISOLATE_COMPUTE");
        return flag && !std::strcmp(flag, "1");
    }();
    return enabled;
}

class Window {
    std::mutex mutex;
    std::set<std::string, std::less<>> entries;
    std::atomic<unsigned> remaining{};
    Clock::time_point deadline{};
public:
    static constexpr unsigned Budget = 1024;
    unsigned Learn(const SotcTemple::Trace& trace, unsigned encoder, double ms,
                   Clock::time_point now = Clock::now()) {
        if (encoder >= trace.omitted.size() || trace.omitted[encoder] || !(ms >= 1000)) return 0;
        std::lock_guard lock(mutex);
        if (remaining && now < deadline) return 0;
        entries.clear();
        for (const auto& record : trace.records)
            if (record.encoder == encoder && !record.indirect) entries.emplace(record.entry);
        deadline = now + std::chrono::seconds(15);
        remaining = entries.empty() ? 0 : Budget;
        return static_cast<unsigned>(entries.size());
    }
    bool Select(const char* name, Clock::time_point now = Clock::now()) {
        if (!remaining.load(std::memory_order_relaxed) || !name) return false;
        std::lock_guard lock(mutex);
        if (now >= deadline) remaining = 0;
        if (!remaining || !entries.contains(std::string_view(name))) return false;
        --remaining;
        return true;
    }
};
inline Window window;
} // namespace SotcIsolation
