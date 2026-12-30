#include <stdint.h>
#define __enable_interrupt() __asm__ volatile("eint")
#define __disable_interrupt() __asm__ volatile("dint; nop")
#define __bis_SR_register(x) __asm__ volatile("bis #0x18,r2")
void __dma_word_copy(void *,void *,unsigned int);
