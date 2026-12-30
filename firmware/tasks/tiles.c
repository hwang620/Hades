// Two bounded regions. The host runtime owns persistence of the progress words.
#include "workload.h"

uint16_t convolution(void) {
    uint16_t sig = 0;
    // Materialize input once. Volatile reads preserve all output work at -O3.
    volatile int8_t pixels[36];
    for (int i=0, p=11; i<36; ++i) {
        pixels[i] = p-15;
        p += 17;
        if (p >= 31) p -= 31;
    }
    for (int r=0; r<4; ++r) {
        for (int c=0; c<4; ++c) {
            // Separable Sobel stencil. Skip the zero column.
            const volatile int8_t *p = &pixels[r*6+c];
            int sum = (p[0]-p[2]) + 2*(p[6]-p[8]) + (p[12]-p[14]);
            sig = emit(sig, sum>0 ? sum : 0);
        }
        sig = emit(sig, r+1);  // next output row
    }
    return sig;
}

uint16_t sensing(void) {
    uint16_t sig=0, feature[4];
    volatile int8_t samples[32];
    for (int i=0, p=9; i<32; ++i) {
        samples[i] = p-50;
        p += 37;
        if (p >= 101) p -= 101;
    }
    for (int i=0; i<4; ++i) {
        unsigned sum=0;
        for (int j=0; j<8; ++j) {
            int x = samples[i*8+j];
            sum += x*x;
        }
        feature[i]=sum/8;
        sig = emit(sig, feature[i]);
        sig = emit(sig, (1u<<(i+1))-1);  // committed feature footprint
    }
    return emit(sig, feature[0]+feature[3] > feature[1]+feature[2]);
}
