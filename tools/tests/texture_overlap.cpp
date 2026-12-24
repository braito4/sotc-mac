// SPDX-License-Identifier: GPL-2.0-or-later
#include "gpu_texture_overlap.h"
#include <cassert>
#include <limits>

using namespace SotcOverlap;

struct MockImage {
    struct {
        Word guest_address = 0x100000, guest_size = 0x1000;
        unsigned num_samples = 1;
        struct { bool is_depth = false, has_stencil = false; } props;
        struct { Word cmask_addr = 0, fmask_addr = 0, htile_addr = 0; } meta_info;
    } info;
    struct { bool storage = false, render_target = false, depth_target = false; } usage;
};

int main() {
    MockImage img;
    auto select = [&](Word a, Word n, bool owned = false, bool dirty = false) {
        return Select(a, n, img, owned, dirty);
    };
    constexpr Word base = 0x100000;
    assert(Scan(0, 100) == 0 && Scan(base, 0) == 0);
    assert(Scan(Limit, 8) == 0 && Scan(Limit - 4, 4) == 4);
    assert(Scan(Limit - 4, 5) == 1 && Scan(1, std::numeric_limits<Word>::max()) == 1);
    assert(Scan(base, Budget) == Budget && Scan(base, Budget + 1) == 1);
    assert(select(base, 0x1000) == Action::Exact);
    assert(select(base, 16, true) == Action::Exact);
    assert(select(base, Budget + 1) == Action::Exact);
    assert(select(base, 0) == Action::Ignore);
    assert(select(base - 2, 2) == Action::Ignore);
    assert(select(base - 2, 3) == Action::Mark);
    assert(select(base + 0xfff, 1) == Action::Mark);
    assert(select(base + 0x1000, 1) == Action::Ignore);
    assert(select(base - 1, 0x1002) == Action::Mark);
    assert(select(base + 1, Budget + 1) == Action::Ignore);
    assert(select(base + 1, 64, true) == Action::Protect);
    assert(select(base + 1, 64, false, true) == Action::Ignore);
    for (auto bit : {&img.usage.storage, &img.usage.render_target, &img.usage.depth_target,
                     &img.info.props.is_depth, &img.info.props.has_stencil}) {
        *bit = true;
        assert(select(base + 1, 1) == Action::Protect);
        *bit = false;
    }
    for (auto field : {&img.info.meta_info.cmask_addr, &img.info.meta_info.fmask_addr,
                       &img.info.meta_info.htile_addr}) {
        *field = 1;
        assert(select(base + 1, 1) == Action::Protect);
        *field = 0;
    }
    img.info.num_samples = 4;
    assert(select(base + 1, 1) == Action::Protect);
    img.info.num_samples = 1;
    img.info.guest_size = Budget + 1;
    assert(select(base + 1, 1) == Action::Protect);
    img.info.guest_address = Limit - 8;
    assert(select(Limit - 4, 4) == Action::Ignore);
    img.info.guest_size = 8;
    assert(select(Limit - 4, 4) == Action::Mark);

    trace.Record(Action::Mark, 0, base, 32, base + 4, 8);
    trace.Uploaded(0, base);
    trace.Uploaded(0, base);
    trace.Record(Action::Protect, 12, base, 32, base + 4, 8);
    trace.Uploaded(12, base);
    trace.Record(Action::Mark, 1, base, 32, base + 4, 8);
    trace.Record(Action::Mark, 4097, base, 32, base + 4, 8);
    trace.Uploaded(1, base);
    trace.Uploaded(4097, base);
    trace.Capped(Budget + 1);
    assert(trace.uploads == 2);
}
