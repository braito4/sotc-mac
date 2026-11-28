// Actual renderer methods are inserted by test_reference_updates.py.
#include <cassert>
#include <cstdint>
#include <map>
#include <optional>

using u32 = std::uint32_t;
using u64 = std::uint64_t;
using VAddr = u64;
struct Buffer {};
#define LOG_WARNING(...) ((void)0)

struct TextureCache {
    enum class MetaType { CMask, FMask, HTile };
    struct Meta { MetaType type; std::int32_t clear_mask; };
    std::map<VAddr, Meta> surface_metas;
    // LOOKUP
};
struct BufferCache {
    TextureCache texture_cache;
    struct Recorder {
        const Buffer* target{};
        u64 offset{};
        u32 bytes{}, value{};
        void FillBuffer(const Buffer* b, u64 o, u32 n, u32 v) { *this = {b, o, n, v}; }
    } runtime;
    bool SynchronizeMemoryFromImage(const Buffer*, u64, VAddr, u32);
};
// SYNC

int main() {
    using Type = TextureCache::MetaType;
    BufferCache cache;
    Buffer buffer;
    auto& meta = cache.texture_cache.surface_metas;
    meta[0x4000] = {Type::CMask, -1};
    auto read = [&](VAddr address) { return cache.SynchronizeMemoryFromImage(&buffer, 24, address, 16); };
    assert(read(0x4000));
    assert(cache.runtime.target == &buffer && cache.runtime.offset == 24 &&
           cache.runtime.bytes == 16 && cache.runtime.value == 0);
    for (auto entry : {TextureCache::Meta{Type::CMask, 1}, {Type::CMask, 0}, {Type::FMask, -1}}) {
        cache.runtime = {};
        meta[0x4000] = entry;
        assert(!read(0x4000) && !cache.runtime.target);
    }
    assert(!read(0x8000) && !cache.runtime.target);
    meta[0x4000] = {Type::HTile, -1};
    assert(read(0x4000) && cache.runtime.value == 0xf);
}
