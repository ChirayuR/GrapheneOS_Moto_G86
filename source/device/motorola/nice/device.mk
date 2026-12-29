# Stock boot chain, vendor and vendor_dlkm remain a matched reference set.
# No vendor payloads are supplied to this diagnostic target.
PRODUCT_SHIPPING_API_LEVEL := 35
PRODUCT_EXTRA_VNDK_VERSIONS := 34
# Diagnostic builds only: adbd must ask before trusting a computer, and the
# owner's public key is built in. The launcher stages that file; it is never in
# this tree. The build system sets ro.adb.secure for user builds itself.
ifneq ($(filter userdebug eng,$(TARGET_BUILD_VARIANT)),)
PRODUCT_PRODUCT_PROPERTIES += ro.adb.secure=1
PRODUCT_ADB_KEYS := device/motorola/nice/adb_keys
PRODUCT_PACKAGES += adb_keys
else ifneq ($(PRODUCT_ADB_KEYS)$(wildcard device/motorola/nice/adb_keys),)
$(error adb key is for userdebug and eng only)
endif
# Preserve separate stock mount points and HIDL support.
PRODUCT_USE_DYNAMIC_PARTITIONS := true
# Stock requires the HIDL allocator even with shipping API 35.
PRODUCT_PACKAGES += hwservicemanager android.hidl.allocator@1.0-service
# Display cutout, status bar and fingerprint position from stock 50-16.
PRODUCT_PACKAGES += NiceFrameworkOverlay
PRODUCT_PACKAGES += NiceCamera

# Request only the three framework images. No boot image sizes, headers,
# prebuilts or vendor DLKM filesystem are configured in BoardConfig.mk.
PRODUCT_BUILD_SYSTEM_IMAGE := true
PRODUCT_BUILD_SYSTEM_EXT_IMAGE := true
PRODUCT_BUILD_PRODUCT_IMAGE := true
PRODUCT_BUILD_VBMETA_IMAGE := false
PRODUCT_BUILD_VENDOR_IMAGE := false
PRODUCT_BUILD_SYSTEM_DLKM_IMAGE := false
PRODUCT_BUILD_USERDATA_IMAGE := false
PRODUCT_BUILD_SUPER_PARTITION := false
PRODUCT_BUILD_SUPER_EMPTY_IMAGE := false

# Stock 50-16 mode for both SIM slots (NR, LTE, GSM, WCDMA). Without it a new SIM gets 2G/3G only.
PRODUCT_PRODUCT_PROPERTIES += ro.telephony.default_network=26,26

# Matching system_ext matrix, built by Android.bp in this folder.
PRODUCT_PACKAGES += compatibility_matrix.nice.xml

# Stock 50-16 system defaults for audio, input, sharing, tethering and car access.
PRODUCT_PRODUCT_PROPERTIES += \
    bluetooth.profile.a2dp.source.enabled=true \
    bluetooth.profile.avrcp.target.enabled=true \
    bluetooth.profile.hfp.ag.enabled=true \
    bluetooth.profile.hid.host.enabled=true \
    bluetooth.profile.opp.enabled=true \
    bluetooth.profile.pan.nap.enabled=true \
    bluetooth.profile.pan.panu.enabled=true \
    bluetooth.profile.pbap.server.enabled=true \
    bluetooth.profile.map.server.enabled=true \
    bluetooth.profile.bas.client.enabled=true

# Platform carrier list plus missing Indian entries, built by Android.bp in this folder.
PRODUCT_PACKAGES += nice-apns-conf.xml

# Offer the platform Smooth display control on supported panels.
PRODUCT_PACKAGES += NiceSettingsOverlay

# Size of the fingerprint icon, which SystemUI derives from the pixel size.
PRODUCT_PACKAGES += NiceSystemUIOverlay
