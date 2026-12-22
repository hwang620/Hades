#pragma once
#include <stdint.h>

#define REG16(a) (*(volatile uint16_t *)(a))

// Expose each result word to the independent testbench. TASK_DONE carries
// the rolling signature, so every output contributes to the execution result.
static inline uint16_t emit(uint16_t signature, uint16_t word) {
    REG16(0x0194) = word;
    return ((signature << 5) | (signature >> 11)) ^ word;
}

uint16_t aes(void);
uint16_t sha(void);
uint16_t fft(void);
uint16_t jpeg(void);
uint16_t gsm(void);
uint16_t convolution(void);
uint16_t sensing(void);
