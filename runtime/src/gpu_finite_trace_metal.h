// SPDX-License-Identifier: GPL-2.0-or-later
#pragma once
#include "gpu_finite_trace.h"
#include <cstdio>
#include <cstring>

namespace SotcFinite {
struct Pipeline {
    id<MTLComputePipelineState> state=nil;
    id<MTLDevice> owner=nil;
    bool attempted=false;
    std::string sites;
};

// Built only for the two selected sources, outside the game's binary archive.
// Use the same language, math mode and threadgroup limit as the regular kernel.
inline void Build(Pipeline& item, id<MTLDevice> device, int target, const std::string& src) {
    item.attempted=true;
    item.owner=device;
    auto variant=Instrument(target,src);
    if (!variant.count) return;
    auto options=[MTLCompileOptions new];
    options.languageVersion=MTLLanguageVersion3_1;
    const auto* safe=std::getenv("BB_MSL_SAFE_MATH");
    const bool strict=safe && safe[0]=='1';
    if (@available(macOS 15.0, *)) options.mathMode=strict ? MTLMathModeSafe : MTLMathModeFast;
    else options.fastMathEnabled=!strict;
    NSError* error=nil;
    id<MTLLibrary> lib=[device newLibraryWithSource:[NSString stringWithUTF8String:variant.source.c_str()]
                                           options:options error:&error];
    auto function=[lib newFunctionWithName:[NSString stringWithUTF8String:Names[target].data()]];
    if (function) {
        auto desc=[MTLComputePipelineDescriptor new];
        desc.computeFunction=function;
        desc.maxTotalThreadsPerThreadgroup=64;
        item.state=[device newComputePipelineStateWithDescriptor:desc options:MTLPipelineOptionNone
                                                    reflection:nil error:&error];
    }
    if (!item.state) {
        std::fprintf(stderr,"SOTC_FINITE compile_failed target=%d detail=%.240s\n",target,
                     error ? error.localizedDescription.UTF8String : "missing function");
        return;
    }
    item.sites=std::move(variant.sites);
    std::fprintf(stderr,"SOTC_FINITE ready target=%d sites=%u strict=%d\n",target,variant.count,int(strict));
}

struct Probe {
    id<MTLBuffer> data=nil;
    id<MTLComputePipelineState> state=nil;
    std::string base, sites;
    int target=-1;

    void Prepare(id<MTLDevice> device, const std::string& path, const std::string& entry,
                 unsigned buffers,unsigned x,unsigned y,unsigned z,
                 unsigned tx,unsigned ty,unsigned tz) {
        if (path.empty() || !Enabled()) return;
        target=Target(entry);
        if (target<0) return;
        if (!Fits(buffers,x,y,z,tx,ty,tz)) {
            std::fprintf(stderr,"SOTC_FINITE skipped target=%d reason=layout\n",target);
            return;
        }
        auto& registry=Sources();
        {
            static Pipeline pipelines[2];
            std::lock_guard lock(registry.mutex);
            auto& item=pipelines[target];
            const auto& src=registry.sources[target];
            if (src.empty() || (item.attempted && item.owner!=device)) {
                std::fprintf(stderr,"SOTC_FINITE skipped target=%d reason=source_or_device\n",target);
                return;
            }
            if (!item.attempted) Build(item,device,target,src);
            if (!item.state) {
                std::fprintf(stderr,"SOTC_FINITE skipped target=%d reason=pipeline\n",target);
                return;
            }
            sites=item.sites;
            state=item.state;
        }
        const unsigned bytes=x*64u*RowBytes;
        data=[device newBufferWithLength:bytes options:MTLResourceStorageModeShared];
        if (!data) {
            state=nil;
            std::fprintf(stderr,"SOTC_FINITE skipped target=%d reason=allocation\n",target);
            return;
        }
        std::memset(data.contents,0,bytes);
        base=path;
    }

    // Only called after writeback's existing synchronized Finish. This probe
    // neither commits an extra buffer nor replays a guest dispatch.
    void Save() const {
        if (!data) return;
        const bool ok=SotcScatterGuard::Save(base+"-finite.bin",data.contents,data.length) &&
                      SotcScatterGuard::Save(base+"-finite.sites",sites.data(),sites.size());
        std::fprintf(stderr,"SOTC_FINITE captured target=%d saved=%d lanes=%llu\n",target,int(ok),
                     (unsigned long long)(data.length/RowBytes));
    }
};
} // namespace SotcFinite
