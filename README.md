# Experimental Android 17 source for XT2527-5 RETIN

This branch preserves the source and notices from the [2026122900 prerelease](https://github.com/ChirayuR/GrapheneOS_Moto_G86/releases/tag/experimental-2026122900). See [source instructions](source/README.md) and [the open release blockers](https://github.com/ChirayuR/GrapheneOS_Moto_G86/issues/1).

The unofficial userdebug build reached setup and completed a normal restart on one Moto G86 Power 5G. The tester confirmed fingerprint and PIN. The stock kernel uses 39-bit virtual addressing with the Scudo fallback. SELinux enforces, while extra GrapheneOS process flags are missing.

Bench testing only. Keep the SIM out and radios off. Proximity-based power control and recovery remain unverified. Never relock. This archive excludes binary images, private signing material and device firmware.

From the repository root, run `sha256sum -c source/SHA256SUMS` on Linux or `shasum -a 256 -c source/SHA256SUMS` on macOS.
