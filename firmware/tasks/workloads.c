#include "workload.h"

// Reproducible 16-bit input stream for the integer kernels.
static uint16_t next(uint16_t x) {
    x ^= x << 7;
    x ^= x >> 9;
    return x ^ (x << 8);
}

static uint16_t bitcnt(void) {
    // Generate the population counts for one byte in ROM.
    #define B2(n) n, n+1, n+1, n+2
    #define B4(n) B2(n), B2(n+1), B2(n+1), B2(n+2)
    #define B6(n) B4(n), B4(n+1), B4(n+1), B4(n+2)
    static const uint8_t bits[256] = {B6(0), B6(1), B6(1), B6(2)};
    #undef B6
    #undef B4
    #undef B2
    uint16_t count = 0, x = 0x1234;
    for (int i = 0; i < 32; ++i) {
        x = next(x);
        count += bits[x & 255] + bits[x >> 8];
    }
    return emit(0, count);
}

static uint16_t crc32(void) {
    volatile const char text[] = "123456789";
    // A byte is eight reflected shifts under polynomial 0xedb88320.
    // Combine the images of the eight unit bits to build the ROM table.
    #define C1(v) (v), (v)^0x77073096UL
    #define C2(v) C1(v), C1((v)^0xee0e612cUL)
    #define C3(v) C2(v), C2((v)^0x076dc419UL)
    #define C4(v) C3(v), C3((v)^0x0edb8832UL)
    #define C5(v) C4(v), C4((v)^0x1db71064UL)
    #define C6(v) C5(v), C5((v)^0x3b6e20c8UL)
    #define C7(v) C6(v), C6((v)^0x76dc4190UL)
    static const uint32_t table[256] = {C7(0), C7(0xedb88320UL)};
    #undef C7
    #undef C6
    #undef C5
    #undef C4
    #undef C3
    #undef C2
    #undef C1
    uint32_t crc = 0xffffffffUL;
    for (int i = 0; i < (int)sizeof(text)-1; ++i)
        crc = (crc >> 8) ^ table[(uint8_t)(crc ^ text[i])];
    crc = ~crc;
    return emit(emit(0, crc >> 16), crc);
}

// Restoring integer square root, two input bits per iteration.
static uint16_t math_kernel(void) {
    uint16_t sig = 0, x = 0x1234;
    for (int i = 0; i < 32; ++i) {
        x = next(x);
        uint16_t rem = x, root = 0;
        for (uint16_t bit = 0x4000; bit; bit >>= 2) {
            uint16_t trial = root + bit;
            root >>= 1;
            if (rem >= trial) {
                rem -= trial;
                root += bit;
            }
        }
        sig = emit(sig, root);
    }
    return sig;
}

static void sort(uint16_t *a, int lo, int hi) {
    // Small quicksort partitions fit in a short insertion pass.
    if (hi-lo < 8) {
        for (int p=lo+1; p<=hi; ++p) {
            uint16_t v=a[p];
            int j=p;
            while (j>lo && a[j-1]>v) { a[j]=a[j-1]; --j; }
            a[j]=v;
        }
        return;
    }
    int i = lo, j = hi;
    uint16_t pivot = a[(lo + hi) / 2];
    while (i <= j) {
        while (a[i] < pivot) ++i;
        while (a[j] > pivot) --j;
        if (i <= j) {
            uint16_t t = a[i];
            a[i++] = a[j];
            a[j--] = t;
        }
    }
    if (lo < j) sort(a, lo, j);
    if (i < hi) sort(a, i, hi);
}

static uint16_t qsort_kernel(void) {
    uint16_t sig = 0, x = 0x1234, a[32];
    for (int i = 0; i < 32; ++i) a[i] = x = next(x);
    sort(a, 0, 31);
    for (int i = 0; i < 32; ++i) sig = emit(sig, a[i]);
    return sig;
}

static uint16_t dijkstra(void) {
    // A directed graph with zero denoting an absent edge.
    static const uint8_t weight[8][8] = {
        {0,4,1,0,0,0,0,0}, {0,0,0,5,3,0,0,0},
        {0,2,0,8,0,7,0,0}, {0,0,0,0,0,0,2,6},
        {0,0,0,1,0,1,0,0}, {0,0,0,0,0,0,1,8},
        {0,0,0,0,0,0,0,3}, {2,0,0,0,0,0,0,0}
    };
    uint16_t dist[8], sig = 0;
    uint8_t done[8];
    for (int i = 0; i < 8; ++i) { dist[i] = 999; done[i] = 0; }
    dist[0] = 0;
    for (int i = 0; i < 8; ++i) {
        int u = -1;
        for (int v = 0; v < 8; ++v)
            if (!done[v] && (u < 0 || dist[v] < dist[u])) u = v;
        done[u] = 1;
        for (int v = 0; v < 8; ++v) {
            uint16_t w = weight[u][v];
            if (w && dist[u] + w < dist[v]) dist[v] = dist[u] + w;
        }
    }
    for (int i = 0; i < 8; ++i) sig = emit(sig, dist[i]);
    return sig;
}

static uint16_t patricia(void) {
    // Compressed binary prefix trie. Each branch stores its discriminating
    // bit, skipping common path bits. Queries use the high 16 bits of IPv4.
    static const struct {
        uint16_t prefix, mask, bit;
        uint8_t route, child[2];
    } trie[] = {
        {0x0000,0x0000,0x8000,1,{1,2}}, {0x0a00,0xff00,0x0002,2,{3,4}},
        {0x8000,0x8000,0x4000,0,{5,6}}, {0x0a05,0xffff,0,3,{0,0}},
        {0x0a06,0xffff,0,4,{0,0}}, {0xac10,0xfff0,0,7,{0,0}},
        {0xc000,0xff00,0x0080,5,{0,7}}, {0xc0a8,0xffff,0,6,{0,0}}
    };
    static const uint16_t query[] = {0x0a05,0x0a06,0x0a21,0xac1c,0xac20,0xc001,0xc0a8,0xffff};
    uint16_t sig = 0;
    for (int i = 0; i < 8; ++i) {
        int p = 0, match = 0;
        do {
            if ((query[i] & trie[p].mask) != trie[p].prefix) break;
            if (trie[p].route) match = trie[p].route;
            if (!trie[p].bit) break;
            p = trie[p].child[!!(query[i] & trie[p].bit)];
        } while (p);
        sig = emit(sig, match);
    }
    return sig;
}

static uint16_t search(void) {
    // Boyer-Moore-Horspool on a lowercase byte alphabet.
    static const char text[] = "solarenergyandthermalenergysharetheenergystore";
    static const char pattern[] = "energy";
    uint8_t skip[26];
    uint16_t sig = 0;
    const int length = sizeof(pattern) - 1;
    for (int i = 0; i < 26; ++i) skip[i] = length;
    for (int i = 0; i < length - 1; ++i) skip[pattern[i]-'a'] = length-1-i;
    for (unsigned i = 0; i + length < sizeof(text); i += skip[text[i+length-1]-'a']) {
        int n = length;
        while (n && pattern[n-1] == text[i+n-1]) --n;
        if (!n) sig = emit(sig, i);
    }
    return sig;
}

#ifndef INK_PAYLOAD
__asm__(".section .text.startup,\"ax\"\n"
        ".global _start\n_start:\n"
        "mov #__stack, r1\n"
        "mov #0x5a80, &0x0120\n"  // hold watchdog
        "call #dispatch\n"
        "jmp .\n.text");

#endif

void dispatch(void) {
    static uint16_t (*const task[])(void) = {
        bitcnt, crc32, math_kernel, qsort_kernel, dijkstra, patricia,
        aes, sha, fft, search, jpeg, gsm, convolution, sensing
    };
    uint16_t id = REG16(0x0190);
    REG16(0x0192) = (id && id <= sizeof(task)/sizeof(task[0])) ? task[id-1]() : 0xffff;
}
