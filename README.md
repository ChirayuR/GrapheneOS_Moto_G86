# Moto G86 Power 5G · unofficial GrapheneOS-derived port

An experimental Android 17 framework target for the **Motorola Moto G86 Power 5G, XT2527-5 RETIN**, codename `nice`, MediaTek MT6878. Independent work with no affiliation to GrapheneOS or Motorola.

**First boot reached setup on one handset.** On 24 December 2026, the tester completed setup on a private C477 userdebug build and saw the kernel hardening warning described below. The public source removes the developer's ADB trust configuration. That change has passed host tests but has not been rebuilt or booted.

## What works and what needs testing

| Area | Evidence |
| --- | --- |
| Build | The private build produced system, system_ext and product EROFS images. |
| First boot | Setup completed once according to the tester. No independent postboot property capture yet. |
| Kernel | Stock Motorola 6.1.157. The framework reported missing SELinux flags. |
| SELinux | Stock config enables SELinux. Runtime enforcing status remains unverified. |
| Display and fingerprint | Resource overlay included. Cutout alignment and enrollment need testing. |
| Bluetooth | Ten profiles configured. Pairing, calls and audio routing need testing. |
| Cellular and Wi-Fi | Unverified. IMS integration and vendor radio power controls remain unresolved. |
| Recovery and updates | No verified recovery, OTA or fallback slot support. |

The kernel warning affects app hardening such as dynamic code loading and ptrace restrictions. Bootloader lock state is a separate issue. **Do not relock the bootloader with this port.** Keep this work on an isolated test device without a SIM, personal accounts or sensitive data. Do not rely on it for calls or emergencies.

## Source layout

- [Device configuration](device/motorola/nice) contains the arm64 product, compatibility matrices and framework resource overlay.
- [Image checker](tools/nice_image_check.py) inspects locally built images without mounting them. It checks layout, allocator declarations, VINTF entries, properties, the overlay and bundled ADB key files.
- [Synthetic tests](tests) exercise the reader and image checks without a phone, firmware or SDK.
- [Build notes](BUILD.md) record the upstream revision, targets and differences from the prototype.

There are no flashable downloads. This project does not ship vendor firmware, proprietary apps, a kernel, signing keys, partition assembly tools or a flashing script. The three framework images alone cannot install the port.

## Run the host tests

From this repository with Python 3.11 or newer, run

```sh
python3 -B -m unittest discover -s tests -v
```

## Contributing

Useful contributions include a reproducible public build, kernel support for GrapheneOS SELinux flags, and evidence for hardware behavior on this exact SKU. In an issue, include the source revision, model variant, build type, expected behavior and observed result. Redact serial numbers, IMEIs, account names and network identifiers. Do not upload raw logs, firmware dumps or keys.

## License

Copyright 2026 ChirayuR. Licensed under the [Apache License 2.0](LICENSE).
