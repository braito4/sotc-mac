// SPDX-License-Identifier: GPL-2.0-or-later
// Private diagnostics. Only value copies survive recording, never shader or buffer pointers.
#pragma once
#include <array>
#include <chrono>
#include <cstdint>
#include <cstdio>
#include <cstring>
#include <string>
#include <vector>

namespace SotcTemple {
inline long long WallUs() {
    return std::chrono::duration_cast<std::chrono::microseconds>(
        std::chrono::system_clock::now().time_since_epoch()).count();
}
struct Dispatch {
    unsigned encoder, x, y, z, tx, ty, tz;
    bool indirect;
    char entry[96];
    unsigned repeats;
};
struct Trace {
    static constexpr unsigned Limit = 256;
    std::vector<Dispatch> records;
    std::array<unsigned, 256> omitted{};
    void Add(unsigned encoder, const char* entry, bool indirect, unsigned x, unsigned y, unsigned z,
             unsigned tx, unsigned ty, unsigned tz) {
        if (encoder >= omitted.size()) return;
        if (!entry || !*entry || std::strlen(entry) >= sizeof(Dispatch::entry) ||
            std::strspn(entry, "ABCDEFGHIJKLMNOPQRSTUVWXYZabcdefghijklmnopqrstuvwxyz0123456789_") != std::strlen(entry)) {
            ++omitted[encoder];
            return;
        }
        if (!records.empty()) {
            auto& prev = records.back();
            if (prev.encoder == encoder && prev.indirect == indirect &&
                prev.x == x && prev.y == y && prev.z == z &&
                prev.tx == tx && prev.ty == ty && prev.tz == tz && !std::strcmp(prev.entry, entry)) {
                ++prev.repeats;
                return;
            }
        }
        if (records.size() == Limit) { ++omitted[encoder]; return; }
        auto& row = records.emplace_back(Dispatch{encoder,x,y,z,tx,ty,tz,indirect,{},1});
        std::strcpy(row.entry, entry);
    }
    void Report(unsigned encoder, double ms) const {
        if (encoder >= omitted.size() || ms < 250) return;
        std::string list;
        for (const auto& row : records) {
            if (row.encoder != encoder) continue;
            char grid[48], text[224];
            if (row.indirect) std::strcpy(grid, "indirect");
            else std::snprintf(grid,sizeof(grid),"%ux%ux%u",row.x,row.y,row.z);
            std::snprintf(text,sizeof(text),"%s@%s/%ux%ux%u*%u",
                          row.entry,grid,row.tx,row.ty,row.tz,row.repeats);
            if (!list.empty()) list += ',';
            list += text;
        }
        std::fprintf(stderr, "SOTC_COMPUTE_PEAK wall_us=%lld ms=%.3f encoder=%u omitted=%u work=%s\n",
                     WallUs(), ms, encoder, omitted[encoder], list.empty() ? "-" : list.c_str());
    }
};

// A mark may persist across several presents. Request at most one private image per manual mark.
struct Screens {
    long long last{};
    unsigned count{};
    bool Select(char* path, std::size_t capacity, const char* directory, const char* label,
                long long stamp, unsigned width, unsigned height) {
        if (!label || (std::strcmp(label,"normal") && std::strcmp(label,"artifact")) ||
            stamp <= 0 || stamp == last || count >= 12 || !directory || !*directory ||
            !width || !height || width > 4096 || height > 4096) return false;
        int n = std::snprintf(path,capacity,"%s/mark_%lld_%s_%ux%u_bgra.raw",
                              directory,stamp,label,width,height);
        if (n <= 0 || std::size_t(n) >= capacity) return false;
        last = stamp;
        ++count;
        return true;
    }
};
} // namespace SotcTemple
