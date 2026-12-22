// SPDX-License-Identifier: GPL-2.0-or-later
#pragma once
#include "gpu_pool_import_margin.h"
#include "gpu_pool_windows.h"
#include <map>

namespace SotcPoolRegions {
constexpr Size RegionMiB = 1ull << 20;

// Only retire an import after the last page-table alias has been invalidated.
// Prepared and queued work still needs the backend's deferred lifetime fence.
template<class Buffer> struct UnmappedRegions {
    std::map<Size, const Buffer*> candidates;

    void Forget(State<Buffer>& p, Size first, Size last) {
        std::lock_guard lock(p.mutex);
        if (p.imported > 4096 * RegionMiB) {
            for (auto it=p.block_base.lower_bound(first); it!=p.block_base.end() && it->first<=last; ++it) {
                auto r=p.regions.upper_bound(it->second);
                if (r==p.regions.begin()) continue;
                --r;
                if (it->second < r->second.end && r->second.end-r->first <= 256 * RegionMiB)
                    candidates.emplace(r->first, r->second.buffer.get());
            }
        }
        p.Forget(first,last);
    }

    template<class Retire> void Trim(State<Buffer>& p, Retire retire) {
        if (candidates.empty()) return;
        std::lock_guard lock(p.mutex);
        for (const auto& [block,base] : p.block_base) {
            auto r=p.regions.upper_bound(base);
            if (r==p.regions.begin()) continue;
            --r;
            if (base < r->second.end) candidates.erase(r->first);
            if (candidates.empty()) return;
        }
        for (const auto& [start, original] : candidates) {
            if (p.imported <= 4096 * RegionMiB) break;
            auto r=p.regions.find(start);
            if (r==p.regions.end() || r->second.buffer.get()!=original) continue;
            const Size size=r->second.end-start;
            if (size>256*RegionMiB) continue;
            auto buffer=std::move(r->second.buffer);
            p.regions.erase(r);
            p.imported-=size;
            p.reported=std::min(p.reported,p.imported);
            retire(std::move(buffer));
            std::fprintf(stderr,"SOTC_POOL_RETIRE bytes=%llu active=%llu\n",
                         (unsigned long long)size,(unsigned long long)p.imported);
        }
        candidates.clear();
    }
};

// Reserve space on both sides of a large import to avoid repeated multi-GiB
// replacements for small extensions. Include only fully covered neighbours.
// State::Acquire still performs all ownership changes and page-table rewrites.
template<class Buffer, class Factory, class Retire, class Rewrite>
std::pair<const Buffer*,Size> AcquireReserved(State<Buffer>& p, Size physical, Size bytes,
                                              Factory factory, Retire retire, Rewrite rewrite) {
    std::lock_guard lock(p.mutex);
    const auto request=Align(physical,bytes,p.pool_size);
    if (!request) return {nullptr,0};
    auto [start,end]=*request;
    auto first=p.regions.upper_bound(start);
    if (first!=p.regions.begin()) {
        auto prev=std::prev(first);
        if (prev->second.end>=end) return {prev->second.buffer.get(),prev->first};
        if (prev->second.end>start) first=prev;
    }
    auto next=first;
    while (next!=p.regions.end() && next->first<end) {
        start=std::min(start,next->first);
        end=std::max(end,next->second.end);
        ++next;
    }
    const Size required=end-start;
    constexpr Size margin=8*Piece;
    if (required<2048*RegionMiB || required>4096*RegionMiB-2*margin)
        return AcquireWithMargin(p,physical,bytes,factory,retire,rewrite);
    Size low=start-std::min(start,margin), high=end+std::min(p.pool_size-end,margin);
    // Cover successive middle-pool descriptors with one on-demand import.
    // Use the existing balanced layout only for a complete fit, with at
    // most 768 MiB of extra space. Never instantiate its other windows.
    bool middle = false;
    if (required >= SotcPoolWindows::Maximum - 768 * RegionMiB &&
        required <= SotcPoolWindows::Maximum && p.pool_size > SotcPoolWindows::Maximum) {
        // Only the second window is needed, even for an unusually large pool.
        const auto plan = SotcPoolWindows::Plan(
            std::min(p.pool_size, 2 * SotcPoolWindows::Maximum), true, false);
        const auto window = plan[1];
        if (window.start <= start && end <= window.start + window.size) {
            low = window.start;
            high = window.start + window.size;
            middle = true;
        }
    }
    if (auto r=p.regions.upper_bound(low); r!=p.regions.begin()) {
        --r;
        if (r->first<low && r->second.end>low) low=r->second.end;
    }
    if (auto r=p.regions.lower_bound(high); r!=p.regions.begin()) {
        --r;
        if (r->second.end>high) high=r->first;
    }
    // Record the original input separately from the union and the actual
    // allocation. A failed factory can still fall back to the old policy.
    std::fprintf(stderr,
        "SOTC_POOL_PLAN physical=%llu bytes=%llu union_start=%llu union_end=%llu middle=%d low=%llu high=%llu\n",
        (unsigned long long)physical, (unsigned long long)bytes, (unsigned long long)start,
        (unsigned long long)end, int(middle), (unsigned long long)low, (unsigned long long)high);
    const auto prior=p.imported;
    auto result=p.Acquire(low,high-low,factory,retire,rewrite);
    if (!result.first && high-low>required)
        return AcquireWithMargin(p,physical,bytes,factory,retire,rewrite);
    if (result.first)
        std::fprintf(stderr,"SOTC_POOL_RESERVE required=%llu start=%llu bytes=%llu replaced=%llu active=%llu\n",
            (unsigned long long)required,(unsigned long long)low,(unsigned long long)(high-low),
            (unsigned long long)(prior+high-low-p.imported),(unsigned long long)p.imported);
    return result;
}
} // namespace SotcPoolRegions
