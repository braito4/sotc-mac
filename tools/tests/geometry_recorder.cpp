// CPU fixture. Execute the patched direct Metal command methods with a deferred
// scheduler and inspect the tag at the last boundary before native encoding.
#include "gpu_geometry_animation.h"
#include <cassert>
#include <functional>
#include <thread>
#include <vector>

using U = SotcGeometry::U;
using s32 = int;
namespace vk { using Buffer = U; using CommandBuffer = int; }
using VkPipeline = U;
static U AsPipeline(U v) { return v; }
static U AsBuffer(U v) { return v; }
constexpr int VK_PIPELINE_BIND_POINT_COMPUTE=1, VK_PIPELINE_BIND_POINT_GRAPHICS=2;
namespace Backend {
struct Crumb { U hash[2]; U args_slot{}; };
struct DrawCommand {
    U pipeline{}, args_buffer{}, count_buffer{}, count{}, instances{}, first{}, first_instance{};
    U args_offset{}, max_draws{1}, stride{20};
    bool indexed{true};
};
struct DispatchCommand {
    U pipeline{}, args_buffer{}, groups[3]{}, args_offset{}, crumb_args_buffer{}, crumb_args_offset{};
};
}
namespace Vulkan {
struct CommandRecorder {
    virtual void Draw(const Backend::DrawCommand&,const Backend::Crumb&) { assert(false); }
    virtual void Dispatch(const Backend::DispatchCommand&,const Backend::Crumb&) {}
};
static unsigned copies;
namespace Breadcrumbs { void CopyArgs(int,U,U,U) { ++copies; } }
}
namespace SotcBindingRoute {
int Take() { return 7; }
struct Scope { explicit Scope(int route) { assert(route==7); } };
}
namespace MetalFrame {
struct Owned {};
static U expected;
static unsigned draws,dispatches;
void BindPipeline(Owned&,int,U) {}
void Draw(Owned&,U,U,U,U) { assert(false); }
void DrawIndexed(Owned&,U,U,U,int,U) { assert(false); }
void Dispatch(Owned&,U,U,U) { assert(false); }
void Check(bool compute) {
    auto t=SotcGeometry::current;
    if (!expected) { assert(!t); return; }
    assert(t && t->compute==compute && t->stamp==expected);
    assert(t->attr.guest==2 && t->pos.guest==3 && t->idx.guest==1);
}
void DispatchIndirect(Owned&,U,U) { ++dispatches; Check(true); }
void DrawIndirect(Owned&,U,U,U,U,bool) { ++draws; Check(false); }
}
template<class F> void Encode(int,F callback) { MetalFrame::Owned o; callback(o); }
struct Scheduler {
    std::vector<std::function<void(int)>> items;
    template<class F> void RecordCrumb(const Backend::Crumb&,F f) { items.emplace_back(f); }
};
struct Recorder: Vulkan::CommandRecorder {
    Scheduler scheduler;
    #include "metal_commands.inc"
};
namespace SotcGeometry { void CheckFrame(); }
extern "C" void exercise_recorder(U stamp,U expected) {
    using namespace SotcGeometry;
    Recorder r;
    {
        Recording mark(stamp,true);
        Note(CS,1,1,1,Indices,0,false);
        Note(CS,9,9,2,Attributes,0,true);
        Note(CS,12,12,3,Positions,0,true);
        CheckFrame();
        r.Dispatch({.args_buffer=5},{{CS,0}});
    }
    {
        Recording mark(stamp,false);
        Note(VS,2,2,3,Positions,0,false);
        Note(VS,3,3,2,Attributes,0,false);
        Index(1,Indices,4);
        CheckFrame();
        r.Draw({.args_buffer=6},{{VS,PS}});
        r.Draw({.args_buffer=6},{{VS,0}});
    }
    assert(!pending.stamp && r.scheduler.items.size()==3);
    std::thread worker([&]{
        MetalFrame::expected=expected;
        r.scheduler.items[0](1);
        assert(!current);
        r.scheduler.items[1](1);
        assert(!current);
        MetalFrame::expected=0;
        r.scheduler.items[2](1);
    });
    worker.join();
    assert(MetalFrame::draws==2 && MetalFrame::dispatches==1 && Vulkan::copies==1);
    MetalFrame::draws=MetalFrame::dispatches=Vulkan::copies=0;
}
