// SPDX-License-Identifier: GPL-2.0-or-later
#pragma once
#include "gpu_idol_curve.h"
#include <chrono>
#include <cstdio>
#include <cstring>

namespace SotcIdol {
struct Kernel {
    id<MTLDevice> owner=nil;
    id<MTLComputePipelineState> state=nil;
};
inline id<MTLComputePipelineState> Pipeline(id<MTLDevice> device,int t,unsigned mode) {
    static Kernel kernels[3][4];
    auto& r=Sources();
    std::lock_guard lock(r.mutex);
    auto& k=kernels[mode][t];
    if (r.sources[t].empty()) return nil;
    if (k.owner) return k.owner==device ? k.state : nil;
    k.owner=device;
    auto variant=mode==2 ? SotcIdolBounds::Regular(std::string(Names[t]),r.sources[t])
                         : SotcIdolBounds::Instrument(t,r.sources[t]);
    if (mode) variant=SotcCurve::Lower(t,std::move(variant));
    if (variant.empty()) return nil;
    auto options=[MTLCompileOptions new];
    options.languageVersion=MTLLanguageVersion3_1;
    const auto* safe=std::getenv("BB_MSL_SAFE_MATH");
    const bool strict=safe && safe[0]=='1';
    if (@available(macOS 15.0, *)) options.mathMode=strict ? MTLMathModeSafe : MTLMathModeFast;
    else options.fastMathEnabled=!strict;
    NSError* error=nil;
    auto lib=[device newLibraryWithSource:[NSString stringWithUTF8String:variant.c_str()]
                                 options:options error:&error];
    auto function=[lib newFunctionWithName:[NSString stringWithUTF8String:Names[t].data()]];
    if (function) {
        auto desc=[MTLComputePipelineDescriptor new];
        desc.computeFunction=function;
        desc.maxTotalThreadsPerThreadgroup=Lanes;
        k.state=[device newComputePipelineStateWithDescriptor:desc options:MTLPipelineOptionNone
                                                 reflection:nil error:&error];
    }
    if (!k.state)
        std::fprintf(stderr,"SOTC_IDOL compile_failed target=%d detail=%.240s\n",t,
                     error ? error.localizedDescription.UTF8String : "missing function");
    return k.state;
}

struct Probe {
    id<MTLComputePipelineState> state=nil;
    id<MTLBuffer> data=nil;
    template<class Owned>
    void Prepare(id<MTLDevice> device,id<MTLCommandBuffer> cmd,const std::string& entry,
                 unsigned buffers,unsigned x,unsigned y,unsigned z,unsigned tx,unsigned ty,unsigned tz,const Owned& o) {
        const int t=Target(entry);
        if (t<0 || !Enabled()) return;
        if (!cmd || !Fits(buffers,x,y,z,tx,ty,tz)) {
            std::fprintf(stderr,"SOTC_CURVE skipped target=%d reason=layout\n",t);
            return;
        }
        bool extended=false;
        for (const auto& b:o.compute_pipeline->shader->bindings) {
            if (b.kind!=Metal::ShaderBinding::Kind::Buffer || b.msl_index!=6 || b.count!=1) continue;
            const auto it=o.compute_bindings.find((b.set<<16)|b.binding);
            if (it==o.compute_bindings.end() || it->second.elements.size()!=1) break;
            const auto& ref=it->second.elements[0];
            extended=ref.buffer && ref.size==SotcCurve::Words(t)*4u && ref.offset<=ref.buffer.length &&
                     ref.size<=ref.buffer.length-ref.offset;
            break;
        }
        static std::atomic<unsigned> next{};
        unsigned seq=next.load(std::memory_order_relaxed);
        do {
            if (seq>Limit) {if (extended) state=Pipeline(device,t,2); return;}
        } while (!next.compare_exchange_weak(seq,seq+1,std::memory_order_relaxed));
        if (seq==Limit) {
            std::fprintf(stderr,"SOTC_IDOL exhausted limit=%u\n",Limit);
            if (extended) state=Pipeline(device,t,2);
            return;
        }
        auto pipeline=Pipeline(device,t,extended ? 1 : 0);
        std::fprintf(stderr,"SOTC_CURVE seq=%u target=%d extended=%d ready=%d\n",
                     seq,t,int(extended),int(pipeline!=nil));
        if (!pipeline || pipeline.maxTotalThreadsPerThreadgroup<Lanes) {
            std::fprintf(stderr,"SOTC_IDOL skipped seq=%u target=%d reason=source_or_pipeline\n",seq,t);
            return;
        }
        id<MTLBuffer> rows=[device newBufferWithLength:SotcIdolBounds::Bytes options:MTLResourceStorageModeShared];
        if (!rows || !rows.contents) {
            if (extended) state=Pipeline(device,t,2);
            std::fprintf(stderr,"SOTC_IDOL skipped seq=%u target=%d reason=allocation\n",seq,t);
            return;
        }
        std::memset(rows.contents,0,SotcIdolBounds::Bytes);
        data=rows;
        state=pipeline;
        // The block owns the buffer until completion. Never wait, replay or
        // access the live guest bindings on the completion thread.
        [cmd addCompletedHandler:^(id<MTLCommandBuffer> completed) {
            const auto us=std::chrono::duration_cast<std::chrono::microseconds>(
                std::chrono::system_clock::now().time_since_epoch()).count();
            if (completed.status!=MTLCommandBufferStatusCompleted) {
                std::fprintf(stderr,"SOTC_IDOL skipped seq=%u target=%d reason=command\n",seq,t);
                return;
            }
            const auto s=Review(static_cast<const Row*>(rows.contents));
            SotcIdolBounds::Report(static_cast<const Row*>(rows.contents),seq,t);
            std::fprintf(stderr,"SOTC_IDOL sample seq=%u target=%d wall_us=%lld valid=%u entered=%u atomic=%u "
                "total_max=%u request_max=%u base=%u limit=%u prior_min=%u prior_max=%u bound_max=%u "
                "loop_max=%u iterations=%llu mismatch=%u wrap=%u past_limit=%u mixed=%u\n",
                seq,t,(long long)us,s.valid,s.entered,s.atomic,s.total_max,s.request_max,s.base,s.limit,
                s.prior_min,s.prior_max,s.bound_max,s.loop_max,(unsigned long long)s.iterations,
                s.mismatch,s.wrap,s.past_limit,s.mixed);
        }];
    }
};
} // namespace SotcIdol
