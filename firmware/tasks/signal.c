#include "workload.h"

// The signed 16x16 hardware multiplier is built into openMSP430.
static inline int32_t mul(int16_t x, int16_t y) {
    REG16(0x0132) = x;
    REG16(0x0138) = y;
    uint16_t lo = REG16(0x013a);
    return (int32_t)(((uint32_t)REG16(0x013c) << 16) | lo);
}

// Keep a dot product in the multiplier's signed 32-bit accumulator.
// All task kernels run with interrupts disabled.
static inline void begin_sum(int16_t x, int16_t y) {
    REG16(0x0132) = x;
    REG16(0x0138) = y;
}

static inline void add_product(int16_t x, int16_t y) {
    REG16(0x0136) = x;
    REG16(0x0138) = y;
}

static inline int32_t read_sum(void) {
    uint16_t lo = REG16(0x013a);
    return (int32_t)(((uint32_t)REG16(0x013c) << 16) | lo);
}

// The fixed 16-point FFT has only two trivial rotations (1 and -i).
// Generate all four stages at compile time. Inputs remain live RAM reads.
static inline __attribute__((always_inline))
void butterfly(int16_t *re, int16_t *im, int a, int b, int k) {
    static const int16_t cos16[] = {16384,15137,11585,6270,0,-6270,-11585,-15137};
    static const int16_t sin16[] = {0,-6270,-11585,-15137,-16384,-15137,-11585,-6270};
    int16_t x, y;
    if (k == 0) { x = re[b]; y = im[b]; }
    else if (k == 4) { x = im[b]; y = -re[b]; }
    else {
        begin_sum(re[b], cos16[k]);
        add_product(im[b], -sin16[k]);
        x = (read_sum()+8192) >> 14;
        begin_sum(re[b], sin16[k]);
        add_product(im[b], cos16[k]);
        y = (read_sum()+8192) >> 14;
    }
    re[b] = re[a] - x; im[b] = im[a] - y;
    re[a] += x; im[a] += y;
}

uint16_t fft(void) {
    static const uint8_t reverse[16] = {0,8,4,12,2,10,6,14,1,9,5,13,3,11,7,15};
    volatile int16_t input[16];
    int16_t re[16], im[16];
    for (int i = 0; i < 16; ++i) input[i] = ((i * 113) & 511) - 256;
    for (int i = 0; i < 16; ++i) {
        re[i] = input[reverse[i]];
        im[i] = 0;
    }
    #define STAGE(h) do { \
        for (int i = 0; i < 16; i += 2*(h)) \
            for (int j = 0; j < (h); ++j) \
                butterfly(re, im, i+j, i+j+(h), j*(8/(h))); \
    } while (0)
    STAGE(1);
    STAGE(2);
    STAGE(4);
    STAGE(8);
    #undef STAGE
    uint16_t sig = 0;
    for (int i = 0; i < 16; ++i) sig = emit(emit(sig, re[i]), im[i]);
    return sig;
}

// Q12 coefficients scaled by 16 fit in signed 16 bits. The high word
// gives the floor of the Q16 sum, and bit 15 rounds it to nearest.
static inline int16_t rounded(void) {
    uint16_t lo = REG16(0x013a);
    return (int16_t)REG16(0x013c) + (lo >> 15);
}

static void dct(const int16_t *src, int16_t *dst) {
    static const int16_t odd[4][4] = {
        {2009,1703,1138,400}, {1703,-400,-2009,-1138},
        {1138,-2009,400,1703}, {400,-1138,1703,-2009}
    };
    for (int row = 0; row < 8; ++row, src += 8) {
        int16_t a = src[0]+src[7], b = src[1]+src[6];
        int16_t c = src[2]+src[5], d = src[3]+src[4];
        // The even rows only need six products after folding twice.
        begin_sum((a+d)+(b+c), 1448*16);
        dst[row] = rounded();
        begin_sum((a+d)-(b+c), 1448*16);
        dst[32+row] = rounded();
        begin_sum(a-d, 1892*16);
        add_product(b-c, 784*16);
        dst[16+row] = rounded();
        begin_sum(a-d, 784*16);
        add_product(b-c, -1892*16);
        dst[48+row] = rounded();
        a = src[0]-src[7]; b = src[1]-src[6];
        c = src[2]-src[5]; d = src[3]-src[4];
        #pragma GCC unroll 4
        for (int k = 0; k < 4; ++k) {
            begin_sum(a, odd[k][0]*16);
            add_product(b, odd[k][1]*16);
            add_product(c, odd[k][2]*16);
            add_product(d, odd[k][3]*16);
            dst[(2*k+1)*8+row] = rounded();
        }
    }
}

// For 0 <= z < 65536, floor(z * floor(65536/d) / 65536) is at most
// one below the exact quotient. The remainder check restores exactness.
static uint16_t quantize(uint16_t z, uint16_t d, uint16_t reciprocal) {
    REG16(0x0130) = z;
    REG16(0x0138) = reciprocal;
    uint16_t quotient = REG16(0x013c);
    REG16(0x0130) = quotient;
    REG16(0x0138) = d;
    return quotient + (z - REG16(0x013a) >= d);
}

uint16_t jpeg(void) {
    #define Q(d) {d,65536UL/(d)}
    static const uint16_t q[64][2] = {
        Q(16),Q(11),Q(10),Q(16),Q(24),Q(40),Q(51),Q(61),
        Q(12),Q(12),Q(14),Q(19),Q(26),Q(58),Q(60),Q(55),
        Q(14),Q(13),Q(16),Q(24),Q(40),Q(57),Q(69),Q(56),
        Q(14),Q(17),Q(22),Q(29),Q(51),Q(87),Q(80),Q(62),
        Q(18),Q(22),Q(37),Q(56),Q(68),Q(109),Q(103),Q(77),
        Q(24),Q(35),Q(55),Q(64),Q(81),Q(104),Q(113),Q(92),
        Q(49),Q(64),Q(78),Q(87),Q(103),Q(121),Q(120),Q(101),
        Q(72),Q(92),Q(95),Q(98),Q(112),Q(100),Q(103),Q(99)
    };
    #undef Q
    int16_t block[64], tmp[64];
    for (int i = 0; i < 64; ++i) block[i] = ((i*37 + (i/8)*13) & 255) - 128;
    dct(block, tmp);
    dct(tmp, block);
    uint16_t sig = 0;
    for (int i = 0; i < 64; ++i) {
        int x = block[i];
        int level = quantize((x < 0 ? -x : x) + q[i][0]/2, q[i][0], q[i][1]);
        sig = emit(sig, x < 0 ? -level : level);
    }
    return sig;
}

// GSM 06.10, sections 5.2.13-15. One 40-sample residual subframe with
// bounded amplitudes, so weighting and energy arithmetic never saturate.
uint16_t gsm(void) {
    static const int16_t inverse[] = {29128,26215,23832,21846,20165,18725,17476,16384};
    int16_t wt[50], x[40];
    for (int i = 0; i < 5; ++i) wt[i] = wt[45+i] = 0;
    for (int i = 0; i < 40; ++i) wt[5+i] = ((i * 347) & 4095) - 2048;
    for (int i = 0; i < 40; ++i) {
        // Scale Q13 to Q15 and recover two result bits from the low word.
        begin_sum(wt[i]+wt[i+10], -134*4);
        add_product(wt[i+1]+wt[i+9], -374*4);
        add_product(wt[i+3]+wt[i+7], 2054*4);
        add_product(wt[i+4]+wt[i+6], 5741*4);
        uint16_t lo = REG16(0x013a);
        int16_t hi = REG16(0x013c);
        x[i] = wt[i+5] + 2*hi + (lo >= 0x4000) + (lo >= 0xc000);
    }
    int grid = 0;
    int32_t best = 0;
    for (int m = 0; m < 4; ++m) {
        int16_t first = x[m] >> 2;
        begin_sum(first, first);
        for (int i = m+3; i < m+39; i += 3) {
            int16_t y = x[i] >> 2;
            add_product(y, y);
        }
        int32_t energy = read_sum();
        if (energy > best) { grid = m; best = energy; }
    }
    int peak = 0, exp = 0;
    for (int i = grid; i < grid+39; i += 3) {
        int y = x[i] < 0 ? -x[i] : x[i];
        if (y > peak) peak = y;
    }
    for (int v = peak >> 9; v; v >>= 1) ++exp;
    int code = (peak >> (exp+5)) + 8*exp;
    int mant = code - 8*exp;
    while (mant < 8) { mant = 2*mant + 1; --exp; }
    uint16_t sig = emit(emit(0, grid), code);
    for (int i = grid; i < grid+39; i += 3) {
        int16_t scaled = (uint16_t)x[i] << (6-exp);
        sig = emit(sig, 4 + (mul(scaled,inverse[mant-8]) >> 27));
    }
    return sig;
}
