// SPDX-License-Identifier: GPL-2.0-or-later
// Stage-boundary sampling adapted from PS4Recomp e683c35facbb.
#pragma once
#import <Metal/Metal.h>
#import <objc/runtime.h>
#include "gpu_compute_isolation.h"
#include <array>
#include <atomic>
#include <cstdio>
#include <cstdlib>
#include <cstring>
#include <mutex>
#include <vector>

@interface SotcEncoderSamples : NSObject {
@public
    id<MTLCounterSampleBuffer> buffer;
    std::array<const char*, 256> labels;
    NSUInteger count;
    SotcTemple::Trace trace;
    std::array<bool, 256> isolated;
}
@end
@implementation SotcEncoderSamples
@end

namespace SotcEncoderTimes {
inline char key;
inline std::mutex pool_mutex;
inline std::vector<id<MTLCounterSampleBuffer>> pool;
inline constexpr unsigned MaxBuffers = 8;
inline unsigned allocated = 0;
inline unsigned retry_after = 0;
inline std::atomic_uint64_t skipped{0}, failures{0}, resolved{0};

inline void ReportSkipped() {
    const auto count = ++skipped;
    if (count == 1 || count % 4096 == 0) {
        std::fprintf(stderr, "Metal encoder coverage: resolved=%llu skipped=%llu allocation_failures=%llu\n",
                     static_cast<unsigned long long>(resolved.load()), static_cast<unsigned long long>(count),
                     static_cast<unsigned long long>(failures.load()));
    }
}

inline SotcEncoderSamples* Samples(id<MTLCommandBuffer> cmd) {
    static const bool enabled = [] {
        const char* value = std::getenv("SOTC_ENCODER_TIMES");
        return value && std::strcmp(value, "1") == 0;
    }();
    if (!enabled) return nil;
    static id<MTLCounterSet> timestamps = [device = cmd.device]() -> id<MTLCounterSet> {
        if ([device supportsCounterSampling:MTLCounterSamplingPointAtStageBoundary]) {
            for (id<MTLCounterSet> set in device.counterSets) {
                if ([set.name isEqualToString:MTLCommonCounterSetTimestamp]) return set;
            }
        }
        std::fprintf(stderr, "Metal encoder timing unavailable on %s\n", device.name.UTF8String);
        return nil;
    }();
    if (!timestamps) return nil;
    SotcEncoderSamples* samples = objc_getAssociatedObject(cmd, &key);
    if (samples) return samples->buffer ? samples : nil;
    samples = [SotcEncoderSamples new];
    objc_setAssociatedObject(cmd, &key, samples, OBJC_ASSOCIATION_RETAIN_NONATOMIC);
    {
        std::lock_guard lock(pool_mutex);
        if (!pool.empty()) {
            samples->buffer = pool.back();
            pool.pop_back();
        } else if (retry_after) {
            --retry_after;
            ReportSkipped();
            return nil;
        } else if (allocated < MaxBuffers) {
            ++allocated;
        } else {
            ReportSkipped();
            return nil;
        }
    }
    if (!samples->buffer) {
        auto* desc = [MTLCounterSampleBufferDescriptor new];
        desc.counterSet = timestamps;
        desc.storageMode = MTLStorageModeShared;
        desc.sampleCount = 4 * samples->labels.size();
        NSError* error = nil;
        samples->buffer = [cmd.device newCounterSampleBufferWithDescriptor:desc error:&error];
        if (!samples->buffer) {
            // A smaller device limit may apply. Reuse completed buffers during backoff.
            ++failures;
            ReportSkipped();
            {
                std::lock_guard lock(pool_mutex);
                --allocated;
                retry_after = 4096;
            }
            static std::once_flag warning;
            std::call_once(warning, [&]{ std::fprintf(stderr, "Metal encoder timing allocation: %s\n",
                                                     error.localizedDescription.UTF8String); });
            return nil;
        }
    }
    [cmd addCompletedHandler:^(id<MTLCommandBuffer> done) {
        if (done.status != MTLCommandBufferStatusCompleted) {
            ReportSkipped();
            std::lock_guard lock(pool_mutex);
            --allocated;
            return;
        }
        const auto n = std::min(samples->count, samples->labels.size());
        NSData* data = n ? [samples->buffer resolveCounterRange:NSMakeRange(0, 4 * n)] : nil;
        if (n && data.length >= n * 4 * sizeof(MTLCounterResultTimestamp)) {
            const auto* values = static_cast<const MTLCounterResultTimestamp*>(data.bytes);
            uint64_t longest = 0;
            NSUInteger peak = 0, stage = 0, valid = 0;
            for (NSUInteger i = 0; i < n; ++i) {
                const bool render = std::strcmp(samples->labels[i], "compute") &&
                                    std::strcmp(samples->labels[i], "blit");
                for (NSUInteger k = 0; k < (render ? 2 : 1); ++k) {
                    const auto a = values[4*i+2*k].timestamp, b = values[4*i+2*k+1].timestamp;
                    if (!a || b <= a || a == MTLCounterErrorValue || b == MTLCounterErrorValue) continue;
                    ++valid;
                    // Report every isolated slow interval, even when it is not the maximum.
                    if (samples->isolated[i] && !samples->trace.omitted[i] && b-a >= 25000000) {
                        for (const auto& r : samples->trace.records) {
                            if (r.encoder != i || r.indirect || r.repeats != 1) continue;
                            std::fprintf(stderr,"SOTC_ISOLATED wall_us=%lld ms=%.3f shader=%s grid=%ux%ux%u threads=%ux%ux%u\n",
                                SotcTemple::WallUs(), (b-a)/1e6, r.entry, r.x, r.y, r.z, r.tx, r.ty, r.tz);
                        }
                    }
                    if (b-a > longest) { longest = b-a; peak = i; stage = k; }
                }
            }
            if (valid) ++resolved;
            else ReportSkipped();
            if (valid && longest >= 250000000 && !std::strcmp(samples->labels[peak], "compute")) {
                samples->trace.Report(static_cast<unsigned>(peak), longest/1e6);
                if (SotcIsolation::Enabled() && !samples->isolated[peak]) {
                    const unsigned count = SotcIsolation::window.Learn(samples->trace, peak, longest/1e6);
                    if (count) std::fprintf(stderr,"SOTC_ISOLATION_ARM entries=%u budget=%u\n",
                                            count, SotcIsolation::Window::Budget);
                }
            }
            static std::atomic_uint batches{0};
            if (longest >= 25000000 || batches.fetch_add(1, std::memory_order_relaxed) % 4096 == 0) {
                std::fprintf(stderr, "Metal encoder timing: buffer=%p peak=%s encoder=%zu stage=%zu "
                        "ms=%.3f valid_intervals=%zu observed=%zu omitted=%zu\n",
                        (__bridge void*)done, valid ? samples->labels[peak] : "unavailable",
                        peak, stage, longest/1e6, valid, n, samples->count-n);
            }
        } else {
            ReportSkipped();
        }
        std::lock_guard lock(pool_mutex);
        pool.push_back(samples->buffer);
    }];
    return samples;
}
inline bool Separate(id<MTLCommandBuffer> cmd, const char* entry) {
    if (!SotcIsolation::Enabled() || !entry) return false;
    auto* s = Samples(cmd);
    return s && s->count < s->labels.size() && s->trace.records.size() < SotcTemple::Trace::Limit &&
           SotcIsolation::window.Select(entry);
}
inline void Dispatch(id<MTLCommandBuffer> cmd, const char* entry, bool indirect,
                     unsigned x, unsigned y, unsigned z, unsigned tx, unsigned ty, unsigned tz, bool isolated = false) {
    auto* s = (SotcEncoderSamples*)objc_getAssociatedObject(cmd, &key);
    if (!s || !s->buffer || !s->count || s->count > s->labels.size()) return;
    const auto index = s->count-1;
    if (!std::strcmp(s->labels[index], "compute")) {
        s->trace.Add(static_cast<unsigned>(index),entry,indirect,x,y,z,tx,ty,tz);
        s->isolated[index] = isolated;
    }
}
inline NSUInteger Next(SotcEncoderSamples* s, const char* label) {
    const auto i = s->count++;
    if (i >= s->labels.size()) return NSNotFound;
    s->labels[i] = label;
    return i * 4;
}
inline id<MTLRenderCommandEncoder> Render(id<MTLCommandBuffer> cmd, MTLRenderPassDescriptor* pass,
                                          const char* label) {
    if (auto* s = Samples(cmd)) {
        const auto i = Next(s, label);
        if (i != NSNotFound) {
            pass = [pass copy];
            auto* a = pass.sampleBufferAttachments[0];
            a.sampleBuffer = s->buffer;
            a.startOfVertexSampleIndex = i;
            a.endOfVertexSampleIndex = i+1;
            a.startOfFragmentSampleIndex = i+2;
            a.endOfFragmentSampleIndex = i+3;
        }
    }
    return [cmd renderCommandEncoderWithDescriptor:pass];
}
inline id<MTLComputeCommandEncoder> Compute(id<MTLCommandBuffer> cmd) {
    if (auto* s = Samples(cmd)) {
        const auto i = Next(s, "compute");
        if (i != NSNotFound) {
            auto* d = [MTLComputePassDescriptor computePassDescriptor];
            d.dispatchType = MTLDispatchTypeSerial;
            auto* a = d.sampleBufferAttachments[0];
            a.sampleBuffer = s->buffer;
            a.startOfEncoderSampleIndex = i; a.endOfEncoderSampleIndex = i+1;
            return [cmd computeCommandEncoderWithDescriptor:d];
        }
    }
    return [cmd computeCommandEncoderWithDispatchType:MTLDispatchTypeSerial];
}
inline id<MTLBlitCommandEncoder> Blit(id<MTLCommandBuffer> cmd) {
    if (auto* s = Samples(cmd)) {
        const auto i = Next(s, "blit");
        if (i != NSNotFound) {
            auto* d = [MTLBlitPassDescriptor blitPassDescriptor];
            auto* a = d.sampleBufferAttachments[0];
            a.sampleBuffer = s->buffer;
            a.startOfEncoderSampleIndex = i; a.endOfEncoderSampleIndex = i+1;
            return [cmd blitCommandEncoderWithDescriptor:d];
        }
    }
    return [cmd blitCommandEncoder];
}
} // namespace SotcEncoderTimes
