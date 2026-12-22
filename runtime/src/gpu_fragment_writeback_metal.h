#pragma once
// Opt-in exact-entry/output-slot propagation. Complete GPU work before touching
// shared backing; the host checks the original mapping generation under its lock.
// No guessed dirty mask, index repair, partial writeback, or lifetime extension.
#include "gpu_producer_bundle_metal.h"
#include "fragment_writeback_api.h"
#include <chrono>

namespace SotcFragmentWriteback {
using U64=std::uint64_t;
using Transfer=int(*)(const SotcFragmentTransfer*,unsigned,unsigned);
[[noreturn]] inline void Stop(const char* reason) {
    std::fprintf(stderr,"STOP_GPU_FRAGMENT_WRITEBACK: reason=%s; no unchecked propagation; exit=23\n",reason);
    std::fflush(stderr);std::_Exit(23);
}
struct Config {std::string entry;std::vector<unsigned> slots;unsigned counter=64;U64 minimum{};bool capture{};};
inline const std::vector<Config>& Settings() {
    static const std::vector<Config> settings=[] {
        std::vector<Config> result;const char* value=std::getenv("SOTC_FRAGMENT_WRITEBACK");
        if(!value||!*value)return result;
        if(!SotcFragment::Enabled())Stop("provenance_disabled");
        auto number=[](const std::string& text)->U64 {
            if(text.empty()||text.find_first_not_of("0123456789")!=std::string::npos)Stop("invalid_number");
            errno=0;char* end=nullptr;const auto n=std::strtoull(text.c_str(),&end,10);
            if(errno||!end||*end)Stop("invalid_number");return n;
        };
        const std::string text(value);size_t start=0;
        do {
            const auto end=text.find(';',start);
            const auto record=text.substr(start,end==std::string::npos?end:end-start);
            if(record.empty()||result.size()==5)Stop("selection_limit");
            std::vector<std::string> fields;size_t at=0;
            do {
                const auto next=record.find(',',at);
                fields.push_back(record.substr(at,next==std::string::npos?next:next-at));
                if(next==std::string::npos)break;at=next+1;
            } while(fields.size()<5);
            if(fields.size()!=3&&fields.size()!=4)Stop("invalid_selection");
            Config c;c.entry=fields[0];
            if(c.entry.empty()||c.entry.size()>200||c.entry.find_first_not_of("abcdefghijklmnopqrstuvwxyzABCDEFGHIJKLMNOPQRSTUVWXYZ0123456789_")!=std::string::npos)Stop("invalid_entry");
            for(const auto& prior:result)if(prior.entry==c.entry)Stop("duplicate_entry");
            const U64 minimum=number(fields[2]),counter=fields.size()==4?number(fields[3]):64;
            if(!minimum||minimum>(8ull<<20)||(fields.size()==4&&counter>63))Stop("invalid_limits");
            size_t slot_start=0;
            do {
                const auto next=fields[1].find('+',slot_start);
                const U64 slot=number(fields[1].substr(slot_start,next==std::string::npos?next:next-slot_start));
                if(slot>63||slot==counter||c.slots.size()==2)Stop("invalid_outputs");
                for(auto prior:c.slots)if(prior==slot)Stop("duplicate_output");
                c.slots.push_back(unsigned(slot));
                if(next==std::string::npos)break;slot_start=next+1;
            } while(true);
            c.minimum=minimum;c.counter=unsigned(counter);result.push_back(c);
            if(end==std::string::npos)break;start=end+1;
        } while(true);
        const char* captures=std::getenv("SOTC_WRITEBACK_CAPTURE_ENTRIES");
        if(captures&&*captures) {
            const char* dir=std::getenv("SOTC_SCATTER_GUARD_DIR");
            if(!dir||dir[0]!='/')Stop("capture_directory");
            const std::string list(captures);size_t at=0;unsigned count=0;
            do {
                const auto end=list.find('|',at);
                const auto name=list.substr(at,end==std::string::npos?end:end-at);
                auto it=std::find_if(result.begin(),result.end(),[&](const Config& c){return c.entry==name;});
                if(it==result.end()||it->capture||++count>2)Stop("capture_selection");
                it->capture=true;
                if(end==std::string::npos)break;at=end+1;
            } while(true);
        }
        return result;
    }();return settings;
}
template<class Owned,class Commit> void Complete(Owned& o,Commit commit) {
    id<MTLCommandBuffer> command=o.cmd;
    dispatch_semaphore_t done=dispatch_semaphore_create(0);
    [command addCompletedHandler:^(id<MTLCommandBuffer>){dispatch_semaphore_signal(done);}];
    commit();
    if(dispatch_semaphore_wait(done,dispatch_time(DISPATCH_TIME_NOW,120ll*NSEC_PER_SEC)))Stop("gpu_timeout");
    if(command.status!=MTLCommandBufferStatusCompleted)Stop("gpu_command_failed");
}
inline std::atomic<U64> sequence{};
inline std::array<std::atomic<U64>,5> capture_counts{};
inline bool CaptureOrdinal(U64 n){return n==1||n==2||n==64||n==256;}
using Clock=std::chrono::steady_clock;
inline double Milliseconds(Clock::time_point start) {
    return std::chrono::duration<double,std::milli>(Clock::now()-start).count();
}
class Scope {
    struct Output {
        MetalFrame::Bound* target{};
        MetalFrame::Bound original{};
        id<MTLBuffer> temporary=nil;
        SotcFragment::Copy origin;
        SotcFragmentTransfer transfer{};
        unsigned slot{};
    };
    std::vector<Output> outputs;
    Transfer transfer{};
    U64 seq{},capture_ordinal{};
    bool capture{};
    double refresh_wait_ms{},refresh_copy_ms{},capture_ms{};
    std::string capture_base,active_metadata,source_metadata;
    struct Input {MetalFrame::Bound* target{};MetalFrame::Bound original{};U64 offset{},adjust{},stride{};unsigned slot{};bool original_binding{};};
    std::vector<Input> inputs;
    id<MTLBuffer> input_snapshot=nil;
    struct ConstantAudit {size_t input;U64 offset;};
    std::vector<ConstantAudit> constant_audits;
    id<MTLBuffer> constants_after=nil;
    id<MTLCommandBuffer> input_command=nil;bool sources_bound{};
    void RestoreInputs(){for(auto& in:inputs)if(in.target){*in.target=in.original;in.target=nullptr;}}
    void SaveOutputs(const char* phase) {
        if(!capture)return;
        const auto start=Clock::now();
        for(const auto& out:outputs) {
            const auto path=capture_base+"-slot"+std::to_string(out.slot)+"-"+phase+".bin";
            if(!SotcScatterGuard::Save(path,out.temporary.contents,out.transfer.size))Stop("capture_write");
        }
        capture_ms+=Milliseconds(start);
    }
    std::string entry;unsigned counter_slot=64;
    std::array<SotcFragmentTransfer,2> Records() const {
        std::array<SotcFragmentTransfer,2> records{};
        for(size_t i=0;i<outputs.size();++i)records[i]=outputs[i].transfer;
        return records;
    }
public:
    const std::string& TracePath() const {
        static const std::string empty;
        return capture && sources_bound && !outputs.empty() ? capture_base : empty;
    }
    Scope(const Scope&)=delete;Scope& operator=(const Scope&)=delete;
    ~Scope(){RestoreInputs();for(auto& out:outputs)if(out.target)*out.target=out.original;}
    template<class Owned,class Commit>
    Scope(Owned& o,id<MTLDevice> device,Commit commit) {
        const auto& settings=Settings();
        if(settings.empty()||!o.compute_pipeline||!o.compute_pipeline->shader)return;
        const Config* config=nullptr;
        for(const auto& c:settings)if(o.compute_pipeline->shader->entry==c.entry){config=&c;break;}
        if(!config)return;const auto& c=*config;
        const auto find=[&](unsigned slot)->MetalFrame::Bound* {
            MetalFrame::Bound* found=nullptr;
            for(const auto& b:o.compute_pipeline->shader->bindings) {
                if(b.kind!=Metal::ShaderBinding::Kind::Buffer||b.msl_index!=slot)continue;
                auto it=o.compute_bindings.find((b.set<<16)|b.binding);
                if(found||b.count!=1||it==o.compute_bindings.end()||it->second.elements.size()!=1)Stop("ambiguous_binding");
                found=&it->second.elements[0];
            }
            return found;
        };
        // Plan every output before rebinding any of them.
        for(unsigned slot:c.slots) {
            MetalFrame::Bound* selected=find(slot);
            if(!selected||!selected->buffer)Stop("missing_output");
            if(selected->size<c.minimum)continue;
            if(selected->offset>selected->buffer.length||selected->size>selected->buffer.length-selected->offset)Stop("output_extent");
            const auto match=SotcFragment::Get().Find(reinterpret_cast<uintptr_t>((__bridge void*)selected->buffer),selected->offset,selected->size);
            if(!match.found)continue; // Direct pool binding: retain original storage.
            const auto& copy=match.copy;
            if(!match.complete||!copy.written||copy.gpu_copy||!copy.mapping.complete||
               copy.generation_before!=copy.generation_after||(copy.generation_after&1)||
               selected->size>(8ull<<20)||copy.metal_base>UINT64_MAX-copy.offset)Stop("unverified_fallback");
            const U64 base=copy.metal_base+copy.offset;
            if(selected->offset<base||selected->offset-base>UINT64_MAX-copy.guest)Stop("guest_overflow");
            const U64 guest=copy.guest+selected->offset-base,bytes=selected->size;
            if(!bytes||bytes>UINT64_MAX-guest)Stop("guest_extent");
            for(const auto& [key,binding]:o.compute_bindings)for(const auto& b:binding.elements) {
                (void)key;
                if(&b!=selected&&b.buffer==selected->buffer&&SotcFragment::Overlap(b.offset,b.size,selected->offset,bytes))Stop("overlapping_binding");
            }
            Output out;out.target=selected;out.original=*selected;out.origin=copy;out.slot=slot;
            out.temporary=[device newBufferWithLength:bytes options:MTLResourceStorageModeShared];
            if(!out.temporary)Stop("temporary_allocation");
            out.transfer={uintptr_t(guest),out.temporary.contents,bytes,copy.generation_after};
            outputs.push_back(out);
        }
        if(outputs.empty())return;
        if(c.counter!=64) {
            const auto* counter=find(c.counter);
            if(!counter||!counter->buffer||!counter->size||counter->offset>counter->buffer.length||counter->size>counter->buffer.length-counter->offset)Stop("counter_extent");
            const auto counter_copy=SotcFragment::Get().Find(reinterpret_cast<uintptr_t>((__bridge void*)counter->buffer),counter->offset,counter->size);
            if(counter_copy.found)Stop("counter_fallback_requires_joint_publication");
        }
        entry=c.entry;counter_slot=c.counter;
        transfer=reinterpret_cast<Transfer>(dlsym(RTLD_DEFAULT,"sotc_fragment_transfer_batch_v2"));
        if(!transfer)Stop("host_batch_transfer_missing");
        seq=++sequence;
        if(c.capture) {
            capture_ordinal=++capture_counts[size_t(config-settings.data())];
            capture=CaptureOrdinal(capture_ordinal);
            if(capture)capture_base=std::string(std::getenv("SOTC_SCATTER_GUARD_DIR"))+"/writeback-"+std::to_string(seq);
        }
        auto start=Clock::now();Complete(o,commit);refresh_wait_ms=Milliseconds(start);
        const auto records=Records();start=Clock::now();
        if(!transfer(records.data(),unsigned(outputs.size()),0))Stop("group_changed_before_dispatch");
        refresh_copy_ms=Milliseconds(start);
        SaveOutputs("before");
        for(auto& out:outputs) {
            out.target->buffer=out.temporary;out.target->offset=0;out.target->size=out.transfer.size;
            const U64 native=reinterpret_cast<uintptr_t>((__bridge void*)out.temporary);
            SotcFragment::Get().Register(native,native,0);
            auto association=out.origin;association.backend=native;association.offset=0;
            association.guest=out.transfer.address;association.bytes=out.transfer.size;
            association.head_bytes=static_cast<unsigned>(std::min<U64>(association.bytes,association.head.size()));
            std::memcpy(association.head.data(),out.temporary.contents,association.head_bytes);
            SotcFragment::Get().Add(association);
        }
    }
    void ObserveGuard(const SotcScatterGuard::Scope& guard) {
        if(!capture)return;
        const char* enabled=std::getenv("SOTC_WRITEBACK_ACTIVE");
        if(!enabled||std::strcmp(enabled,"1"))return;
        const auto start=Clock::now();const auto& v=guard.Inputs();
        if(!v.valid||v.entry!=entry||!v.snapshot||!v.snapshot.contents||v.active>(8ull<<20)/4||
           !SotcScatterProbe::ValidSpan(v.index_offset,v.active*4,v.snapshot.length))Stop("active_input_unavailable");
        if(!active_metadata.empty())Stop("duplicate_active_capture");
        // Explicitly join this guard's outputs to this scope's temporary bindings.
        // A neighboring dispatch or another buffer cannot supply the active set.
        std::ostringstream m;m<<"{\"guard_sequence\":"<<v.sequence<<",\"count\":"<<v.count
            <<",\"threads\":"<<v.threads<<",\"active\":"<<v.active<<",\"outputs\":[";
        bool first=true;
        for(const auto& out:outputs) {
            unsigned role=2;
            for(unsigned i=0;i<2;++i)if(v.slots[i]==out.slot)role=i;
            if(role==2||v.outputs[role].buffer!=out.temporary||v.outputs[role].offset!=0||
               v.outputs[role].size!=out.transfer.size||v.adjust[role]>out.transfer.size)Stop("active_output_mismatch");
            if(!first)m<<',';first=false;
            m<<"{\"slot\":"<<out.slot<<",\"adjust\":"<<v.adjust[role]<<",\"stride\":"<<v.stride[role]<<'}';
        }
        m<<"]}";
        const auto* data=static_cast<const unsigned char*>(v.snapshot.contents)+v.index_offset;
        if(!SotcScatterGuard::Save(capture_base+"-indices.bin",data,v.active*4))Stop("active_capture_write");
        active_metadata=m.str();capture_ms+=Milliseconds(start);
    }
    template<class Owned,class BeginBlit>
    void PrepareSources(Owned& o,id<MTLDevice> device,BeginBlit begin) {
        const char* env=std::getenv("SOTC_SURFACE_INPUTS");
        if(!capture||!env||!*env)return;
        if(!inputs.empty())Stop("source_duplicate_prepare");
        const auto start=Clock::now();
        const SotcScatterProbe::Config* selection=nullptr;
        for(const auto& c:SotcScatterGuard::Configs())if(c.entry==entry)selection=&c;
        if(!selection)Stop("source_guard_missing");
        int original_slot=-1;
        if(const char* value=std::getenv("SOTC_SURFACE_ORIGINAL_CONSTANT_SLOT")) {
            const std::string word(value);
            if(word.empty()||word.size()>2||word.find_first_not_of("0123456789")!=std::string::npos)Stop("original_constant_setting");
            original_slot=int(std::strtoul(value,nullptr,10));
            if(original_slot>63)Stop("original_constant_setting");
        }
        bool original_found=false;
        std::string config(env);size_t pos=0;U64 total=0;
        std::ostringstream meta;meta<<'[';
        do {
            const auto end=config.find(';',pos);const auto record=config.substr(pos,end==std::string::npos?end:end-pos);
            std::array<unsigned,3> fields{};size_t at=0;
            for(unsigned i=0;i<3;++i) {
                const auto next=record.find(':',at);const auto word=record.substr(at,next==std::string::npos?next:next-at);
                if(word.empty()||word.size()>3||word.find_first_not_of("0123456789")!=std::string::npos||
                   (i<2&&next==std::string::npos)||(i==2&&next!=std::string::npos))Stop("source_layout");
                fields[i]=unsigned(std::strtoul(word.c_str(),nullptr,10));at=next+1;
            }
            const auto slot=fields[0],adjust_at=fields[1],stride=fields[2];
            if(inputs.size()==5||slot>63||adjust_at>256||(stride!=0&&stride!=12))Stop("source_layout");
            for(const auto& in:inputs)if(in.slot==slot)Stop("source_duplicate");
            const bool original_binding=int(slot)==original_slot;
            if(original_binding&&stride)Stop("original_constant_stride");
            original_found|=original_binding;
            for(unsigned output_slot:selection->output_slot)if(slot==output_slot)Stop("source_writable_role");
            MetalFrame::Bound* bound=nullptr;SotcBindingAudit::Record audit;
            for(const auto& b:o.compute_pipeline->shader->bindings)if(b.kind==Metal::ShaderBinding::Kind::Buffer&&b.msl_index==slot) {
                auto it=o.compute_bindings.find((b.set<<16)|b.binding);
                if(bound||b.count!=1||it==o.compute_bindings.end()||it->second.elements.size()!=1)Stop("source_binding");
                bound=&it->second.elements[0];
                if(b.set==0)audit=SotcBindingAudit::Find(b.binding,reinterpret_cast<uintptr_t>((__bridge void*)bound->buffer),bound->offset,bound->size);
            }
            if(!bound||!bound->buffer||!bound->size||bound->size>(stride?(8ull<<20):65536)||
               !SotcScatterProbe::ValidSpan(bound->offset,bound->size,bound->buffer.length))Stop("source_extent");
            const U64 adjust=adjust_at==256?0:o.push[adjust_at];
            if(adjust%4||adjust>bound->size)Stop("source_adjust");
            for(const auto& output:outputs)if(bound==output.target||
                (bound->buffer==output.original.buffer&&SotcFragment::Overlap(bound->offset,bound->size,output.original.offset,output.original.size)))Stop("source_output_alias");
            const U64 native=reinterpret_cast<uintptr_t>((__bridge void*)bound->buffer);
            const auto origin=SotcFragment::Get().Find(native,bound->offset,bound->size);
            if(!inputs.empty())meta<<',';
            meta<<"{\"slot\":"<<slot<<",\"bytes\":"<<bound->size<<",\"snapshot_offset\":"<<total
                <<",\"adjust\":"<<adjust<<",\"stride\":"<<stride<<",\"metal\":"<<native<<",\"metal_offset\":"<<bound->offset
                <<",\"dispatch_binding\":"<<SotcProducerBundle::Quote(original_binding?"original":"snapshot")
                <<",\"binding_audit\":";SotcBindingAudit::Json(meta,audit);
            meta<<",\"fallback_observed\":"<<(origin.found?"true":"false");
            if(origin.found){const auto& c=origin.copy;meta<<",\"copy_guest\":"<<c.guest<<",\"copy_bytes\":"<<c.bytes
                <<",\"copy_metal_offset\":"<<c.metal_base+c.offset<<",\"full_span\":"<<(origin.complete?"true":"false")
                <<",\"generation_before\":"<<c.generation_before<<",\"generation_after\":"<<c.generation_after
                <<",\"gpu_ordered_copy\":"<<(c.gpu_copy?"true":"false");}
            meta<<'}';inputs.push_back({bound,*bound,total,adjust,stride,slot,original_binding});
            total=(total+bound->size+255)&~U64(255);if(total>(32ull<<20))Stop("source_budget");
            if(end==std::string::npos)break;pos=end+1;
        } while(true);
        if(original_slot>=0&&!original_found)Stop("original_constant_missing");
        input_snapshot=[device newBufferWithLength:total options:MTLResourceStorageModeShared];
        if(!input_snapshot)Stop("source_allocation");
        const char* audit=std::getenv("SOTC_SURFACE_CONSTANT_AUDIT");
        if(audit&&std::strcmp(audit,"0")&&std::strcmp(audit,"1"))Stop("constant_audit_setting");
        if(original_found&&(!audit||std::strcmp(audit,"1")))Stop("original_constant_audit_required");
        if(audit&&!std::strcmp(audit,"1")) {
            U64 bytes=0;
            for(size_t i=0;i<inputs.size();++i)if(!inputs[i].stride) {
                constant_audits.push_back({i,bytes});
                bytes=(bytes+inputs[i].original.size+255)&~U64(255);
            }
            if(!bytes||bytes>5*65536)Stop("constant_audit_budget");
            constants_after=[device newBufferWithLength:bytes options:MTLResourceStorageModeShared];
            if(!constants_after)Stop("constant_audit_allocation");
        }
        input_command=o.cmd;auto blit=begin();for(const auto& in:inputs)[blit copyFromBuffer:in.original.buffer sourceOffset:in.original.offset toBuffer:input_snapshot destinationOffset:in.offset size:in.original.size];
        meta<<']';source_metadata=meta.str();capture_ms+=Milliseconds(start);
        // The immediately following guard submits these blits with its index copy.
        // Do not insert a separate commit after the guard has leased its snapshot.
    }
    template<class Owned>
    void CaptureSources(Owned& o,const SotcScatterGuard::Scope& guard) {
        if(!input_snapshot)return;
        const auto start=Clock::now();const auto& v=guard.Inputs();
        if(active_metadata.empty()||!v.valid||v.entry!=entry)Stop("source_active_link_missing");
        if(input_command.status!=MTLCommandBufferStatusCompleted)Stop("source_copy_incomplete");
        U64 invalid=0;
        for(const auto& in:inputs)if(in.stride)for(U64 i=0;i<v.active;++i){
            uint32_t index;std::memcpy(&index,static_cast<const unsigned char*>(v.snapshot.contents)+v.index_offset+i*4,4);
            if(index>=(in.original.size-in.adjust)/in.stride)++invalid;
        }
        bool all_frozen=true;for(const auto& in:inputs)all_frozen&=!in.original_binding;
        std::ostringstream meta;meta<<"{\"schema\":2,\"sequence\":"<<seq<<",\"entry\":"<<SotcProducerBundle::Quote(entry)
            <<",\"guard_sequence\":"<<v.sequence<<",\"active\":"<<v.active<<",\"inputs\":"<<source_metadata
            <<",\"invalid_active_references\":"<<invalid<<",\"dispatch_inputs_validated\":"<<(invalid?"false":"true")
            <<",\"rebound_for_dispatch\":"<<(!invalid&&all_frozen?"true":"false")
            <<",\"constant_audit_requested\":"<<(constants_after?"true":"false")
            <<",\"mapping_scope\":\"earlier binding/copy observations, not atomic lifetime proof\"}";
        const auto json=meta.str();
        if(!SotcScatterGuard::Save(capture_base+"-inputs.bin",input_snapshot.contents,input_snapshot.length)||
           !SotcScatterGuard::Save(capture_base+"-push.bin",o.push.data(),o.push.size())||
           !SotcScatterGuard::Save(capture_base+"-inputs.json",json.data(),json.size()))Stop("source_capture_write");
        if(invalid)Stop("source_active_index_out_of_range");
        for(auto& in:inputs)if(!in.original_binding){in.target->buffer=input_snapshot;in.target->offset=in.offset;in.target->size=in.original.size;}
        sources_bound=true;
        capture_ms+=Milliseconds(start);
    }
    template<class Owned,class BeginBlit,class Commit>
    void Finish(Owned& o,BeginBlit begin,Commit commit) {
        if(outputs.empty())return;
        const char* active=std::getenv("SOTC_WRITEBACK_ACTIVE");
        if(capture&&active&&!std::strcmp(active,"1")&&active_metadata.empty())Stop("active_capture_missing");
        const char* sources=std::getenv("SOTC_SURFACE_INPUTS");
        if(capture&&sources&&*sources&&!sources_bound)Stop("source_capture_missing");
        auto start=Clock::now();
        auto blit=begin();
        for(const auto& out:outputs)
            [blit copyFromBuffer:out.temporary sourceOffset:0 toBuffer:out.original.buffer destinationOffset:out.original.offset size:out.transfer.size];
        // Observe original constant bindings after dispatch, before the existing
        // completion wait. The selected constant may consume its original binding.
        // No additional submit may retire the guard's cached-index lease early.
        for(const auto& audit:constant_audits) {
            const auto& in=inputs[audit.input];
            [blit copyFromBuffer:in.original.buffer sourceOffset:in.original.offset toBuffer:constants_after destinationOffset:audit.offset size:in.original.size];
        }
        Complete(o,commit);
        const double finish_wait_ms=Milliseconds(start);
        const auto records=Records();start=Clock::now();
        if(!transfer(records.data(),unsigned(outputs.size()),1))Stop("group_changed_before_publish");
        const double publish_ms=Milliseconds(start);
        SaveOutputs("after");
        if(constants_after) {
            start=Clock::now();std::ostringstream m;
            bool all_frozen=true;for(const auto& a:constant_audits)all_frozen&=!inputs[a.input].original_binding;
            m<<"{\"schema\":2,\"sequence\":"<<seq<<",\"entry\":"<<SotcProducerBundle::Quote(entry)
             <<",\"completed\":true,\"consumed_frozen_snapshot\":"<<(all_frozen?"true":"false")<<",\"constants\":[";
            bool first=true;
            for(const auto& audit:constant_audits) {
                const auto& in=inputs[audit.input];
                const auto* before=static_cast<const unsigned char*>(input_snapshot.contents)+in.offset;
                const auto* after=static_cast<const unsigned char*>(constants_after.contents)+audit.offset;
                U64 changed=0;for(U64 i=0;i<in.original.size;++i)changed+=before[i]!=after[i];
                if(!first)m<<',';first=false;
                m<<"{\"slot\":"<<in.slot<<",\"bytes\":"<<in.original.size
                 <<",\"before_offset\":"<<in.offset<<",\"after_offset\":"<<audit.offset
                 <<",\"consumed_source\":"<<SotcProducerBundle::Quote(in.original_binding?"original":"snapshot")
                 <<",\"changed_bytes\":"<<changed<<'}';
            }
            m<<"],\"limits\":\"Original binding at ordered preflight and post-dispatch copy; no writer identity, atomic CPU snapshot or downstream draw proof\"}";
            const auto json=m.str();
            if(!SotcScatterGuard::Save(capture_base+"-constants-after.bin",constants_after.contents,constants_after.length)||
               !SotcScatterGuard::Save(capture_base+"-constants.json",json.data(),json.size()))Stop("constant_audit_write");
            capture_ms+=Milliseconds(start);
        }
        if(capture) {
            start=Clock::now();
            std::ostringstream m;
            m<<"{\"schema\":1,\"sequence\":"<<seq<<",\"entry\":"<<SotcProducerBundle::Quote(entry)
             <<",\"capture_ordinal\":"<<capture_ordinal<<",\"completed\":true,\"backing_published\":true,"
             <<"\"active_elements_known\":"<<(active_metadata.empty()?"false":"true")
             <<",\"active_inputs\":"<<(active_metadata.empty()?"null":active_metadata)
             <<",\"downstream_draw_observed\":false,\"outputs\":[";
            bool first=true;
            for(const auto& out:outputs) {
                if(!first)m<<',';first=false;
                const auto* staging=static_cast<const unsigned char*>(out.original.buffer.contents);
                const bool equal=staging&&std::memcmp(staging+out.original.offset,out.temporary.contents,out.transfer.size)==0;
                m<<"{\"slot\":"<<out.slot<<",\"bytes\":"<<out.transfer.size<<",\"guest\":"<<out.transfer.address
                 <<",\"generation\":"<<out.transfer.generation<<",\"staging_equal\":"<<(equal?"true":"false")<<'}';
            }
            m<<"]}";const auto json=m.str();
            if(!SotcScatterGuard::Save(capture_base+".json",json.data(),json.size()))Stop("capture_metadata");
            capture_ms+=Milliseconds(start);
        }
        if(seq<=32||seq%128==0||capture)std::fprintf(stderr,
            "Fragment writeback timing: sequence=%llu entry=%s refresh_wait_ms=%.3f refresh_copy_ms=%.3f finish_wait_ms=%.3f publish_ms=%.3f capture_ms=%.3f captured=%u; CPU wall intervals, queued work included\n",
            (unsigned long long)seq,entry.c_str(),refresh_wait_ms,refresh_copy_ms,finish_wait_ms,publish_ms,capture_ms,unsigned(capture));
        U64 bytes=0;for(const auto& out:outputs)bytes+=out.transfer.size;
        if(seq<=32||seq%128==0)std::fprintf(stderr,"Fragment writeback group: sequence=%llu entry=%s outputs=%zu slots=%u,%u counter_slot=%u bytes=%llu completed=1 backing_published=1 staging_updated=1 counter_binding_unchanged=1\n",
            (unsigned long long)seq,entry.c_str(),outputs.size(),outputs[0].slot,outputs.size()>1?outputs[1].slot:64,counter_slot,(unsigned long long)bytes);
        for(auto& out:outputs) {
            SotcFragment::Get().Remove(reinterpret_cast<uintptr_t>((__bridge void*)out.temporary));
            *out.target=out.original;out.target=nullptr;
        }
        RestoreInputs();inputs.clear();input_snapshot=nil;
        constant_audits.clear();constants_after=nil;
        outputs.clear();
    }
};
} // namespace SotcFragmentWriteback
