/* Minimal openMSP430 management paths. MMIO voltages in mV, budgets in 10 nJ. */
.section .text.startup,"ax"
.global _start
.equ RAIL, 0x0196
.equ BUDGET, 0x0198
.equ CONFIG, 0x019a
.equ READY, 0x019c

_start:
    mov #__stack, r1
    mov #0x5a80, &0x0120
    mov &RAIL, r12
    cmp #2500, r12
    jlo cold_low
    mov #1, r12
    jmp cold_end
cold_low:
    clr r12
cold_end:
    mov r12, &0x0192

    /* The selector starts on CALL decode, overlapping a RAM writeback.
       Keep the preceding fixture store distinct from the cold MMIO post. */
    mov #5, &0x0248
measure_select:
    call #select_mask
    bis #0x18, r2
    nop
    jmp .

/* Choose the smallest parallel bank subset at 23.50 uJ per bank. */
select_mask:
    mov &BUDGET, r12
    mov #1, r13
mask_loop:
    cmp #2351, r12
    jlo mask_done
    cmp #15, r13
    jeq invalid
    sub #2350, r12
    rla r13
    bis #1, r13
    jmp mask_loop
mask_done:
    mov r13, &CONFIG
    ret

invalid:
    mov #0xffff, &CONFIG
    ret

ready_irq:
    bit #1, &0x019e
    jz ready_exit
    mov #1, &0x019e
    mov #1, &READY
ready_exit:
    reti

.org 0x7fe4
.word ready_irq
