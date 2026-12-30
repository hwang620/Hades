/* One completed instance is a committed sequence and result signature. */
#include "ink.h"
#include <stddef.h>
#include "../tasks/workload.h"

void dispatch(void);
typedef struct { uint16_t seq, sig; } record;
static __nv record journal[2];

void __dma_word_copy(void *src, void *dst, unsigned int words) {
    unsigned int *from=src, *to=dst;
    while (words--) *to++=*from++;
}
void __reboot_timers(void) {}

static void *run_task(buffer_t *buf) {
    volatile record *work=(record *)buf;
    dispatch();
    work->sig=REG16(0x0192);
    work->seq++;
    return run_task;
}

static void *entry(buffer_t *buf, void *event) {
    return run_task;
}

void start(void) {
    __asm__ volatile(".global idx_offset, state_offset\n"
                     ".equ idx_offset,%c0\n.equ state_offset,%c1"
                     :: "i"(sizeof(thread_t)+offsetof(thread_t,buffer.idx)),
                        "i"(sizeof(thread_t)+offsetof(thread_t,state)));
    if (!REG16(0x0198)) {
        isr_event_t event={0};
        __scheduler_boot_init();
        __create_thread(1,entry,&journal[0],&journal[1],sizeof(record));
        __SIGNAL_EVENT(1,&event);
    }
    __scheduler_run();
}
__asm__(".section .text.startup,\"ax\"\n.global _start\n_start:\nmov #__stack,r1\nmov #0x5a80,&0x120\ncall #start\njmp .\n.text");
