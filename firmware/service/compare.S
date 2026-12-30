/* A latched CCR0 compare is acknowledged on vector acceptance.
   Rail input via the testbench mailbox, result posted to the trace. */
.section .text
.global timer_isr
timer_isr:
    push r12
    mov &0x196, r12
    cmp #2600, r12
    jlo denied
    mov #1, &0x19c
    jmp leave
denied:
    mov #0, &0x19c
leave:
    pop r12
    reti
.section .compare,"a"
.word timer_isr
