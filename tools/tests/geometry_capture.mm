// CPU test doubles for marked Metal copies. No native device or guest data.
#import <Metal/Metal.h>
#include <array>
#include <atomic>
#include <cassert>
#include <string>
#include <unordered_map>
#include <vector>
#include "gpu_geometry_mark.h"

@interface Memory : NSObject
@property(nonatomic,strong) NSMutableData* data;
@end
@implementation Memory
- (void*)contents {return self.data.mutableBytes;}
- (NSUInteger)length {return self.data.length;}
@end

@interface Device : NSObject
@property(nonatomic,copy) MTLCommandBufferHandler handler;
@property(nonatomic) MTLCommandBufferStatus status;
@end
@implementation Device
- (id<MTLBuffer>)newBufferWithLength:(NSUInteger)n options:(MTLResourceOptions)options {
    Memory* b=[Memory new];
    b.data=[NSMutableData dataWithLength:n];
    return (id<MTLBuffer>)b;
}
- (void)copyFromBuffer:(id<MTLBuffer>)src sourceOffset:(NSUInteger)offset
              toBuffer:(id<MTLBuffer>)dst destinationOffset:(NSUInteger)at size:(NSUInteger)n {
    assert(offset+n<=src.length && at+n<=dst.length);
    memcpy((char*)dst.contents+at,(char*)src.contents+offset,n);
}
- (void)addCompletedHandler:(MTLCommandBufferHandler)handler {self.handler=handler;}
@end

namespace MetalFrame {
struct Bound {id<MTLBuffer> buffer; uint64_t offset,size;};
}
namespace Metal {
struct ShaderBinding {enum class Kind {Buffer};Kind kind{}; unsigned set{},binding{},count{1};};
}
namespace SotcScatterGuard {
struct ValidatedInputs {
    bool valid=true;
    unsigned active=1,index_offset=4;
    id<MTLBuffer> snapshot;
    std::array<unsigned,2> slots{10,13},stride{8,12},adjust{0,4};
    std::array<MetalFrame::Bound,2> outputs;
};
static std::atomic<int> saved;
static dispatch_semaphore_t done=dispatch_semaphore_create(0);
bool Save(const std::string& path,const void* bytes,uint64_t size) {
    using namespace SotcGeometry;
    const auto* p=(const unsigned char*)bytes;
    const bool producer=path.find("-P-")!=std::string::npos;
    assert(size==Positions+Attributes+(producer?4:Indices+20));
    assert(p[0]==42 && p[Positions]==7 && p[Positions+Attributes]==9);
    if(!producer) assert(p[Positions+Attributes+Indices]==3);
    ++saved;
    dispatch_semaphore_signal(done);
    return true;
}
}
#include "gpu_geometry_mark_metal.h"

struct Stage { std::vector<Metal::ShaderBinding> bindings; };
struct Render { Stage* vs; };
struct Graphics { Render* render; };
struct Binding { std::vector<MetalFrame::Bound> elements; };
struct State {
    id<MTLCommandBuffer> cmd;
    Graphics* graphics;
    std::unordered_map<unsigned,Binding> graphics_bindings;
};

int main() {
    @autoreleasepool {
        using namespace SotcGeometry;
        using namespace SotcScatterGuard;
        setenv("BB_CAPTURE_DIR","/test",1);
        Device* fake=[Device new];
        auto device=(id<MTLDevice>)fake;
        auto make=[&](NSUInteger size,int offset,char value){
            auto b=[device newBufferWithLength:size options:MTLResourceStorageModeShared];
            ((char*)b.contents)[offset]=value;
            return b;
        };
        Stage vs{{{.binding=2},{.binding=3}}};
        Render render{&vs};
        Graphics graphics{&render};
        State state{(id<MTLCommandBuffer>)fake,&graphics,{}};
        ValidatedInputs v;
        v.outputs[0]={make(Attributes,0,7),0,Attributes};
        v.outputs[1]={make(Positions+8,8,42),4,Positions+4};
        v.snapshot=make(Indices+4,4,9);
        auto args=make(24,4,3);
        auto blit=[&]{return (id<MTLBlitCommandEncoder>)fake;};
        Tag tag{1,true,false,{11,4,2},{12,0,3},{13,0,1}};
        Playback playback(tag);
        v.valid=false;
        assert(!Producer(state,device,blit,v));
        v.valid=true;
        assert(Producer(state,device,blit,v));
        assert(saved==0);
        fake.status=MTLCommandBufferStatusError;
        fake.handler(state.cmd);
        assert(saved==0 && inflight==0);
        auto finish=[&](int expected){
            fake.status=MTLCommandBufferStatusCompleted;
            fake.handler(state.cmd);
            fake.handler=nil;
            assert(!dispatch_semaphore_wait(done,dispatch_time(DISPATCH_TIME_NOW,5*NSEC_PER_SEC)));
            assert(saved==expected);
        };
        assert(Producer(state,device,blit,v));
        finish(1);
        tag.compute=false;
        auto draw=[&](U at){return Consumer(state,device,blit,v.snapshot,4,args,at);};
        assert(!draw(4));
        state.graphics_bindings[2].elements.push_back(v.outputs[1]);
        state.graphics_bindings[3].elements.push_back(v.outputs[0]);
        assert(!draw(8) && !draw(UINT64_MAX));
        assert(draw(4));
        finish(2);
        issued=12;
        assert(!draw(4));
    }
}
