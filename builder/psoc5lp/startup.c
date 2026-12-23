/* Minimal Cortex-M3 startup for PSoC 5LP, no Creator cy_boot.
   Bootloadable: the stock bootloader launches the app via the
   metadata start-routine address (Reset_Handler) after scheduling
   across a software reset; the flash vector table sits at the app
   offset (custom_psoc5lp_app_offset, row-aligned) and Reset_Handler
   points VTOR at it so SysTick/exceptions use the app table, not the
   bootloader's table at 0.  NOTE: does not run cyfitter UDB/clock
   config - see bridge docs. */
#include <stdint.h>
extern uint32_t _estack, _sidata, _sdata, _edata, _sbss, _ebss;
extern const void *vector_table[];
int main(void);
void Reset_Handler(void) {
  /* SCB->VTOR = app vector table (0xE000ED08).  Alignment: app offset
     is a 256-byte flash row multiple, satisfying VTOR alignment for
     this 16-entry table. */
  *(volatile uint32_t *)0xE000ED08u = (uint32_t)vector_table;
  __asm volatile ("dsb\n\tisb" ::: "memory");
  uint32_t *s = &_sidata, *d = &_sdata;
  while (d < &_edata) *d++ = *s++;
  for (d = &_sbss; d < &_ebss; d++) *d = 0;
  main();
  for (;;) {}
}
static void Default_Handler(void) { for (;;) {} }
extern void SysTick_Handler(void);
__attribute__((section(".isr_vector"), used, aligned(256)))
const void *vector_table[] = {
  &_estack, Reset_Handler, Default_Handler, Default_Handler,
  Default_Handler, Default_Handler, Default_Handler, 0, 0, 0, 0,
  Default_Handler, Default_Handler, 0, Default_Handler, SysTick_Handler,
};
