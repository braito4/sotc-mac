// SPDX-License-Identifier: GPL-2.0-or-later
// Adapted for the Metal transfer encoder from shadPS4 PR 5859 (638e3cdd).
#pragma once
#include <atomic>
#include <cstdint>
#include <cstdio>
#include <cstdlib>
#include <cstring>

namespace SotcLinearVolume {
inline bool Enabled() {
    static const bool enabled=[] {
        const char* value=std::getenv("SOTC_LINEAR_VOLUME");
        return value && !std::strcmp(value,"1");
    }();
    return enabled;
}

template<class Info> bool Pair(const Info& src, const Info& dst) {
    using Type=decltype(src.type);
    return (src.type==Type::Color2D && dst.type==Type::Color3D) ||
           (src.type==Type::Color3D && dst.type==Type::Color2D);
}

// The two Metal blits use tight, independent row and slice strides. Refuse
// layouts where either transfer would expose padding or drop a subresource.
template<class Info> bool Packed(const Info& info) {
    using Format=decltype(info.pixel_format);
    using Type=decltype(info.type);
    const auto& s=info.size;
    if (!s.width || !s.height || !s.depth || s.width>16384 || s.height>16384 ||
        s.depth>2048 || (info.type==Type::Color2D ? s.depth!=1 : s.depth<=1) ||
        info.resources.levels!=1 || info.resources.layers!=1 || info.num_samples!=1 ||
        info.props.is_block || info.props.is_depth || info.props.has_stencil ||
        info.meta_info.cmask_addr || info.meta_info.fmask_addr || info.meta_info.htile_addr ||
        info.tile_mode!=decltype(info.tile_mode)::DisplayLinearAligned ||
        info.array_mode!=decltype(info.array_mode)::ArrayLinearAligned ||
        info.pitch!=s.width || info.guest_size>(32u<<20)) return false;
    unsigned bits=0;
    switch (info.pixel_format) {
    case Format::R8Unorm: bits=8; break;
    case Format::R16Sfloat: case Format::R8G8Unorm: bits=16; break;
    case Format::R8G8B8A8Unorm: case Format::R8G8B8A8Srgb:
    case Format::B8G8R8A8Unorm: case Format::B8G8R8A8Srgb:
    case Format::B10G11R11UfloatPack32: case Format::A2B10G10R10UnormPack32:
    case Format::R16G16Sfloat: case Format::R32Sfloat: bits=32; break;
    case Format::R16G16B16A16Unorm: case Format::R16G16B16A16Sfloat: bits=64; break;
    case Format::R32G32B32A32Sfloat: bits=128; break;
    default: return false;
    }
    const auto& mip=info.mips_layout[0];
    return info.num_bits==bits && mip.pitch==s.width && mip.height==s.height &&
           !mip.offset && mip.size==info.guest_size &&
           std::uint64_t{s.width}*s.height*s.depth*(bits/8)==info.guest_size;
}

template<class Info> bool Compatible(const Info& src, const Info& dst) {
    return Pair(src,dst) && src.guest_address && src.guest_address==dst.guest_address &&
           src.guest_size==dst.guest_size && src.pixel_format==dst.pixel_format &&
           src.BlockDim()!=dst.BlockDim() && Packed(src) && Packed(dst);
}

template<class Info> bool Select(const Info& src, const Info& dst, bool gpu_current, bool merged) {
    if (!Pair(src,dst) || src.guest_address!=dst.guest_address) return false;
    const bool copy=gpu_current && !merged && Compatible(src,dst);
    static std::atomic<unsigned long long> accepted{}, rejected{};
    const auto count=(copy?accepted:rejected).fetch_add(1,std::memory_order_relaxed)+1;
    if (count<=8 || !(count&(count-1)))
        std::fprintf(stderr,"SOTC_LINEAR_VOLUME selected=%d count=%llu gpu_current=%d merged=%d src=%ux%ux%u dst=%ux%ux%u bytes=%u/%u\n",
                     int(copy),count,int(gpu_current),int(merged),src.size.width,src.size.height,src.size.depth,
                     dst.size.width,dst.size.height,dst.size.depth,src.guest_size,dst.guest_size);
    return copy;
}

template<class Copy, class Info> void SetDestination(Copy& copy, const Info& info) {
    copy.imageExtent.width=info.size.width;
    copy.imageExtent.height=info.size.height;
    copy.imageExtent.depth=info.size.depth;
}
} // namespace SotcLinearVolume
