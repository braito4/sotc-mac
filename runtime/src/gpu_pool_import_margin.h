// The M1 traces include two successive 16 MiB extensions of a 3 GiB import.
// Keep room for those extensions at either free edge of a large import.
#pragma once
#include "gpu_pool_regions.h"
#include <cstdio>
#include <iterator>

namespace SotcPoolRegions {
template<class Buffer, class Factory, class Retire, class Rewrite>
std::pair<const Buffer*, Size> AcquireWithMargin(State<Buffer>& state, Size physical, Size bytes,
                                                 Factory factory, Retire retire, Rewrite rewrite) {
    std::lock_guard lock(state.mutex);
    const auto request = Align(physical, bytes, state.pool_size);
    if (!request) return {nullptr, 0};
    auto [start, end] = *request;
    auto first = state.regions.upper_bound(start);
    if (first != state.regions.begin()) {
        auto previous = std::prev(first);
        if (previous->second.end >= end) return {previous->second.buffer.get(), previous->first};
        if (previous->second.end > start) first = previous;
    }
    auto next = first;
    while (next != state.regions.end() && next->first < end) {
        start = std::min(start, next->first);
        end = std::max(end, next->second.end);
        ++next;
    }
    constexpr Size GiB = Size{1} << 30;
    constexpr Size margin = 2 * Piece;
    const Size required = end - start;
    if (required >= 2 * GiB && required <= 4 * GiB - 2 * margin) {
        const Size lower = first == state.regions.begin() ? 0 : std::prev(first)->second.end;
        const Size upper = next == state.regions.end() ? state.pool_size : next->first;
        start -= std::min(margin, start - lower);
        end += std::min(margin, upper - end);
        std::fprintf(stderr, "Pool import margin: required_bytes=%llu import_start=%llu import_bytes=%llu\n",
                     (unsigned long long)required, (unsigned long long)start, (unsigned long long)(end - start));
    }
    auto result = state.Acquire(start, end - start, factory, retire, rewrite);
    if (!result.first && end - start > required)
        return state.Acquire(physical, bytes, factory, retire, rewrite);
    return result;
}
} // namespace SotcPoolRegions
