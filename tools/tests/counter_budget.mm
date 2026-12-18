// CPU-only Metal test doubles. Exercise the production reservations and completion handlers.
#include <cassert>
#include "gpu_encoder_times.h"

@interface SampleBuffer : NSObject
@end
@implementation SampleBuffer
- (NSData*)resolveCounterRange:(NSRange)range {
    assert(range.length == 4);
    MTLCounterResultTimestamp values[] = {{100}, {200}, {0}, {0}};
    return [NSData dataWithBytes:values length:sizeof(values)];
}
@end

@interface Device : NSObject
@property NSUInteger requests;
@property BOOL fail;
@end
@implementation Device
- (BOOL)supportsCounterSampling:(MTLCounterSamplingPoint)point { return YES; }
- (NSArray*)counterSets { return @[self]; }
- (NSString*)name { return MTLCommonCounterSetTimestamp; }
- (id)newCounterSampleBufferWithDescriptor:(MTLCounterSampleBufferDescriptor*)desc error:(NSError**)error {
    ++_requests;
    if (_fail) {
        *error = [NSError errorWithDomain:@"fixture" code:1 userInfo:nil];
        return nil;
    }
    return [SampleBuffer new];
}
@end

@interface Command : NSObject
@property(strong) Device *device;
@property(copy) MTLCommandBufferHandler handler;
@property MTLCommandBufferStatus status;
@end
@implementation Command
- (void)addCompletedHandler:(MTLCommandBufferHandler)handler { self.handler = handler; }
@end

int main() {
    using namespace SotcEncoderTimes;
    @autoreleasepool {
        Device* device = [Device new];
        auto command = [&] {
            Command* cmd = [Command new];
            cmd.device = device;
            cmd.status = MTLCommandBufferStatusCompleted;
            return cmd;
        };
        auto sample = [](Command* cmd) { return Samples((id<MTLCommandBuffer>)cmd); };
        device.fail = YES;
        assert(!sample(command()) && allocated == 0 && failures == 1);
        device.fail = NO;
        for (unsigned i = 0; i < 4096; ++i) assert(!sample(command()));
        assert(device.requests == 1);
        NSMutableArray<Command*>* active = [NSMutableArray array];
        for (unsigned i = 0; i < MaxBuffers; ++i) {
            Command* cmd = command();
            auto* s = sample(cmd);
            assert(s && Next(s, "compute") == 0);
            [active addObject:cmd];
        }
        Command* overflow = command();
        assert(!sample(overflow) && !sample(overflow) && skipped == 4098);
        assert(device.requests == MaxBuffers + 1);
        for (Command* cmd in active) cmd.handler((id<MTLCommandBuffer>)cmd);
        assert(resolved == MaxBuffers && pool.size() == MaxBuffers);
        Command* reused = command();
        assert(sample(reused) && device.requests == MaxBuffers + 1);
        reused.status = MTLCommandBufferStatusError;
        reused.handler((id<MTLCommandBuffer>)reused);
        assert(allocated == MaxBuffers - 1 && pool.size() == allocated);
    }
}
