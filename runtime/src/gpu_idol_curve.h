// SPDX-License-Identifier: GPL-2.0-or-later
#pragma once
#include "gpu_idol_bounds.h"
#include <span>
#include <vector>

// The original SPIR-V still identifies the four 22e kernels. Collect the
// missing immediate operands during that same emission, never from a later
// program, and package the matching fields in the existing portable walker.
namespace SotcCurve {
using U32=std::uint32_t;
using U64=std::uint64_t;
inline constexpr U32 Programs[]={0x055fb058,0x21571136,0xf59f43b6,0xc6d63280};
inline constexpr U64 Modules[]={0x6f3a6841ab17f74cull,0xa892ac833446dc67ull,
                                0x81e7bdbb05b64e1aull,0x101121e6c397cce4ull};
inline int Target(U64 pgm) {
    for(int i=0;i<4;i++) if (pgm==Programs[i]) return i;
    return -1;
}
inline constexpr unsigned Base(int t) { return t ? 58 : 52; }
inline constexpr unsigned Keys(int t) { return t ? 4 : 8; }
inline constexpr unsigned Start(int t) { return t ? 12 : 8; }
inline constexpr unsigned Words(int t) { return Base(t)+2*Keys(t); }
struct Reads {
    int target=-1;
    unsigned count{};
    U32 offsets[7]{};
    void Record(U32 dw) {
        if (count<7) offsets[count]=dw;
        if (count<8) ++count;
    }
    bool Valid() const {
        if (target<0 || target>=4 || count!=(target ? 6u : 7u)) return false;
        // Search and endpoint time reads, then the second component of
        // each endpoint. Reject an unknown stride, component or order.
        for(unsigned i=0;i<count;++i) {
            if (i==count-3 || i==count-1) {
                if (!offsets[i] || offsets[i]>3 || offsets[i]!=offsets[count-1]) return false;
            } else if (offsets[i]) return false;
        }
        return true;
    }
};
inline thread_local Reads* current=nullptr;
struct Scope {
    Reads reads;
    Reads* saved=current;
    explicit Scope(int t):reads{t} {current=t<0 ? nullptr : &reads;}
    ~Scope() {current=saved;}
    Scope(const Scope&)=delete;
};
inline std::vector<U32> Extend(const Reads& reads,U64 module,U32 words,std::span<const U32> code) {
    const int t=reads.target;
    if (!reads.Valid() || module!=Modules[t] || words!=Base(t) ||
        code.size()!=(t ? 140u : 122u)) return {};
    U64 h=14695981039346656037ull;
    for (U32 word:code) for (unsigned shift=0;shift<32;shift+=8)
        h=(h^((word>>shift)&255u))*1099511628211ull;
    if (h!=(t ? 0x0b351365729520bfull : 0x873e27fc04711ceaull)) return {};
    // The fingerprint covers the complete original bytecode, including
    // push UD[0], push nested pointer at [2] and all original copy slots.
    // Append copies just before the nested pop, reusing that same pointer.
    const auto at=code.begin()+(t ? 56 : 38);
    if (*at!=3u || at[-1]!=(t ? 32u : 26u)) return {};
    std::vector<U32> result(code.begin(),at);
    for (unsigned key=0;key<Keys(t);++key) {
        U32 dw=Start(t)+key*4;
        result.insert(result.end(),{4u,dw,words++,4u,dw+reads.offsets[reads.count-1],words++});
    }
    result.insert(result.end(),at,code.end());
    return result;
}

// The original SPIR-V retains the lane broadcast and pointer additions, but
// the scalar fallback discarded their result. Recover the relative byte
// displacement from the same low word. Use only a verified table and retain
// the original 22e expression on an unsupported index.
inline std::string Lower(int t,std::string src) {
    if (t<0 || t>=4 || src.empty()) return {};
    const char* long_ids[]={"_243","_267","_285","_305","_305","_309","_309"};
    const char* short_ids[]={"_242","_263","_285","_285","_281","_281"};
    const unsigned count=t ? 6u : 7u;
    const std::string old="srt_flatbuf.data[0u]";
    size_t pos=0;
    for(unsigned i=0;i<count;++i) {
        pos=src.find(old,pos);
        if (pos==src.npos) return {};
        const auto address=t ? short_ids[i] : long_ids[i];
        if (src.find(std::string("uint ")+address+" = _145 +")>=pos) return {};
        // SPIRV-Cross emits the final value before the final time in the
        // interpolation expression, reversing those two source appearances.
        const unsigned component=i==count-3 || i==count-2;
        const std::string index="sotcKey"+std::to_string(i);
        auto line=src.rfind('\n',pos);
        if (line==src.npos) return {};
        const std::string decl="            uint "+index+" = spvSubgroupBroadcastFirst("+address+
            " - _145) - "+std::to_string(Start(t)*4)+"u;\n";
        src.insert(line+1,decl);
        pos+=decl.size();
        const std::string value="(("+index+" < "+std::to_string(Keys(t)*16)+"u && ("+index+
            " & 15u) == 0u) ? srt_flatbuf.data["+std::to_string(Base(t)+component)+
            "u + (("+index+" >> 4u) * 2u)] : srt_flatbuf.data[0u])";
        src.replace(pos,old.size(),value);
        pos+=value.size();
    }
    return src.find(old,pos)==src.npos ? src : std::string{};
}
} // namespace SotcCurve
