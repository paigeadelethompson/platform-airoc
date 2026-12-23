/* Default platform pin definitions for platform-airoc.
 *
 * ModusToolbox generates these arrays from the BSP design.modus via
 * Device Configurator (cycfg_pins.c).  Without ModusToolbox, this
 * file provides the same symbols from the BSP wiced_platform.h pin
 * macros.  Override by providing your own definitions in src/ and
 * setting custom_airoc_platform_pins = none, or point it at your file.
 */
#include "wiced_platform.h"

#ifdef WICED_GPIO_PIN_LED_1

static wiced_bt_gpio_numbers_t led1_pin = WICED_GPIO_PIN_LED_1;
#ifdef WICED_GPIO_PIN_LED_2
static wiced_bt_gpio_numbers_t led2_pin = WICED_GPIO_PIN_LED_2;
#endif
static wiced_bt_gpio_numbers_t button1_pin = WICED_GPIO_PIN_BUTTON_1;

wiced_platform_gpio_t platform_gpio_pins[] = {
    {WICED_PUART_TXD, WICED_UART_2_TXD},
    {WICED_PUART_RXD, WICED_UART_2_RXD},
};
size_t platform_gpio_pin_count =
    sizeof(platform_gpio_pins) / sizeof(platform_gpio_pins[0]);

wiced_platform_led_config_t platform_led[] = {
    {&led1_pin, GPIO_OUTPUT_ENABLE, LED_STATE_OFF},
#ifdef WICED_GPIO_PIN_LED_2
    {&led2_pin, GPIO_OUTPUT_ENABLE, LED_STATE_OFF},
#endif
};
size_t led_count = sizeof(platform_led) / sizeof(platform_led[0]);

wiced_platform_button_config_t platform_button[] = {
    {&button1_pin, GPIO_INPUT_ENABLE | GPIO_PULL_UP, GPIO_PIN_OUTPUT_HIGH,
     BTN_PRESSED},
};
size_t button_count = sizeof(platform_button) / sizeof(platform_button[0]);

wiced_platform_gpio_config_t platform_gpio[] = {
    {&button1_pin, GPIO_INPUT_ENABLE | GPIO_PULL_UP, GPIO_PIN_OUTPUT_HIGH},
};
size_t gpio_count = 0;

#endif /* WICED_GPIO_PIN_LED_1 */

/* ModusToolbox Device Configurator generates init_cycfg_all() in
 * cycfg_pins.c; some baselibs (20835/20735) call it from
 * wiced_platform_init().  Weak stub: override by providing your own
 * (custom_airoc_platform_pins or src/) if you need real pin init. */
__attribute__((weak)) void init_cycfg_all(void) {}
