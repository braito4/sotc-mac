#include <cassert>
#include <span>
#include <utility>

// Finish drains outstanding writes. A later guest allocation reuses the same byte.
struct DirectCopy {
    enum class DownloadMode { Deferred, BeforeFence, BeforeFree };
    enum { guest_value = 23, image_value = 61 };
    struct { struct { unsigned guest_address = 1; } info; } image;
    struct { unsigned buffer_offset = 0; } image_copy;
    unsigned download_size = 1;
    bool enabled = true, imported = true, pending = false, reached_staging = false;
    int memory = 0, waits = 0;

    bool GuestInPlace() const { return enabled; }
    DirectCopy &device = *this, &runtime = *this, &buffer_cache = *this;
    DirectCopy& Recorder() { return *this; }
    std::pair<int, unsigned> ObtainBuffer(unsigned, unsigned, bool) { return {1, 0}; }
    bool IsInPlace(unsigned, unsigned) const { return imported; }
    void DownloadImage(auto*, int, auto) { pending = true; }
    void complete() {
        if (pending && imported) memory = image_value;
        pending = false;
    }
    void Finish() { ++waits; complete(); }
    void run(DownloadMode mode) {
        // DIRECT_DOWNLOAD
        reached_staging = true;
    }
};

int main() {
    using Mode = DirectCopy::DownloadMode;
    DirectCopy retire;
    retire.run(Mode::BeforeFree);
    assert(!retire.reached_staging && retire.waits == FIXED);
    retire.memory = DirectCopy::guest_value;
    retire.complete();
    assert(retire.memory == (FIXED ? DirectCopy::guest_value : DirectCopy::image_value));
    for (Mode mode : {Mode::BeforeFence, Mode::Deferred}) {
        DirectCopy fence;
        fence.run(mode);
        assert(fence.pending && !fence.waits && !fence.reached_staging);
        fence.complete();
        assert(fence.memory == DirectCopy::image_value);
    }
    for (bool enabled : {false, true}) {
        DirectCopy staging;
        staging.enabled = enabled;
        staging.imported = false;
        staging.run(Mode::BeforeFree);
        assert(staging.reached_staging && !staging.waits && staging.pending == enabled);
    }
}
