# Building the framework target

The C477 prototype used the [GrapheneOS platform manifest](https://github.com/GrapheneOS/platform_manifest) release tag `2026121600`, tag target `b8bb8e751c76ff8cf8b99a8b5162a323df32327c`. Use the [upstream build guide](https://grapheneos.org/build) for the Linux environment, source verification and checkout. This repository is a small device tree to add to that checkout.

The reference handset used an unlocked bootloader reporting the 82-8 revision and an Android 17 50-16 vendor baseline. This observation establishes no cross-variant compatibility. The test kept Motorola's kernel. The separate Linux kernel project is outside this tree.

## Build in a fresh checkout

Set `PORT` to the absolute path of this repository. Run the following from the root of the verified platform checkout in Bash. The copy guard stops if an existing device tree would be overwritten.

```bash
(
    set -e
    test -f build/envsetup.sh
    test -f "${PORT:?Set PORT to the port repository}/device/motorola/nice/AndroidProducts.mk"
    test ! -e device/motorola/nice
    test ! -L device/motorola/nice
    mkdir -p device/motorola
    cp -R "$PORT/device/motorola/nice" device/motorola/
    export OUT_DIR=out-nice
    source build/envsetup.sh
    lunch graphene_nice cur userdebug
    test "$(get_build_var TARGET_DEVICE)" = nice
    test -z "$(get_build_var PRODUCT_ADB_KEYS)"
    m -j6 systemimage systemextimage productimage
    python3 -I -B "$PORT/tools/nice_image_check.py" \
        "$ANDROID_PRODUCT_OUT" "$PWD/device/motorola/nice"
)
```

Adjust parallelism to available memory. These instructions target a fresh tree. Repeat builds should use the existing tree after reviewing local changes.

## Scope and differences

The private diagnostic build included a developer ADB public key. The public device makefile rejects preauthorized keys and keeps ADB authentication enabled for userdebug. The public checker rejects regular files named `adb_keys` in the three images. No private trust file is needed. The public build is expected to differ from C477 and has yet to be validated on a full platform checkout.

The product uses shipping API 35, board API 34 and the extra VNDK 34 compatibility set. It keeps the HIDL allocator and separate vendor and metadata mount points. The product and system_ext compatibility matrices describe expected HAL interfaces. A declared interface alone does not establish a working hardware service.

The image checker reads raw EROFS images and checks selected static properties. It cannot prove verified boot, partition fit, live SELinux enforcement, successful startup or working hardware. Never flash these images individually.
