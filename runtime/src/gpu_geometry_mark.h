#pragma once
#include <atomic>
#include <chrono>
#include <cstdint>
#include <cstdio>
#include <cstdlib>
#include <cstring>

namespace SotcGeometry {
using U = std::uint64_t;
constexpr U CS=0xd5618fb5, VS=0x6fc416cb, PS=0xdc8ee4e9;
constexpr U Positions=5719992, Attributes=3813328, Indices=3645976;
inline bool Enabled() {
    static const char* value=std::getenv("SOTC_GEOMETRY_MARK");
    return value && !std::strcmp(value,"1");
}
struct Span { U guest{}, adjust{}, binding{}; };
struct Tag {
    U stamp{};
    bool compute{}, ambiguous{};
    Span pos{}, attr{}, idx{};
    bool Matches(U first,U second) const {
        return stamp && !ambiguous && pos.guest && attr.guest && idx.guest &&
               (compute ? first==CS && !second : first==VS && second==PS);
    }
};
// Front end and deferred recording may execute on different threads.
inline thread_local Tag pending{};
inline thread_local const Tag* current=nullptr;
struct Recording {
    explicit Recording(U stamp,bool compute) {pending={stamp,compute};}
    ~Recording() {pending={};}
};
struct Playback {
    const Tag* previous=current;
    explicit Playback(const Tag& tag) {current=&tag;}
    ~Playback() {current=previous;}
};
inline void Set(Span& dest,U guest,U adjust,U binding) {
    if(dest.guest || !guest || adjust%4) pending.ambiguous=true;
    dest={guest,adjust,binding};
}
inline void Note(U hash,U slot,U binding,U guest,U bytes,U adjust,bool write) {
    if(!pending.stamp) return;
    const bool cs=pending.compute;
    if(hash!=(cs?CS:VS)) return;
    if(slot==(cs?12:2) && bytes==Positions && write==cs) Set(pending.pos,guest,adjust,binding);
    if(slot==(cs?9:3) && bytes==Attributes && write==cs) Set(pending.attr,guest,adjust,binding);
    if(cs && slot==1 && bytes==Indices && !write) Set(pending.idx,guest,adjust,binding);
}
inline void Index(U guest,U bytes,U width) {
    if(pending.stamp && !pending.compute && width==4 && bytes==Indices) Set(pending.idx,guest,0,0);
}
inline void Slow(double submit,double start,double end,double completed,double admission,U commands) {
    if(!(start>=submit && end>=start && completed>=end)) return;
    if(completed-submit<0.020 && admission<0.010) return;
    static std::atomic<U> samples{};
    const auto n=++samples;
    if(n>512 && n%64) return;
    const auto now=std::chrono::system_clock::now().time_since_epoch();
    std::fprintf(stderr,"SOTC_LONG_METAL wall_us=%lld sample=%llu admission=%.3f queue=%.3f gpu=%.3f callback=%.3f commands=%llu\n",
        (long long)std::chrono::duration_cast<std::chrono::microseconds>(now).count(),
        (unsigned long long)n,admission*1000,(start-submit)*1000,(end-start)*1000,
        (completed-end)*1000,(unsigned long long)commands);
}
} // namespace SotcGeometry
