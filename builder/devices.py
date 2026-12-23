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
        "minidriver_rel": "platforms/minidriver.hex",
        "cgs": ["internal/20719B2/patches/patch.cgs", "platforms/platform.cgs"],
        "cpu": "cortex-m4",
        "ss": 0x500000, "vs": 0x501000, "ds": 0x503000, "ds2": 0x582000,
        "flash_base": 0x500000, "flash_size": 0x100000,
        "sram_base": 0x200000, "sram_size": 0x80000,
        "ld_defs": ("FLASH0_BEGIN_ADDR=0x00500000 FLASH0_LENGTH=0x00100000 "
                    "SRAM_BEGIN_ADDR=0x00200000 SRAM_LENGTH=0x00070000 "
                    "PRAM_BEGIN_ADDR=0x00270000 PRAM_LENGTH=0x00010000 "
                    "AON_AREA_END=0x00284000 ISTATIC_BEGIN=0x500C00 "
                    "ISTATIC_LEN=0x400 NUM_PATCH_ENTRIES=256"),
        "bdaddr": "20719B200000", "swdck": "WICED_P33", "swdio": "WICED_P34",
    },
    "cyw20721": {
        "chip": "20721", "chip_rev": "20721B2", "device": "CYW20721B2",
        "bsp": "CYW920721M2EVK-02",
        "baselib_pkg": "framework-airoc-20721b2",
        "bsp_pkg": "framework-airoc-bsp-20721",
        "minidriver": "CYW920721B2EVK_02__minidriver.hex",
        "minidriver_rel": "platforms/minidriver.hex",
        "cgs": ["internal/20721B2/patches_CYW920721M2EVK_02/patch.cgs",
                "platforms/platform.cgs"],
        "patch_sym": "internal/20721B2/patches_CYW920721M2EVK_02/patch.sym",
        "cpu": "cortex-m4",
        "ss": 0x500000, "vs": 0x501000, "ds": 0x503000, "ds2": 0x582000,
        "flash_base": 0x500000, "flash_size": 0x100000,
        "sram_base": 0x200000, "sram_size": 0x80000,
        "ld_defs": ("FLASH0_BEGIN_ADDR=0x00500000 FLASH0_LENGTH=0x00100000 "
                    "SRAM_BEGIN_ADDR=0x00200000 SRAM_LENGTH=0x00070000 "
                    "AON_AREA_END=0x00284000 ISTATIC_BEGIN=0x500C00 "
                    "ISTATIC_LEN=0x400 NUM_PATCH_ENTRIES=256"),
        "bdaddr": "20721B200000", "swdck": "WICED_P05", "swdio": "WICED_P03",
    },
}

# --- External SFLASH / RAM-download BTSDK devices -------------------------
# Same HCI minidriver download, but image lives in external serial flash
# (20706/20735/20835) or RAM only (43012, no flash on kit).  Layouts and
# ld_defs verbatim from BSP .mk + .btp (see AGENTS.md).  Not
# hardware-tested.
DEVICES.update({
    "cyw20706": {
        "chip": "20706", "chip_rev": "20706A2",
        "device": "CYW20706UA2KFFB4G", "bsp": "CYW920706WCDEVAL",
        "baselib_pkg": "framework-airoc-20706a2",
        "bsp_pkg": "framework-airoc-bsp-20706",
        "minidriver": "CYW920706WCDEVAL__minidriver.hex",
        "minidriver_rel": "bsp:uart.hex",
        "btp": "bsp:CYW920706WCDEVAL_SFLASH.btp",
        "hdf": "internal/20706A2/ConfigDef20703a2.hdf",
        "cgs": ["internal/20706A2/wiced_uart/bld/20703A2_wiced_uart.cgs",
                "bsp:CYW920706WCDEVAL.cgs"],
        "patch_sym": "internal/20706A2/wiced_uart/bld/A_20703A2/20703_ram_ext.sym",
        "cpu": "cortex-m3", "cpu_define": "CORTEX_M3",
        "ss": 0, "vs": 4096, "ds": 16384, "ds2": 270336,
        "flash_base": 0xFF000000, "flash_size": 0x80000,
        "sram_base": 0x200000, "sram_size": 0x47000,
        "ld_defs": ("FLASH0_BEGIN_ADDR=0xFF000000 FLASH0_LENGTH=0x00080000 "
                    "SRAM_BEGIN_ADDR=0x00200000 SRAM_LENGTH=0x00047000 "
                    "NUM_PATCH_ENTRIES=128"),
        "extra_defines": ["BCM20703", "BUILDCFG"],
        "cflag": "internal/20706A2/BLD_ROM/A_20703A2/A_20703A2.cflag",
        "app_setup": "wiced_bt_app_start",
        "bdaddr": "20706A200000", "swdck": "WICED_P11", "swdio": "WICED_P15",
        "download": "sflash",
    },
    "cyw20735": {
        "chip": "20735", "chip_rev": "20735B1", "device": "CYW20735B1",
        "bsp": "CYW920735Q60EVB-01",
        "baselib_pkg": "framework-airoc-20735b1",
        "bsp_pkg": "framework-airoc-bsp-20735",
        "minidriver": "CYW920735Q60EVB_01__minidriver.hex",
        "minidriver_rel": "platforms/minidriver-20735B1-uart.hex",
        "btp": "platforms/20735_SFLASH.btp",
        "cgs": ["internal/20735B1/patches/patch.cgs",
                "platforms/CYW20735B1_OPUS_CELT.cgs",
                "platforms/CYW20735B1.cgs",
                "platforms/CYW20735B1_ssp.cgs"],
        "cpu": "cortex-m4",
        "ss": 0, "vs": 0x2000, "ds": 0x4000, "ds2": 0x42000,
        "flash_base": 0xFF000000, "flash_size": 0x100000,
        "sram_base": 0x200000, "sram_size": 0x50000,
        "ld_defs": ("FLASH0_BEGIN_ADDR=0xFF000000 FLASH0_LENGTH=0x00100000 "
                    "SRAM_BEGIN_ADDR=0x00200000 SRAM_LENGTH=0x00050000 "
                    "AON_AREA_END=0x00284000 ISTATIC_BEGIN=0xFF000C00 "
                    "ISTATIC_LEN=0x400 NUM_PATCH_ENTRIES=256"),
        "bdaddr": "20735B100000", "download": "sflash",
    },
    "cyw20835": {
        "chip": "20835", "chip_rev": "20835B1",
        "device": "CYW20835PB1KML1G", "bsp": "CYW920835M2EVB-01",
        "baselib_pkg": "framework-airoc-20835b1",
        "bsp_pkg": "framework-airoc-bsp-20835",
        "minidriver": "minidriver-20835B1-uart.hex",
        "minidriver_rel": "platforms/minidriver-20835B1-uart.hex",
        "btp": "platforms/20835_SFLASH.btp",
        "cgs": ["internal/20835B1/patches/patch.cgs",
                "platforms/CYW20835B1_OPUS_CELT.cgs",
                "platforms/CYW20835B1.cgs"],
        "cpu": "cortex-m4",
        "ss": 0, "vs": 0x2000, "ds": 0x4000, "ds2": 0x42000,
        "flash_base": 0xFF000000, "flash_size": 0x100000,
        "sram_base": 0x200000, "sram_size": 0x50000,
        "ld_defs": ("FLASH0_BEGIN_ADDR=0xFF000000 FLASH0_LENGTH=0x00100000 "
                    "SRAM_BEGIN_ADDR=0x00200000 SRAM_LENGTH=0x00050000 "
                    "AON_AREA_END=0x00284000 ISTATIC_BEGIN=0xFF000C00 "
                    "ISTATIC_LEN=0x400 NUM_PATCH_ENTRIES=256"),
        "bdaddr": "20835B100000", "download": "sflash",
    },
    "cyw43012": {
        # Wi-Fi/BT combo, embedded-BT only; kit has no SFLASH, image is
        # DIRECT_LOAD to RAM over HCI UART (re-download every reset).
        "chip": "43012", "chip_rev": "43012C0",
        "device": "CYW43012TC0EKUBGEST", "bsp": "CYW9M2BASE-43012BT",
        "baselib_pkg": "framework-airoc-43012c0",
        "bsp_pkg": "framework-airoc-bsp-43012",
        "minidriver": "CYW9M2BASE_43012BT__minidriver.hex",
        "minidriver_rel": "bsp:uart.hex",
        "btp": "bsp:CYW9M2BASE-43012BT.btp",
        "cgs": ["internal/43012C0/patches/wlbga_sLNA/patch.cgs",
                "bsp:CYW9M2BASE-43012BT.cgs"],
        "patch_sym": "internal/43012C0/patches/wlbga_sLNA/patch.sym",
        "idfile": "platforms/IDFILE.txt",
        "cpu": "cortex-m4",
        "ss": 0x230000, "vs": 0, "ds": 132, "ds2": 0,
        "flash_base": 0, "flash_size": 0,
        "sram_base": 0x200000, "sram_size": 0x51000,
        "ld_defs": ("SRAM_BEGIN_ADDR=0x00200000 SRAM_LENGTH=0x00051000 "
                    "ISTATIC_BEGIN=0xFF000C00 ISTATIC_LEN=1024 "
                    "IRAM_BEGIN=0x0021D858 IRAM_LEN=0x000334A8 "
                    "IAON_BEGIN=0x00000000 IAON_LEN=0x00208298 "
                    "NUM_PATCH_ENTRIES=192"),
        "bdaddr": "43012C000000", "download": "ram",
    },
})
DEVICES.update({
    "cyw20736": {
        "chip": "20736", "chip_rev": "20736A1",
        "device": "CYW20736A1KML2G", "bsp": "CYW920736M2EVB-01",
        "baselib_pkg": "framework-airoc-20736a1",
        "bsp_pkg": "framework-airoc-bsp-20736",
        "minidriver": "minidriver-20732-uart.hex",
        "minidriver_rel": "platforms/minidriver-20732-uart.hex",
        "btp": "platforms/20736_SFLASH.btp",
        "cgs": ["internal/20736A1/patches/patch.cgs",
                "platforms/CYW20736A1.cgs"],
        "cpu": "cortex-m4",
        "ss": 0, "vs": 8192, "ds": 16384, "ds2": 0,
        "flash_base": 0xFF000000, "flash_size": 0x80000,
        "sram_base": 0x200000, "sram_size": 0xF000,
        "ld_defs": ("FLASH0_BEGIN_ADDR=0xFF000000 FLASH0_LENGTH=0x00080000 "
                    "SRAM_BEGIN_ADDR=0x00200000 SRAM_LENGTH=0x0000F000 "
                    "NUM_PATCH_ENTRIES=64"),
        "bdaddr": "20736A100000", "download": "sflash",
    },
    "cyw20739": {
        # BTSDK frozen at 3.1.0 for this chip (succeeded by CYW30739).
        "chip": "20739", "chip_rev": "20739B2", "device": "CYW20739B2",
        "bsp": "CYW920739M2EVB-01",
        "baselib_pkg": "framework-airoc-20739b2",
        "bsp_pkg": "framework-airoc-bsp-20739",
        "minidriver": "minidriver.hex",
        "minidriver_rel": "platforms/minidriver.hex",
        "btp": "platforms/flash.btp",
        "cgs": ["internal/20739B2/patches/patch.cgs",
                "platforms/platform.cgs"],
        "cpu": "cortex-m4",
        "ss": 0x500000, "vs": 0x501000, "ds": 0x507000, "ds2": 0x582000,
        "flash_base": 0x500000, "flash_size": 0x100000,
        "sram_base": 0x200000, "sram_size": 0x70000,
        "ld_defs": ("FLASH0_BEGIN_ADDR=0x00500000 FLASH0_LENGTH=0x00100000 "
                    "SRAM_BEGIN_ADDR=0x00200000 SRAM_LENGTH=0x00070000 "
                    "NUM_PATCH_ENTRIES=256"),
        "bdaddr": "20739B200000", "download": "ocf",
    },
})
