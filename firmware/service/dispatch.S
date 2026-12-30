/* Retained MCU dispatch. The host supplies a task ID; IRQ2
   signals a latched comparator event. No application code runs here. */
.section .text.startup,"ax"
.global _start
.equ TASK_ID, 0x0190
.equ RAIL_MV, 0x0196
.equ POST,    0x019c
.equ STATUS,  0x019e
.equ CURRENT, 0x0200
.equ TRIP_MV, 0x0202

_start:
    mov #__stack, r1
    mov #0x5a80, &0x0120
configure:
    mov &TASK_ID, &CURRENT
#ifdef RECHECK
#ifndef TRIP_LEVEL
#define TRIP_LEVEL 2500
#endif
    mov #TRIP_LEVEL, &TRIP_MV
#endif
#ifdef TIMER_ADAPTER
    /* Replay exposes a compare value and timer control word via MMIO. */
    .equ TIMER_CTL, 0x0180
    .equ TIMER_CCR, 0x0182
    .equ TIMER_PERIOD, 0x0184
    mov &TIMER_PERIOD, &TIMER_CCR
    mov #0x214, &TIMER_CTL
#endif
sleep:
    bis #0x18, r2
    nop
    jmp .

dispatch_irq:
    push r12
service:
    bit #1, &STATUS
    jz restore
#if defined(TIMER_ADAPTER) && !defined(FREE_RUN)
    mov #0, &TIMER_CTL
#endif
    mov #1, &STATUS
#ifdef RECHECK
    mov &RAIL_MV, r12
    cmp &TRIP_MV, r12
    jlo restore
#endif
    mov &CURRENT, r12
    tst r12
    jz restore
    cmp #15, r12
    jhs restore
    mov r12, &POST
restore:
#if defined(TIMER_ADAPTER) && !defined(FREE_RUN)
    mov &TIMER_PERIOD, &TIMER_CCR
    mov #0x214, &TIMER_CTL
#endif
    pop r12
irq_exit:
    reti

.org 0x7fe4
.word dispatch_irq
