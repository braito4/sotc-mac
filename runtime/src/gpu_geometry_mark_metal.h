#pragma once
#include "gpu_geometry_mark.h"
#include <dispatch/dispatch.h>

namespace SotcGeometry {
inline std::atomic<unsigned> issued{},inflight{};
inline bool Fits(id<MTLBuffer> buffer,U offset,U bytes) {
    return buffer && !(offset%4) && offset<=buffer.length && bytes<=buffer.length-offset;
}
inline bool Fits(const MetalFrame::Bound& b,U adjust,U bytes) {
    return adjust<=b.size && bytes<=b.size-adjust && b.offset<=UINT64_MAX-adjust &&
           Fits(b.buffer,b.offset+adjust,bytes);
}
// Compact fixed layout: position array, attributes, active index prefix (producer)
// or full index array and the 20-byte indexed draw command (consumer).
template<class O,class Blit>
bool Snapshot(O& o,id<MTLDevice> device,Blit begin,const MetalFrame::Bound& p,
              const MetalFrame::Bound& a,id<MTLBuffer> indices,U at,U bytes,
              id<MTLBuffer> args=nil,U arg_at=0) {
    const Tag tag=*current;
    const char* dir=std::getenv("BB_CAPTURE_DIR");
    if(!dir || !*dir || !bytes || bytes>Indices || bytes%4 ||
       !Fits(p,tag.pos.adjust,Positions) || !Fits(a,tag.attr.adjust,Attributes) ||
       !Fits(indices,at,bytes) || (!tag.compute && !Fits(args,arg_at,20))) return false;
    const auto id_num=++issued;
    if(id_num>12) return false;
    if(++inflight>4) {--inflight;return false;}
    const U total=Positions+Attributes+bytes+(tag.compute?0:20);
    id<MTLBuffer> dst=[device newBufferWithLength:total options:MTLResourceStorageModeShared];
    if(!dst) {--inflight;return false;}
    const std::string path=std::string(dir)+"/geometry-"+std::to_string(tag.stamp)+
        (tag.compute?"-P-":"-D-")+std::to_string(tag.pos.guest)+"-"+std::to_string(tag.attr.guest)+
        "-"+std::to_string(tag.idx.guest)+"-"+std::to_string(id_num)+".bin";
    auto blit=begin();
    if(!blit) {--inflight;return false;}
    [blit copyFromBuffer:p.buffer sourceOffset:p.offset+tag.pos.adjust toBuffer:dst destinationOffset:0 size:Positions];
    [blit copyFromBuffer:a.buffer sourceOffset:a.offset+tag.attr.adjust toBuffer:dst destinationOffset:Positions size:Attributes];
    [blit copyFromBuffer:indices sourceOffset:at toBuffer:dst destinationOffset:Positions+Attributes size:bytes];
    if(!tag.compute) [blit copyFromBuffer:args sourceOffset:arg_at toBuffer:dst destinationOffset:Positions+Attributes+bytes size:20];
    [o.cmd addCompletedHandler:^(id<MTLCommandBuffer> cb) {
        if(cb.status!=MTLCommandBufferStatusCompleted) {--inflight;return;}
        dispatch_async(dispatch_get_global_queue(QOS_CLASS_UTILITY,0), ^{
            const bool ok=dst.contents && SotcScatterGuard::Save(path,dst.contents,total);
            std::fprintf(stderr,"SOTC_GEOMETRY id=%u saved=%d bytes=%llu\n",id_num,int(ok),(unsigned long long)total);
            --inflight;
        });
    }];
    return true;
}
template<class O,class Blit>
bool Producer(O& o,id<MTLDevice> device,Blit begin,const SotcScatterGuard::ValidatedInputs& v) {
    if(!v.valid || v.active>Indices/4 || v.slots[0]!=10 || v.slots[1]!=13 ||
       v.stride[0]!=8 || v.stride[1]!=12 || v.adjust[0]!=current->attr.adjust ||
       v.adjust[1]!=current->pos.adjust) return false;
    return Snapshot(o,device,begin,v.outputs[1],v.outputs[0],v.snapshot,v.index_offset,v.active*4);
}
template<class O,class Blit>
bool Consumer(O& o,id<MTLDevice> device,Blit begin,id<MTLBuffer> indices,U at,
              id<MTLBuffer> args,U arg_at) {
    const auto* vs=o.graphics->render->vs;
    if(!vs) return false;
    auto find=[&](Span span)->const MetalFrame::Bound* {
        for(const auto& b:vs->bindings) {
            if(b.kind!=Metal::ShaderBinding::Kind::Buffer || b.set || b.binding!=span.binding || b.count!=1) continue;
            const auto it=o.graphics_bindings.find(b.binding);
            if(it!=o.graphics_bindings.end() && it->second.elements.size()==1)
                return &it->second.elements[0];
        }
        return nullptr;
    };
    const auto* p=find(current->pos);
    const auto* a=find(current->attr);
    return p && a && Snapshot(o,device,begin,*p,*a,indices,at,Indices,args,arg_at);
}
} // namespace SotcGeometry
