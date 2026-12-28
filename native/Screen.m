// ScreenCaptureKit, window geometry and two registered shortcuts for macOS.
#import <AppKit/AppKit.h>
#import <Carbon/Carbon.h>
#import <ScreenCaptureKit/ScreenCaptureKit.h>
#import <CoreMedia/CoreMedia.h>
#import <CoreVideo/CoreVideo.h>
#import <unistd.h>

typedef struct { uint32_t id; int x,y,w,h; } STWindow;

bool st_authorized(bool request) {
    if (CGPreflightScreenCaptureAccess()) return true;
    return request && CGRequestScreenCaptureAccess();
}

// Geometry only. Do not read or retain window titles.
int st_windows(STWindow *out, int capacity, uint32_t *active) {
    @autoreleasepool {
        int count = 0;
        *active = 0;
        pid_t pid = [NSWorkspace sharedWorkspace].frontmostApplication.processIdentifier;
        NSArray *windows = CFBridgingRelease(CGWindowListCopyWindowInfo(
            kCGWindowListOptionOnScreenOnly|kCGWindowListExcludeDesktopElements, kCGNullWindowID));
        for (NSDictionary *w in windows) {
            if (count >= capacity) break;
            pid_t owner = [w[(id)kCGWindowOwnerPID] intValue];
            if (owner == getpid() || [w[(id)kCGWindowAlpha] doubleValue] < .05) continue;
            int layer = [w[(id)kCGWindowLayer] intValue];
            if (layer < 0 || layer > 25) continue;
            CGRect r;
            if (!CGRectMakeWithDictionaryRepresentation((__bridge CFDictionaryRef)w[(id)kCGWindowBounds],&r))
                continue;
            r = CGRectIntegral(r);
            if (r.size.width < 8 || r.size.height < 8) continue;
            uint32_t number = [w[(id)kCGWindowNumber] unsignedIntValue];
            if (!*active && layer==0 && owner==pid) *active=number;
            out[count++] = (STWindow){number,(int)r.origin.x,(int)r.origin.y,
                                      (int)r.size.width,(int)r.size.height};
        }
        return count;
    }
}

// Retain at most the newest buffer for each intersecting display. Never
// enqueue work on the UI thread or compose the app's own windows.
@interface STFeed : NSObject <SCStreamOutput,SCStreamDelegate> {
    CVPixelBufferRef latest;
    uint64_t sequence, copied;
}
@property (strong) SCStream *stream;
@property (atomic) BOOL failed;
@property (nonatomic) int x,y,width,height;
- (void)acceptScreenFrame:(CMSampleBufferRef)sample;
- (int)copyTo:(uint8_t *)dst stride:(int)stride;
- (void)close;
@end

@implementation STFeed
- (void)stream:(SCStream *)stream didStopWithError:(NSError *)error { self.failed=YES; }
- (void)stream:(SCStream *)stream didOutputSampleBuffer:(CMSampleBufferRef)sample
        ofType:(SCStreamOutputType)type {
    if (type==SCStreamOutputTypeScreen) [self acceptScreenFrame:sample];
}
- (void)acceptScreenFrame:(CMSampleBufferRef)sample {
    if (!CMSampleBufferIsValid(sample)) return;
    CFArrayRef array=CMSampleBufferGetSampleAttachmentsArray(sample,false);
    if (array && CFArrayGetCount(array)) {
        NSDictionary *info=(__bridge NSDictionary *)CFArrayGetValueAtIndex(array,0);
        if ([info[SCStreamFrameInfoStatus] integerValue]!=SCFrameStatusComplete) return;
    }
    CVPixelBufferRef buf=CMSampleBufferGetImageBuffer(sample);
    if (!buf || CVPixelBufferGetWidth(buf)<self.width || CVPixelBufferGetHeight(buf)<self.height ||
        CVPixelBufferGetPixelFormatType(buf)!=kCVPixelFormatType_32BGRA) return;
    @synchronized(self) {
        if (latest) CVPixelBufferRelease(latest);
        latest=CVPixelBufferRetain(buf);
        sequence++;
    }
}
- (int)copyTo:(uint8_t *)dst stride:(int)stride {
    CVPixelBufferRef buf;
    @synchronized(self) {
        if (self.failed) return -1;
        if (!latest || copied==sequence) return 0;
        buf=CVPixelBufferRetain(latest);
        copied=sequence;
    }
    if (CVPixelBufferLockBaseAddress(buf,kCVPixelBufferLock_ReadOnly)!=kCVReturnSuccess) {
        CVPixelBufferRelease(buf);
        return -1;
    }
    const uint8_t *src=CVPixelBufferGetBaseAddress(buf);
    size_t row=CVPixelBufferGetBytesPerRow(buf);
    uint8_t *start=dst+self.y*stride+self.x*4;
    for (int i=0;i<self.height;++i) memcpy(start+i*stride,src+i*row,self.width*4);
    CVPixelBufferUnlockBaseAddress(buf,kCVPixelBufferLock_ReadOnly);
    CVPixelBufferRelease(buf);
    return 1;
}
- (void)close {
    SCStream *stream=self.stream;
    self.stream=nil;
    [stream stopCaptureWithCompletionHandler:^(NSError *error){}];
    [stream removeStreamOutput:self type:SCStreamOutputTypeScreen error:NULL];
}
- (void)dealloc {
    if (latest) CVPixelBufferRelease(latest);
}
@end

void *st_open(int x,int y,int width,int height) {
    @autoreleasepool {
        if (!CGPreflightScreenCaptureAccess() || width<=0 || height<=0) return NULL;
        dispatch_semaphore_t wait=dispatch_semaphore_create(0);
        __block SCShareableContent *list=nil;
        [SCShareableContent getShareableContentExcludingDesktopWindows:NO
            onScreenWindowsOnly:NO completionHandler:^(SCShareableContent *content,NSError *error) {
                list=content;
                dispatch_semaphore_signal(wait);
            }];
        if (dispatch_semaphore_wait(wait,dispatch_time(DISPATCH_TIME_NOW,6*NSEC_PER_SEC))!=0 || !list)
            return NULL;
        SCRunningApplication *own=nil;
        for (SCRunningApplication *app in list.applications) {
            if (app.processID==getpid()) {own=app; break;}
        }
        if (!own) return NULL;
        CGRect target=CGRectMake(x,y,width,height);
        NSMutableArray<STFeed *> *feeds=[NSMutableArray array];
        dispatch_queue_t output=dispatch_queue_create("screen.frames",DISPATCH_QUEUE_SERIAL);
        for (SCDisplay *display in list.displays) {
            CGRect bounds=CGDisplayBounds(display.displayID);
            CGRect rect=CGRectIntersection(target,bounds);
            if (CGRectIsNull(rect) || CGRectIsEmpty(rect)) continue;
            STFeed *feed=[STFeed new];
            feed.x=(int)(rect.origin.x-x);
            feed.y=(int)(rect.origin.y-y);
            feed.width=(int)rect.size.width;
            feed.height=(int)rect.size.height;
            SCContentFilter *filter=[[SCContentFilter alloc] initWithDisplay:display
                excludingApplications:@[own] exceptingWindows:@[]];
            SCStreamConfiguration *config=[SCStreamConfiguration new];
            config.sourceRect=CGRectOffset(rect,-bounds.origin.x,-bounds.origin.y);
            // Logical points align with Qt on both standard and Retina displays.
            config.width=feed.width;
            config.height=feed.height;
            config.pixelFormat=kCVPixelFormatType_32BGRA;
            config.showsCursor=NO;
            config.capturesAudio=NO;
            config.queueDepth=3;
            config.minimumFrameInterval=CMTimeMake(1,30);
            feed.stream=[[SCStream alloc] initWithFilter:filter configuration:config delegate:feed];
            NSError *error=nil;
            if (![feed.stream addStreamOutput:feed type:SCStreamOutputTypeScreen
                   sampleHandlerQueue:output error:&error]) {
                for (STFeed *v in feeds) [v close];
                return NULL;
            }
            [feeds addObject:feed];
            [feed.stream startCaptureWithCompletionHandler:^(NSError *error) {
                if (error) feed.failed=YES;
            }];
        }
        if (!feeds.count) return NULL;
        return (__bridge_retained void *)feeds;
    }
}

int st_read(void *context,uint8_t *dst,int stride) {
    @autoreleasepool {
        int updated=0;
        for (STFeed *v in (__bridge NSArray *)context) {
            int change=[v copyTo:dst stride:stride];
            if (change<0) return -1;
            updated|=change;
        }
        return updated;
    }
}

void st_close(void *context) {
    @autoreleasepool {
        NSArray *feeds=(__bridge_transfer NSArray *)context;
        for (STFeed *v in feeds) [v close];
    }
}

typedef void (*STCallback)(uint32_t);
static EventHandlerRef handler=NULL;
static STCallback callback=NULL;
static const OSType signature=0x5354524E;

static OSStatus keyPressed(EventHandlerCallRef next,EventRef event,void *unused) {
    EventHotKeyID info={0,0};
    if (GetEventParameter(event,kEventParamDirectObject,typeEventHotKeyID,NULL,sizeof(info),
                          NULL,&info)!=noErr || info.signature!=signature || !callback)
        return eventNotHandledErr;
    callback(info.id);
    return noErr;
}

bool st_keys(STCallback fn) {
    callback=fn;
    if (handler) {RemoveEventHandler(handler);handler=NULL;}
    if (!fn) return true;
    EventTypeSpec type={kEventClassKeyboard,kEventHotKeyPressed};
    return InstallEventHandler(GetApplicationEventTarget(),keyPressed,1,&type,NULL,&handler)==noErr;
}

void *st_bind(uint32_t code,uint32_t flags,uint32_t identifier) {
    EventHotKeyRef ref=NULL;
    EventHotKeyID identity={signature,identifier};
    if (RegisterEventHotKey(code,flags,identity,GetApplicationEventTarget(),0,&ref)!=noErr)
        return NULL;
    return ref;
}

void st_unbind(void *ref) {
    if (ref) UnregisterEventHotKey((EventHotKeyRef)ref);
}
