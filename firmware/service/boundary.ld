/* Retain .nv only. Reserve the IRQ2 vector for the timer probe. */
ENTRY(_start)
MEMORY {
  RAM (rw)  : ORIGIN = 0x0200, LENGTH = 0x2000
  ROM (rx)  : ORIGIN = 0x8000, LENGTH = 0x7fe4
  IRQ2 (r) : ORIGIN = 0xffe4, LENGTH = 2
  RESET (r) : ORIGIN = 0xfffe, LENGTH = 2
}
SECTIONS {
  .text : { *(.text.startup) *(.text*) *(.rodata*) } > ROM
  .nv : { *(.nv_vars) } > RAM
  .data : { *(.data*) *(.bss*) *(COMMON) } > RAM
  .compare : { KEEP(*(.compare)) } > IRQ2
  __nv_end = ADDR(.nv) + SIZEOF(.nv);
  .reset : { SHORT(_start) } > RESET
  __stack = ORIGIN(RAM) + LENGTH(RAM);
}
