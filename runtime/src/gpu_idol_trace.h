// SPDX-License-Identifier: GPL-2.0-or-later
#pragma once
#include <array>
#include <atomic>
#include <cstdint>
#include <cstdlib>
#include <mutex>
#include <string>
#include <string_view>

namespace SotcIdol {
inline constexpr std::array<std::string_view,4> Names{
    "compute_6f3a6841ab17f74c_6f3a6841ab17f74c", "compute_a892ac833446dc67_a892ac833446dc67",
    "compute_81e7bdbb05b64e1a_81e7bdbb05b64e1a", "compute_101121e6c397cce4_101121e6c397cce4"};
inline constexpr unsigned Lanes=256, Limit=512;
inline int Target(std::string_view name) {
    for (unsigned i=0;i<Names.size();++i) if (name==Names[i]) return int(i);
    return -1;
}
inline bool Enabled() {
    static const bool on=[] {
        const auto* flag=std::getenv("SOTC_IDOL_TRACE");
        return flag && std::string_view(flag)=="1";
    }();
    return on;
}
// A matching dispatch must address precisely the allocated 256 rows.
inline bool Fits(unsigned buffers,unsigned x,unsigned y,unsigned z,unsigned tx,unsigned ty,unsigned tz) {
    return buffers==7 && x==1 && y==1 && z==1 && tx==Lanes && ty==1 && tz==1;
}
// Indirect geometry uses the scatter guard's completed, immutable argument copy.
// The dispatch must still use that exact copy and its validated xyz layout.
inline unsigned Groups(bool same_snapshot,std::uint64_t threads) {
    return same_snapshot && threads && threads<=32768 && threads%64==0 ? unsigned(threads/64) : 0;
}
inline bool Recognized(int t,std::string_view src) {
    constexpr std::uint64_t layouts[]={0x0083dda3e282a7ebull,0x3505f755a6d0cd9aull,
                                       0x2dfb4088c881fc4cull,0xee709f49ea567fb6ull};
    if (t<0 || t>=4 || src.size()!=(t ? 7344u : 7724u)) return false;
    std::uint64_t hash=14695981039346656037ull;
    for (unsigned char c:src) hash=(hash^c)*1099511628211ull;
    return hash==layouts[t];
}
struct Row {
    std::uint32_t lane,entered,total,requested,base,limit,prior,start,bound,iterations,done,stamp;
};
static_assert(sizeof(Row)==48);
// No extra device counter reads. Observe the return value of the original atomic,
// the original signed loop bound and the induction variable after loop exit.
inline std::string Instrument(int t,std::string src) {
    if (!Recognized(t,src)) return {};
    auto insert=[&](const std::string& anchor,const std::string& text) {
        auto pos=src.find(anchor);
        if (pos==src.npos || src.find(anchor,pos+1)!=src.npos) return false;
        src.insert(pos+anchor.size(),text);
        return true;
    };
    if (!insert("kernel void "+std::string(Names[t])+"(",
                "device uint* sotcRows [[buffer(7)]], ") ||
        !insert("[[thread_position_in_threadgroup]])\n{",
                "\n    device uint* row = sotcRows + 12u * gl_LocalInvocationID.x;"
                "\n    row[0] = gl_LocalInvocationID.x; row[11] = 0x1d0122u;") ||
        !insert(t ? "uint _366 = _361 - _365;" : "uint _390 = _385 - _389;",
                t ? "\n        row[1]=1u; row[2]=_343; row[3]=_366;"
                  : "\n        row[1]=1u; row[2]=_367; row[3]=_390;") ||
        !insert(t ? "uint _388 = 0u;" : "uint _412 = 0u;",
                t ? "\n            row[4]=_375; row[5]=_378; row[6]=_381; row[7]=_384; row[8]=_387;"
                  : "\n            row[4]=_399; row[5]=_402; row[6]=_405; row[7]=_408; row[8]=_411;") ||
        !insert("            }\n        }\n    }\n}\n\n","")) return {};
    const auto end=src.rfind("\n        }\n    }\n}\n\n");
    if (end==src.npos) return {};
    src.insert(end,t ? "\n            row[9]=_388; row[10]=1u;" :
                       "\n            row[9]=_412; row[10]=1u;");
    return src;
}
struct Registry {
    std::mutex mutex;
    std::array<std::string,4> sources;
};
inline Registry& Sources() { static Registry r; return r; }
inline void Remember(const std::string& entry,const std::string& msl) {
    const int t=Target(entry);
    if (t<0 || !Enabled()) return;
    auto& r=Sources();
    std::lock_guard lock(r.mutex);
    r.sources[t]=Recognized(t,msl) ? msl : std::string{};
}
struct Summary {
    unsigned valid{},entered{},atomic{},total_max{},request_max{},base{},limit{},prior_min{UINT32_MAX},
             prior_max{},bound_max{},loop_max{},mismatch{},wrap{},past_limit{},mixed{};
    std::uint64_t iterations{};
};
inline Summary Review(const Row* rows) {
    Summary s;
    for (unsigned i=0;i<Lanes;++i) {
        const auto& r=rows[i];
        if (r.stamp!=0x1d0122u || r.lane!=i || r.entered>1 || r.done>r.entered) continue;
        ++s.valid;
        if (!r.entered) continue;
        ++s.entered;
        if (r.total>s.total_max) s.total_max=r.total;
        if (!r.done) continue;
        if (!s.atomic) {s.base=r.base; s.limit=r.limit;}
        ++s.atomic;
        if (s.base!=r.base || s.limit!=r.limit) ++s.mixed;
        if (r.prior<s.prior_min) s.prior_min=r.prior;
        if (r.prior>s.prior_max) s.prior_max=r.prior;
        if (r.requested>s.request_max) s.request_max=r.requested;
        if (r.iterations>s.loop_max) s.loop_max=r.iterations;
        if (r.bound>s.bound_max) s.bound_max=r.bound;
        s.iterations+=r.iterations;
        if (r.iterations!=(r.bound>INT32_MAX ? 0u : r.bound)) ++s.mismatch;
        if (std::uint64_t(r.base)+r.prior+r.requested>UINT32_MAX) ++s.wrap;
        if (r.iterations && std::uint64_t(r.start)+r.iterations>r.limit) ++s.past_limit;
    }
    if (!s.atomic) s.prior_min=0;
    return s;
}
} // namespace SotcIdol
