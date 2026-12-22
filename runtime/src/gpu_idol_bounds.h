// SPDX-License-Identifier: GPL-2.0-or-later
#pragma once
#include "gpu_idol_trace.h"
#include <algorithm>
#include <cstdio>

namespace SotcIdolBounds {
using U32=std::uint32_t;

// The limit is exclusive. Never form a signed reservation end to test capacity.
// A negative signed limit is not a valid destination extent.
constexpr U32 Available(U32 base,U32 limit,U32 prior,U32 request) {
    if (limit>INT32_MAX || base>=limit || prior>=limit-base) return 0;
    return std::min(request,limit-base-prior);
}

// CPU replay of the previous signed minimum, using unsigned modulo arithmetic.
constexpr U32 Previous(U32 base,U32 limit,U32 prior,U32 request) {
    const U32 start=base+prior, end=start+request, sign=0x80000000u;
    const U32 bound=((end^sign)<(limit^sign) ? end : limit)-start;
    return bound>INT32_MAX ? 0 : bound;
}

inline bool Replace(std::string& body,std::string_view from,std::string_view to) {
    const auto at=body.find(from);
    if (at==body.npos || body.find(from,at+from.size())!=body.npos) return false;
    body.replace(at,from.size(),to);
    return true;
}

// Only called on a source checked against the four reviewed layouts. Preserve
// the original atomic allocation and the entire in-range store sequence.
inline bool ReplaceBound(int t,std::string& src) {
    const auto before=t ? "uint _387 = uint(min(int(_378), int(_366 + _384))) - _384;"
                        : "uint _411 = uint(min(int(_402), int(_390 + _408))) - _408;";
    const auto after=t ?
        "uint sotcCapacity = (_378 <= 0x7fffffffu && _375 < _378) ? _378 - _375 : 0u;\n"
        "            uint _387 = _381 < sotcCapacity ? min(_366, sotcCapacity - _381) : 0u;" :
        "uint sotcCapacity = (_402 <= 0x7fffffffu && _399 < _402) ? _402 - _399 : 0u;\n"
        "            uint _411 = _405 < sotcCapacity ? min(_390, sotcCapacity - _405) : 0u;";
    return Replace(src,before,after);
}

// Apply to ordinary kernels as well, including disk-cache hits, exhausted
// diagnostic budgets and allocation failures. Never change cached source text.
inline std::string Regular(const std::string& entry,const std::string& src) {
    const int t=SotcIdol::Target(entry);
    if (t<0) return {};
    std::string result;
    if (SotcIdol::Recognized(t,src)) {
        result=src;
        if (!ReplaceBound(t,result)) result.clear();
    }
    std::fprintf(stderr,"SOTC_IDOL_BOUND target=%d applied=%d\n",t,int(!result.empty()));
    return result;
}

struct Origin {
    U32 stamp,reset,history_x,history_y,rate,curve,level,first,second,converted_x,converted_y,active;
};
static_assert(sizeof(Origin)==48);
inline constexpr unsigned Bytes=SotcIdol::Lanes*(sizeof(SotcIdol::Row)+sizeof(Origin));

// A second plane in the existing diagnostic buffer retains source bits per
// invocation. Observe values already loaded by the kernel, including the scale
// and the interpolation result before its NaN/Inf filter.
inline std::string Instrument(int t,const std::string& original) {
    auto src=SotcIdol::Instrument(t,original);
    if (src.empty() || !ReplaceBound(t,src)) return {};
    if (!Replace(src,"row[11] = 0x1d0122u;",
                "row[11] = 0x1d0122u;\n    device uint* origin = row + 3072u; origin[0]=0x1d0123u;") ||
        !Replace(src,"float _190 = _180 ? 0.0 : as_type<float>(_157.x);",
                "float _190 = _180 ? 0.0 : as_type<float>(_157.x);\n"
                "        origin[1]=uint(_180); origin[2]=as_type<uint>(_190); origin[3]=as_type<uint>(_188);"))
        return {};
    const std::string scale=t ? "as_type<float>(srt_flatbuf.data[57u])" : "as_type<float>(srt_flatbuf.data[51u])";
    const std::string first=t ? "_335" : "_358", curve=t ? "_326" : "_341", level=t ? "_299" : "_354";
    const std::string a=t ? "_336" : "_359", b=t ? "_338" : "_362";
    const auto head="float "+first+" = ("+scale+" *";
    const auto second="fast::max(0.0, "+level+" - _188)";
    if (!Replace(src,head,"float sotcRate = "+scale+";\n            float "+first+" = (sotcRate *") ||
        !Replace(src,"uint "+a+" = uint(int("+first+"));",
            "origin[4]=as_type<uint>(sotcRate); origin[5]=as_type<uint>("+curve+");\n"
            "            origin[6]=as_type<uint>("+level+"); origin[7]=as_type<uint>("+first+");\n"
            "            uint "+a+" = uint(int("+first+"));") ||
        !Replace(src,"uint "+b+" = uint(int("+second+"));",
            "float sotcSecond = "+second+";\n"
            "            origin[8]=as_type<uint>(sotcSecond);\n"
            "            uint "+b+" = uint(int(sotcSecond));\n"
            "            origin[9]="+a+"; origin[10]="+b+"; origin[11]=1u;")) return {};
    return src;
}

inline void Report(const SotcIdol::Row* rows,unsigned seq,int t) {
    const auto* inputs=reinterpret_cast<const Origin*>(rows+SotcIdol::Lanes);
    unsigned valid=0,active=0,changed=0,unexpected=0,bad_x=0,bad_y=0,lane=0;
    std::uint64_t prevented=0;
    for (unsigned i=0;i<SotcIdol::Lanes;++i) {
        const auto& r=rows[i];
        const auto& o=inputs[i];
        if (r.stamp!=0x1d0122u || r.lane!=i || o.stamp!=0x1d0123u || o.active>1 ||
            r.entered>1 || r.done>o.active || o.active>r.entered ||
            (o.active && o.converted_x+o.converted_y!=r.total)) continue;
        ++valid;
        if (o.active) {
            ++active;
            // Nonfinite or outside the range representable by a signed int.
            bad_x+=o.first>=0x4f000000u && (o.first<0x80000000u || o.first>0xcf000000u);
            bad_y+=o.second>=0x4f000000u && (o.second<0x80000000u || o.second>0xcf000000u);
            if (!inputs[lane].active || r.total>rows[lane].total) lane=i;
        }
        if (!r.done) continue;
        const auto prev=Previous(r.base,r.limit,r.prior,r.requested);
        const auto expected=Available(r.base,r.limit,r.prior,r.requested);
        unexpected+=expected!=r.bound || expected!=r.iterations;
        if (prev>expected) {
            ++changed;
            prevented+=prev-expected;
        }
    }
    const auto& v=inputs[lane];
    std::fprintf(stderr,"SOTC_IDOL_ORIGIN seq=%u target=%d valid=%u active=%u corrected=%u "
        "avoided=%llu unexpected=%u unsafe_x=%u unsafe_y=%u lane=%u reset=%u history_x=%u history_y=%u "
        "rate=%u curve=%u level=%u first=%u second=%u converted_x=%u converted_y=%u\n",
        seq,t,valid,active,changed,(unsigned long long)prevented,unexpected,bad_x,bad_y,lane,v.reset,
        v.history_x,v.history_y,v.rate,v.curve,v.level,v.first,v.second,v.converted_x,v.converted_y);
}
} // namespace SotcIdolBounds
