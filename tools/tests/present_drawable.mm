#import <Foundation/Foundation.h>
#include <cassert>
#include <string>

@protocol CAMetalDrawable
@end

@interface TestLayer : NSObject {
    BOOL _framebufferOnly;
}
@property(nonatomic) BOOL framebufferOnly;
@property(nonatomic) BOOL lastAcquiredRenderOnly;
@property(nonatomic) unsigned changes;
- (id<CAMetalDrawable>)nextDrawable;
@end

@implementation TestLayer
@synthesize framebufferOnly = _framebufferOnly;
- (void)setFramebufferOnly:(BOOL)value {
    _framebufferOnly = value;
    ++_changes;
}
- (id<CAMetalDrawable>)nextDrawable {
    _lastAcquiredRenderOnly = _framebufferOnly;
    return nil;
}
@end

struct PresentInfo { std::string dump_path; };
static void acquire(TestLayer* layer, PresentInfo info) {
    // ACQUIRE_DRAWABLE
    (void)drawable;
}

int main() {
    @autoreleasepool {
        TestLayer* layer = [TestLayer new];
        layer.framebufferOnly = YES;
        for (const char* path : {"", "", "frame.raw", "second.raw", "", ""}) {
            acquire(layer, {path});
            assert(layer.lastAcquiredRenderOnly == (*path == '\0'));
        }
        assert(layer.changes == 3); // Initial configuration, first capture, first normal frame.
    }
}
