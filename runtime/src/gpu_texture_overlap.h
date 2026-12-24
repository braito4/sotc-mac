// SPDX-License-Identifier: GPL-2.0-or-later
#pragma once

#include <array>
#include <atomic>
#include <cstdint>
#include <cstdio>

namespace SotcOverlap {
using Word = std::uint64_t;
constexpr Word Limit = Word{1} << 40; // TextureCache::Traits::AddressSpaceBits
constexpr Word Budget = Word{32} << 20;
constexpr bool Valid(Word base, Word bytes) {
    return base && base < Limit && bytes && bytes <= Limit - base;
}

// Writable bindings describe a possible extent. Avoid walking an entire pool
// for a single binding. Large or truncated ranges retain the original lookup.
constexpr Word Scan(Word base, Word bytes) {
    if (!base || base >= Limit || !bytes) return 0;
    return bytes <= Budget && Valid(base, bytes) ? bytes : 1;
}

enum class Action { Ignore, Exact, Protect, Mark };

template<class Image>
Action Select(Word address, Word bytes, const Image& image, bool gpu_owned, bool pending) {
    const auto& info = image.info;
    const Word base = info.guest_address;
    const Word size = info.guest_size;
    if (!Scan(address, bytes)) return Action::Ignore;
    if (address == base) return Action::Exact;
    if (bytes > Budget || !Valid(address, bytes) || !Valid(base, size) ||
        address >= base + size || base >= address + bytes) return Action::Ignore;
    // A partial buffer range cannot supply the untouched bytes of a render
    // target. Never promote it to a full-image source for a GPU-owned image.
    if (gpu_owned || image.usage.storage || image.usage.render_target ||
        image.usage.depth_target || info.num_samples != 1 || info.props.is_depth ||
        info.props.has_stencil || info.meta_info.cmask_addr || info.meta_info.fmask_addr ||
        info.meta_info.htile_addr || size > Budget) return Action::Protect;
    return pending ? Action::Ignore : Action::Mark;
}

// Bounded telemetry only. A collision loses a sample, never a refresh.
// Match image lifetime by UID, not by the guest address which can be reused.
struct Trace {
    std::array<std::atomic<Word>, 4096> pending{};
    std::atomic<Word> marks{}, protected_images{}, uploads{}, capped{};
    static bool Sample(Word n) { return n <= 32 || (n & (n - 1)) == 0; }

    void Record(Action action, Word uid, Word base, Word size, Word addr, Word bytes) {
        const bool mark = action == Action::Mark;
        const Word n = mark ? ++marks : ++protected_images;
        if (mark) pending[uid % pending.size()].store(uid + 1, std::memory_order_relaxed);
        if (Sample(n))
            std::printf("SOTC_OVERLAP %s n=%llu uid=%llu image=%#llx+%llu range=%#llx+%llu\n",
                        mark ? "mark" : "protect", (unsigned long long)n,
                        (unsigned long long)uid, (unsigned long long)base,
                        (unsigned long long)size, (unsigned long long)addr, (unsigned long long)bytes);
    }
    bool Take(Word uid) {
        Word token = uid + 1;
        return pending[uid % pending.size()].compare_exchange_strong(
            token, 0, std::memory_order_relaxed);
    }
    void Uploaded(Word uid, Word base) {
        if (!Take(uid)) return;
        const Word n = ++uploads;
        if (Sample(n))
            std::printf("SOTC_OVERLAP upload n=%llu uid=%llu image=%#llx\n",
                        (unsigned long long)n, (unsigned long long)uid, (unsigned long long)base);
    }
    void Capped(Word bytes) {
        const Word n = ++capped;
        if (Sample(n))
            std::printf("SOTC_OVERLAP capped n=%llu bytes=%llu\n",
                        (unsigned long long)n, (unsigned long long)bytes);
    }
};
inline Trace trace;
} // namespace SotcOverlap
