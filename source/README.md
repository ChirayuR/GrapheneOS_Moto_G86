# Experimental 2026122900 source changes

This unofficial port targets the Motorola moto g86 power 5G (XT2527-5 RETIN, `nice`). It builds Android framework partitions for use with the matching stock kernel and vendor stack. The Android target is **userdebug**. The product disables USB ADB by default and contains no preauthorized host key. It omits a kernel build, boot images and vendor images.

This directory contains the downstream changes and upstream revision pins. The full upstream repositories, SDK, downloaded dependencies, signing material and device firmware are separate. The instructions below prepare sources and build unsigned outputs. They do not reproduce release signatures or establish device compatibility. See [the notices](../notices/README.md).

## Provenance

The build used downstream snapshot `f681aec3fca307d243e55525c3357dfc9eb2c2a4`, tree `155f1ad335b67d7a4a725afdfe6adfd143795a2f`. These identify the original build inputs. The exported files here are a subset of that snapshot. They preserve the original diagnostic comments.

[GrapheneOS platform manifest 2026121600](https://github.com/GrapheneOS/platform_manifest/tree/b8bb8e751c76ff8cf8b99a8b5162a323df32327c) pins 1,062 projects in [default.xml](upstream/default.xml). The three Android projects modified by patches are listed below.

| Checkout path | GrapheneOS repository | Revision |
| --- | --- | --- |
| `build/make` | `platform_build` | `34ce5fabd674dbc3d9523ce8cd506df76ee23750` |
| `frameworks/base` | `platform_frameworks_base` | `7bd69b2386513c122654246ce47ee84a3b73f0c0` |
| `packages/apps/Settings` | `platform_packages_apps_Settings` | `6dbab284ea1c3794985050f798b09195f0cdc10e` |

[Camera 95](https://github.com/GrapheneOS/Camera/tree/a3b5f540c75eb4756387b70056f3d499970c2162) is a separate Gradle project. This fork uses the package `app.nice.camera` with version code 95. The product imports the signed APK unchanged at `/product/app/NiceCamera/NiceCamera.apk`. [The release record](patches/nice-camera-release.json) identifies that APK and its signing certificate by SHA-256.

## Prepare the sources

Use Bash on Linux with Git, Android Repo and the Android build prerequisites. Start in the directory containing `source/` and `notices/`. Use new, separate working directories named `Camera` and `android`. Stop on any error. The following commands assume GNU utilities.

```bash
sha256sum --check --strict source/SHA256SUMS
src="$PWD/source"
git clone --no-checkout https://github.com/GrapheneOS/Camera.git Camera
cd Camera
git checkout --detach a3b5f540c75eb4756387b70056f3d499970c2162
for change in photo-framing nice-package still-processing; do
    git apply --whitespace=error-all "$src/patches/camera-95-$change.patch" || exit 1
done
sed -i 's/JavaLanguageVersion.of(17)/JavaLanguageVersion.of(21)/' app/build.gradle.kts
sha256sum --check --strict "$src/upstream/camera-patched.sha256"
```

The Camera digest list covers all 262 patched input files, including the JDK selection. Use JDK 21, Android SDK 37 and build tools 37.0.0. Set `JAVA_HOME` and `ANDROID_HOME` to the JDK and SDK. Keep the upstream Gradle dependency verification files intact. The Java tests in `tests/camera/` exercise burst fusion and JPEG processing.

```bash
printf 'sdk.dir=%s\n' "$ANDROID_HOME" > local.properties
./gradlew :app:assembleRelease --no-daemon --max-workers=3 --console=plain \
    --dependency-verification strict -Pkotlin.compiler.execution.strategy=in-process \
    -Porg.gradle.java.installations.auto-download=false
cd ..
mkdir android
cd android
repo init -u https://github.com/GrapheneOS/platform_manifest.git -b refs/tags/2026121600
cmp .repo/manifests/default.xml "$src/upstream/default.xml"
repo sync -c
git apply --no-index --whitespace=error-all "$src/patches/nice-c812-experimental.patch"
git -C build/make apply --whitespace=error-all "$src/patches/post_process_props.patch"
mkdir -p device/motorola
test ! -e device/motorola/nice && cp -R "$src/device/motorola/nice" device/motorola/
```

The framework patch changes 23 files in `frameworks/base` and 15 in Settings. It includes fingerprint, charging, battery reporting and display adaptations. The build patch respects the product's USB ADB default. The device directory supplies the product definition, APN additions, compatibility matrices, camera import and resource overlays.

Before building Android, supply a signed Camera APK as `device/motorola/nice/NiceCamera.apk`. For an independent build, sign `Camera/app/build/outputs/apk/release/app-release-unsigned.apk` with your own dedicated app certificate. Its certificate and APK digests will differ from the release record. To use the released APK, extract it from the signed product image and verify both hashes against the record. Do not put any ADB authorization file in the product tree.

```bash
export BUILD_NUMBER=2026122900
source build/envsetup.sh
lunch graphene_nice cur userdebug
m -j4 nothing
m -j6 Settings
m -j6 systemimage systemextimage productimage target-files-package otatools-package
```

The packaged framework images were produced by a subsequent release signing step. Build timestamps, generated files and signatures can differ between builds.
