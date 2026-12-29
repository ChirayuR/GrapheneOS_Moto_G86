# Software notices for experimental 2026122900

[Camera-LICENSE.txt](Camera-LICENSE.txt) reproduces the upstream GrapheneOS Camera 95 MIT license and copyright notice. The changes to that app are documented in [the source notes](../source/README.md).

The signed NiceCamera APK contains [the Jakarta Dependency Injection notice](Camera-Jakarta-NOTICE.md) and three identical copies of [Apache License 2.0](Apache-2.0.txt) for AndroidX Annotation, ConstraintLayout Core and Lifecycle Common. Each distinct text is included once here.

The following files render the signed Android partitions' notice inventories. Each section groups installed paths and library names under the original content ID, followed by the associated text.

| Partition | Path mappings | Notice texts |
| --- | ---: | ---: |
| [system](system.txt) | 2,756 | 349 |
| [system_ext](system_ext.txt) | 8,189 | 37 |
| [product](product.txt) | 2,724 | 34 |

The original compressed files remain at `etc/NOTICE.xml.gz` under each mounted partition. The first lines of each text file give the SHA-256 of the corresponding compressed file. The readable copies expand escaped characters and convert form feeds to line breaks. This preserves all mappings while allowing strict XML parsing. The inventory describes the supplied notices and does not cover separately obtained device firmware.
