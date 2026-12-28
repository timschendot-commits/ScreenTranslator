// Feed a real CVPixelBuffer through the exact ScreenCaptureKit output delegate.
// No screen recording permission or live desktop is needed.
#import "Screen.m"
#include <assert.h>

int main(void) {
    @autoreleasepool {
        STFeed *feed=[STFeed new];
        feed.x=5;
        feed.y=9;
        feed.width=128;
        feed.height=80;
        CVPixelBufferRef pixel=NULL;
        assert(CVPixelBufferCreate(NULL,128,80,kCVPixelFormatType_32BGRA,NULL,&pixel)==kCVReturnSuccess);
        CVPixelBufferLockBaseAddress(pixel,0);
        memset(CVPixelBufferGetBaseAddress(pixel),77,CVPixelBufferGetBytesPerRow(pixel)*80);
        CVPixelBufferUnlockBaseAddress(pixel,0);
        CMVideoFormatDescriptionRef format=NULL;
        assert(CMVideoFormatDescriptionCreateForImageBuffer(NULL,pixel,&format)==noErr);
        CMSampleBufferRef sample=NULL;
        CMSampleTimingInfo timing={CMTimeMake(1,30),kCMTimeZero,kCMTimeInvalid};
        assert(CMSampleBufferCreateReadyWithImageBuffer(NULL,pixel,format,&timing,&sample)==noErr);
        [feed acceptScreenFrame:sample];
        uint8_t dst[96][144][4]={0};
        NSArray *pack=@[feed];
        assert(st_read((__bridge void *)pack,(uint8_t *)dst,144*4)==1);
        assert(dst[9][5][0]==77 && dst[88][132][3]==77);
        assert(dst[8][5][0]==0 && dst[89][132][3]==0 && dst[9][133][0]==0);
        assert(st_read((__bridge void *)pack,(uint8_t *)dst,144*4)==0);
        CMSampleBufferInvalidate(sample);
        [feed acceptScreenFrame:sample];
        assert(st_read((__bridge void *)pack,(uint8_t *)dst,144*4)==0);
        feed.failed=YES;
        assert(st_read((__bridge void *)pack,(uint8_t *)dst,144*4)==-1);
        CFRelease(sample);
        CFRelease(format);
        CVPixelBufferRelease(pixel);
        NSLog(@"Frame, stride, offsets and single delivery OK");
    }
    return 0;
}
