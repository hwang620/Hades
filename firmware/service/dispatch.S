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
    mov #2500, &TRIP_MV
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
    pop r12
irq_exit:
    reti

.org 0x7fe4
.word dispatch_irq
