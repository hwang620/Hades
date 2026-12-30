/* Single recurring thread, one word of persistent state. */
#include "ink.h"

void __dma_word_copy(void *src, void *dst, unsigned int words) {
    unsigned int *from = src, *to = dst;
    while (words--) *to++ = *from++;
}

/* Timer_A is modeled by the external replay. */
void __reboot_timers(void) {}
static unsigned int state[2];

static void *next(buffer_t *buf) {
    return next;
}

static void *entry(buffer_t *buf, void *event) {
    return next;
}

void start(void) {
    if (!*(volatile unsigned int *)0x0192) {
        isr_event_t event = {0};
        __scheduler_boot_init();
        __create_thread(1, entry, &state[0], &state[1], 2);
        __asm__ volatile(".global activate\nactivate:" ::: "memory");
        __SIGNAL_EVENT(1, &event);
    }
    __scheduler_run();
}
__asm__(".section .text.startup,\"ax\"\n.global _start\n_start:\nmov #__stack,r1\nmov #0x5a80,&0x120\ncall #start\njmp .\n.text");
