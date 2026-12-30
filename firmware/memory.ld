/* Stack-only freestanding image. The openMSP430 maps peripherals below RAM. */
ENTRY(_start)
MEMORY {
  RAM (rw)  : ORIGIN = 0x0200, LENGTH = 0x2000
  ROM (rx)  : ORIGIN = 0x8000, LENGTH = 0x7ffe
  RESET (r) : ORIGIN = 0xfffe, LENGTH = 2
}
SECTIONS {
  .text : { *(.text.startup) *(.text*) *(.rodata*) } > ROM
  .data : { *(.data*) *(.bss*) *(COMMON) } > RAM
  .reset : { SHORT(_start) } > RESET
  ASSERT(SIZEOF(.data) == 0, "boot code assumes no globals in RAM")
  __stack = ORIGIN(RAM) + LENGTH(RAM);
}
