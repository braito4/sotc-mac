// SPDX-License-Identifier: GPL-2.0-or-later
#pragma once
#include <array>
#include <cstdint>
#include <cstdlib>
#include <mutex>
#include <sstream>
#include <string>
#include <string_view>

namespace SotcFinite {
inline constexpr std::array<std::string_view,2> Names{
    "compute_0d6ee92cefb0c77f_0d6ee92cefb0c77f", "compute_1c9a6f2e4fa9bb91_1c9a6f2e4fa9bb91"};
inline constexpr unsigned RowBytes=48, MaxLanes=32768;
inline int Target(std::string_view name) {
    return name==Names[0] ? 0 : name==Names[1] ? 1 : -1;
}
inline bool Enabled() {
    static const bool enabled=[] {
        const char* s=std::getenv("SOTC_FINITE_TRACE");
        return s && std::string_view(s)=="1";
    }();
    return enabled;
}
inline bool Fits(unsigned buffers, unsigned x, unsigned y, unsigned z,
                 unsigned tx, unsigned ty, unsigned tz) {
    return buffers==15 && x>0 && x<=MaxLanes/64 && y==1 && z==1 && tx==64 && ty==1 && tz==1;
}

// Exact layouts of the two locally generated Metal sources. Unknown permutations
// must use the original pipeline. This checksum is only a layout/version guard.
inline bool Recognized(int target, std::string_view src) {
    if (target<0 || target>1 || src.size()!=(target ? 20243u : 20409u)) return false;
    std::uint64_t id=14695981039346656037ull;
    for (unsigned char c:src) id=(id^c)*1099511628211ull;
    return id==(target ? 0x837617369bfbe8d3ull : 0xa343ee8628b08627ull);
}

struct Variant {
    std::string source, sites;
    unsigned count{};
};

inline const char* Category(std::string_view rhs) {
    if (rhs.find(".sample(")!=rhs.npos) return "sample";
    if (rhs.find("ssbo_11.")!=rhs.npos) return "history11";
    if (rhs.find("ssbo_12.")!=rhs.npos) return "history12";
    if (rhs.find("ssbo_")!=rhs.npos) return "buffer";
    if (rhs.find("rsqrt(")!=rhs.npos) return "rsqrt";
    if (rhs.find("sqrt(")!=rhs.npos) return "sqrt";
    if (rhs.find(" / ")!=rhs.npos) return "division";
    if (rhs.find("srt_flatbuf.")!=rhs.npos) return "parameters";
    if (rhs.find("as_type<float>")!=rhs.npos) return "reinterpret";
    return "expression";
}

// Observe named values in source order. The first two float loads are bit
// containers for a count and an index. Begin after decoding the index.
// The original statements and their write order are retained.
inline Variant Instrument(int target, const std::string& src) {
    if (!Recognized(target,src)) return {};
    std::istringstream input(src);
    std::ostringstream code, sites;
    std::string line;
    unsigned number=0, count=0, stores=0;
    bool kernel=false, active=false;
    const std::string final=target ? "_1176" : "_1185";
    while (std::getline(input,line)) {
        ++number;
        if (line.starts_with("kernel void ")) {
            if (kernel || line.find(Names[target])==line.npos || line.find("[[buffer(15)]]")!=line.npos)
                return {};
            kernel=true;
            code << R"MSL(
inline void sotcFinite(thread uint4& record, uint site, uint value) {
    if (record.x == 0u) {
        if ((value & 0x7f800000u) == 0x7f800000u) {
            record.x = site;
            record.y = value;
        } else {
            record.z = site;
            record.w = value;
        }
    }
}
)MSL";
            line.insert(line.find('(')+1,"device uint4* sotcTrace [[buffer(15)]], ");
        }
        code << line << '\n';
        if (!kernel) continue;
        const auto first=line.find_first_not_of(" \t");
        if (first==line.npos) continue;
        const std::string_view statement=std::string_view(line).substr(first);
        if (statement.starts_with("uint _250 = ")) {
            active=true;
            code << "        uint4 sotcRecord = uint4(0u);\n";
            continue;
        }
        if (!active) continue;
        if (statement.starts_with("ssbo_13.data[")) {
            if (++stores==3) {
                code << "        sotcTrace[3u * _219] = sotcRecord;\n"
                     << "        sotcTrace[3u * _219 + 1u] = uint4(_250, as_type<uint3>(" << final << "));\n"
                     << "        sotcTrace[3u * _219 + 2u] = uint4(0x53465431u, _219, _300, "
                     << target << "u);\n";
            }
            continue;
        }
        const auto eq=statement.find(" = ");
        if (eq==statement.npos || !statement.ends_with(';')) continue;
        auto name=statement.substr(0,eq);
        const auto rhs=statement.substr(eq+3);
        unsigned components=1;
        if (name.starts_with("float ")) name.remove_prefix(6);
        else if (name.starts_with("float3 ") || name.starts_with("float4 ")) {
            components=name[5]-'0';
            name.remove_prefix(7);
        } else if (!name.starts_with('_')) continue;
        // The only non-float reassignments here are bit-casts of arithmetic
        // results and the matching 0u branch. as_type<uint> preserves both.
        if (name.size()<2 || name[0]!='_' || name.find_first_not_of("0123456789",1)!=name.npos)
            return {};
        for (unsigned i=0;i<components;++i) {
            const unsigned site=number*4+i;
            std::string value(name);
            if (components>1) value+=std::string(".")+"xyzw"[i];
            sites << site << ' ' << value << ' ' << Category(rhs) << '\n';
            code << "        sotcFinite(sotcRecord, " << site << "u, ";
            if (rhs=="0u;" || rhs.starts_with("as_type<uint>(")) code << value;
            else code << "as_type<uint>(" << value << ")";
            code << ");\n";
            ++count;
        }
    }
    if (!active || stores!=3 || count<150) return {};
    return {code.str(),sites.str(),count};
}

struct Registry {
    std::mutex mutex;
    std::array<std::string,2> sources;
};
inline Registry& Sources() { static Registry registry; return registry; }
inline void Remember(const std::string& entry,const std::string& source) {
    const int target=Target(entry);
    if (target<0 || !Enabled()) return;
    auto& registry=Sources();
    std::lock_guard lock(registry.mutex);
    registry.sources[target]=Recognized(target,source) ? source : std::string{};
}
} // namespace SotcFinite
