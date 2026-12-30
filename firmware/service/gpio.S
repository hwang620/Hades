/* Foreground GPIO writes. Each word in RAM is already a valid four-bit
   output latch image. Initializing and sweeping it is test setup only. */
.section .text.startup,"ax"
.global _start
.equ CURRENT, 0x0200
.equ CONFIG,  0x019a

_start:
    mov #__stack, r1
    mov #0x5a80, &0x0120
    clr r13
fixture:
    mov r13, &CURRENT
measure_mask:
    call #program_mask
after_mask:
    inc r13
    cmp #16, r13
    jlo fixture

/* Independent register delay. The foreground is clocked throughout.
   At 8 MHz the target is 8191 clocks. No GPIO operation is repeated. */
wait_begin:
    mov #2729, r12
count:
    dec r12
    jnz count
    nop
    nop
wait_end:
    bis #0x18, r2
    nop
    jmp .

program_mask:
    mov &CURRENT, &CONFIG
return_mask:
    ret
