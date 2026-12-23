/* CY8C5868: 256K flash @0x0 (1024 rows x 256B, 4 arrays x 256 rows),
   64K SRAM @0x20000000.  Last flash row holds bootloadable metadata
   (last 64B) and is never part of the app image.
   Bootloadable placement comes from the builder defsyms
   __psoc5lp_app_offset / __psoc5lp_app_max_len (platformio.ini
   custom_psoc5lp_app_offset / custom_psoc5lp_app_max_len).
   Stock KitProg3 bootloader (CYW9BTM2BASE2): bootloader rows 0-49,
   app1 slot rows 50-535 => offset 0x3200, max len 0x1E600, sourced
   from stock kitprog3.cyacd (fw-loader kp-firmware). */
ENTRY(Reset_Handler)
__psoc5lp_app_offset = DEFINED(__psoc5lp_app_offset) ? __psoc5lp_app_offset : 0;
__psoc5lp_app_max_len = DEFINED(__psoc5lp_app_max_len) ? __psoc5lp_app_max_len : 256K - 256;
MEMORY {
  FLASH (rx)  : ORIGIN = __psoc5lp_app_offset, LENGTH = __psoc5lp_app_max_len
  RAM   (rwx) : ORIGIN = 0x20000000, LENGTH = 64K
}
_estack = ORIGIN(RAM) + LENGTH(RAM);
SECTIONS {
  .isr_vector : { KEEP(*(.isr_vector)) } > FLASH
  .text : { *(.text*) *(.rodata*) *(.init) *(.fini) } > FLASH
  .data : { _sdata = .; *(.data*) _edata = .; } > RAM AT > FLASH
  _sidata = LOADADDR(.data);
  .bss : { _sbss = .; *(.bss*) *(COMMON) _ebss = .; } > RAM
  /DISCARD/ : { *(.note*) *(.comment) *(.ARM.exidx*) *(.ARM.extab*) }
  ASSERT(ORIGIN(FLASH) % 256 == 0, "app offset must be flash-row aligned")
  ASSERT(ORIGIN(FLASH) + LENGTH(FLASH) <= 256K - 256,
         "app image overlaps bootloadable metadata row")
}
