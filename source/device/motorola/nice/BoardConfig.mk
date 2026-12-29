# Framework-only diagnostic for the isolated nice product. No OTA configuration.
# Factory 82-8 system_a /system/build.prop declares ro.product.cpu.abi=arm64-v8a.
# The factory boot kernel is arm64 (reports/G03-KERNEL-GATES.md).
TARGET_ARCH := arm64
TARGET_CPU_ABI := arm64-v8a

# Conservative compiler baseline. No CPU-specific tuning assumed.
TARGET_ARCH_VARIANT := armv8-a
TARGET_CPU_VARIANT := generic

# Factory board first API differs from the product first API (reports/BASELINE.md).
BOARD_SHIPPING_API_LEVEL := 34
TARGET_NO_KERNEL := true

# Read-only live 82-10 properties confirmed the platform and arm64-only ABI.
# Recheck vendor compatibility against the matching release before deployment.
TARGET_BOARD_PLATFORM := mt6878

# Framework image experiment only. No super image, AVB or flash layout here.
TARGET_COPY_OUT_SYSTEM_EXT := system_ext
TARGET_COPY_OUT_PRODUCT := product
# Stock first-stage fstab mounts both on the read-only system root.
TARGET_COPY_OUT_VENDOR := vendor
BOARD_USES_METADATA_PARTITION := true
BOARD_SYSTEMIMAGE_FILE_SYSTEM_TYPE := erofs
BOARD_SYSTEM_EXTIMAGE_FILE_SYSTEM_TYPE := erofs
BOARD_PRODUCTIMAGE_FILE_SYSTEM_TYPE := erofs

# Stock vendor declares HAL instances that the platform matrices do not list.
DEVICE_PRODUCT_COMPATIBILITY_MATRIX_FILE := device/motorola/nice/compatibility_matrix.product.xml
