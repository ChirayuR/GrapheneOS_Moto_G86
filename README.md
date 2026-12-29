# FAILED RC1 2026122802 - boot loop - source archive only

**Do not install this build.** This independent Moto G86 Power 5G XT2527-5 RETIN experiment restarted at the Motorola startup warning. Neither stock nor diagnostic kernel trials reached Android setup. No crash trace established a single cause. See [boot investigation](https://github.com/ChirayuR/GrapheneOS_Moto_G86/issues/4).

This source snapshot preserves the product definition, overlays, compatibility matrices, camera inputs and tests, and framework changes from the failed Android 17 **user** build. The original input revision was `2150cea3a822491aeac26479696b231cd487285c`. This branch has a new commit and only public ancestry. It omits developer infrastructure, history, keys, binaries, OTA artifacts and device firmware.

## Reproduction inputs for offline analysis

- The [manifest](source/upstream/default.xml) pins GrapheneOS 2026121600. The product target was `graphene_nice cur user`.
- [nice-fingerprint.patch](source/patches/nice-fingerprint.patch) is the complete framework and Settings delta for this snapshot. The name also covers battery, charging and display work. Apply only against the recorded base, from the platform root.
- The [Camera 95 revision](https://github.com/GrapheneOS/Camera/tree/a3b5f540c75eb4756387b70056f3d499970c2162) and three camera patches match the later experimental source. The recorded APK hash and certificate identify the original input. No APK or ADB key is distributed.
- Check file integrity with `sha256sum -c SHA256SUMS` at this branch root. For comparison see the [experimental source](https://github.com/ChirayuR/GrapheneOS_Moto_G86/tree/experimental-2026122900-source). Its userdebug allocator fallback is one difference to isolate.

This branch does not contain the separately tested diagnostic kernels. Never relock a device with this port.
