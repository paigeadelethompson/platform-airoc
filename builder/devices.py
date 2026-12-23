# Device table for platform-airoc.  One entry per supported board.
# Values come from the BSP .mk / .btp in the BTSDK (single source of
# truth for flash layout) -- do not invent entries for chips whose
# baselib/BSP/minidriver are not in the SDK packages in platform.json.
#
# chip_for_path: baselib repo / COMPONENT_<chip> / internal/<chip>
# ds2: ConfigDS2Location from the .btp (builder previously used a wrong
#      hardcoded 0x540000 for 20819; .btp says 0x520A00)

DEVICES = {
    "cyw20819": {
        "chip": "20819",
        "chip_rev": "20819A1",
        "device": "CYW20819A1KFBG",
        "bsp": "CYW920819M2EVB-01",
        "baselib_pkg": "framework-airoc-20819a1",
        "bsp_pkg": "framework-airoc-bsp-20819",
        "minidriver": "minidriver-20819A1-uart-patchram.hex",
        "cpu": "cortex-m4",
        "ss": 0x500000, "vs": 0x500400, "ds": 0x501400, "ds2": 0x520A00,
        "flash_base": 0x500000, "flash_size": 0x40000,
        "sram_base": 0x200000, "sram_size": 0x28000,
        "ld_defs": ("FLASH0_BEGIN_ADDR=0x00500000 FLASH0_LENGTH=0x00040000 "
                    "SRAM_BEGIN_ADDR=0x00200000 SRAM_LENGTH=0x00028000 "
                    "PRAM_BEGIN_ADDR=0x00270400 PRAM_LENGTH=0x00003C00 "
                    "AON_AREA_END=0x00204574 ISTATIC_BEGIN=0x500C00 "
                    "ISTATIC_LEN=0x400 NUM_PATCH_ENTRIES=256"),
        "bdaddr": "20819A100000", "swdck":"WICED_P02","swdio":"WICED_P03",
    },
    "cyw20820": {
        # Same die as 20819 + integrated PA; CHIP=20819 in its BSP .mk,
        # but its own baselib (20820A1) and BSP.  Minidriver image is
        # byte-identical to 20819's in the SDK.
        "chip": "20819",
        "chip_rev": "20820A1",
        "device": "CYW20820A1KFBG",
        "bsp": "CYW920820M2EVB-01",
        "baselib_pkg": "framework-airoc-20820a1",
        "bsp_pkg": "framework-airoc-bsp-20820",
        "minidriver": "minidriver-20820A1-uart-patchram.hex",
        "cpu": "cortex-m4",
        "ss": 0x500000, "vs": 0x500400, "ds": 0x501400, "ds2": 0x520A00,
        "flash_base": 0x500000, "flash_size": 0x40000,
        "sram_base": 0x200000, "sram_size": 0x28000,
        "ld_defs": ("FLASH0_BEGIN_ADDR=0x00500000 FLASH0_LENGTH=0x00040000 "
                    "SRAM_BEGIN_ADDR=0x00200000 SRAM_LENGTH=0x00028000 "
                    "PRAM_BEGIN_ADDR=0x00270400 PRAM_LENGTH=0x00003C00 "
                    "AON_AREA_END=0x00204574 ISTATIC_BEGIN=0x500C00 "
                    "ISTATIC_LEN=0x400 NUM_PATCH_ENTRIES=256"),
        "extra_defines": ["CYW20819A1"],
        "bdaddr": "20820A100000", "swdck":"WICED_P02","swdio":"WICED_P03",
    },
    # Tier 1 (same HCI/minidriver/on-chip-flash flow), not hardware-tested.
    # DS layout from baselib .btp; 20719 Q40EVB preset in tools/btp differs
    # (VS 0x502000/DS 0x504000) -- verify against the BSP you use.
    "cyw20719": {
        "chip": "20719", "chip_rev": "20719B2", "device": "CYW20719B2",
        "bsp": "CYW920719B2Q40EVB-01",
        "baselib_pkg": "framework-airoc-20719b2",
        "bsp_pkg": "framework-airoc-bsp-20719",
        "minidriver": "CYW920719B2Q40EVB_01__minidriver.hex",
        "cpu": "cortex-m4",
        "ss": 0x500000, "vs": 0x501000, "ds": 0x503000, "ds2": 0x582000,
        "flash_base": 0x500000, "flash_size": 0x100000,
        "sram_base": 0x200000, "sram_size": 0x80000,
        "bdaddr": "20719B200000", "swdck": "WICED_P33", "swdio": "WICED_P34",
    },
    "cyw20721": {
        "chip": "20721", "chip_rev": "20721B2", "device": "CYW20721B2",
        "bsp": "CYW920721M2EVK-02",
        "baselib_pkg": "framework-airoc-20721b2",
        "bsp_pkg": "framework-airoc-bsp-20721",
        "minidriver": "CYW920721B2EVK_02__minidriver.hex",
        "cpu": "cortex-m4",
        "ss": 0x500000, "vs": 0x501000, "ds": 0x503000, "ds2": 0x582000,
        "flash_base": 0x500000, "flash_size": 0x100000,
        "sram_base": 0x200000, "sram_size": 0x80000,
        "bdaddr": "20721B200000", "swdck": "WICED_P05", "swdio": "WICED_P03",
    },
}
