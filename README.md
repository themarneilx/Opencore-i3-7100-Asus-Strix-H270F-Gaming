# OpenCore EFI for i3-7100 / ASUS ROG Strix H270F Gaming

This workspace contains a generated OpenCore EFI for:

- CPU: Intel Core i3-7100, Kaby Lake
- Motherboard: ASUS ROG Strix H270F Gaming
- Graphics: Intel HD 630 integrated graphics only
- Ethernet: Intel I219V
- Target macOS: macOS Tahoe 26.5

The finished EFI folder is at:

```text
EFI/
```

Copy this `EFI` folder to the EFI partition of your macOS installer USB.

I also prepared a local USB staging folder:

```text
USB-Installer/
```

It contains:

```text
USB-Installer/EFI/
USB-Installer/com.apple.recovery.boot/BaseSystem.chunklist
USB-Installer/com.apple.recovery.boot/BaseSystem.dmg
```

The recovery image was downloaded with OpenCore's `macrecovery.py` Tahoe command and verified against Apple's chunklist.

## Versions

The build was generated from official release assets:

| Component | Version |
| --- | --- |
| OpenCorePkg | 1.0.7 |
| Lilu | 1.7.2 |
| VirtualSMC | 1.3.7 |
| WhateverGreen | 1.7.0 |
| AppleALC | 1.9.7 |
| IntelMausi | 1.0.8 |
| RestrictEvents | 1.1.6 |
| NVMeFix | 1.1.3 |
| CtlnaAHCIPort | 341.0.2 |
| HfsPlus.efi | Acidanthera OcBinaryData |

Downloaded archives and release metadata are in `downloads/`. Extracted upstream packages are in `build/`.

## SMBIOS

This EFI uses `MacBookPro16,2`.

That is intentional for Tahoe because the remaining Tahoe-supported Intel desktop SMBIOS choices expect a discrete AMD GPU. This machine is iGPU-only, so `MacBookPro16,2` is the closest supported Intel iGPU-only identity. It is still a compromise because the real model is a laptop.

Generated identifiers are already written into `EFI/OC/config.plist` and recorded in `build/versions.json`. Before signing into Apple services, check the generated serial on Apple's coverage page. It should report as not found or unable to check coverage.

## Included Kexts

The EFI includes:

- `Lilu.kext`
- `VirtualSMC.kext`
- `SMCProcessor.kext`
- `SMCSuperIO.kext`
- `WhateverGreen.kext`
- `IntelMausi.kext`
- `RestrictEvents.kext`
- `NVMeFix.kext`
- `CtlnaAHCIPort.kext`
- `AppleALC.kext`

`AppleALC.kext` is included, but analog onboard audio is not expected to work normally on macOS Tahoe because Apple removed AppleHDA. Use HDMI/DisplayPort audio if it works for your monitor, optical/digital output if available, or a USB audio adapter. VoodooHDA is a later option, but it requires reduced SIP and was not enabled here.

## Storage

The failing NVMe showed `NVMeStatus=0x281`, `Status Code Type: 0x2 (Media and Data Integrity Errors)`, and `disk1s1: device error` during verbose boot. Treat that NVMe as unreliable.

For a SATA SSD:

- Set BIOS SATA mode to AHCI.
- Disable Intel RST/RAID/Optane acceleration.
- Use one of the motherboard chipset SATA ports.
- `CtlnaAHCIPort.kext` is included as a Big Sur-and-newer SATA AHCI fallback. It is enabled with `MinKernel = 20.0.0`.
- In macOS Recovery, use Disk Utility > View > Show All Devices, then erase the SATA SSD as APFS/GUID before installing.

## Graphics

The iGPU properties are set for Intel HD 630 desktop display output:

```text
PciRoot(0x0)/Pci(0x2,0x0)
AAPL,ig-platform-id = 00001259
framebuffer-patch-enable = 01000000
framebuffer-stolenmem = 00003001
```

Set BIOS DVMT pre-allocated memory to 64 MB or higher if the option is available.

Known display-output note:

- DisplayPort on the motherboard is confirmed to show macOS Recovery.
- HDMI showed a black screen with the baseline framebuffer config.
- The first test patch used `framebuffer-con1-type = 00080000`, but that produced a black screen after the Apple logo.
- The second test patch used `framebuffer-con2-type = 00080000`, but that also failed and coincided with another freeze.
- The IORegistry dump from the DisplayPort boot shows the working DisplayPort on `AppleIntelFramebuffer@0`, with unused connectors at `@1` and `@2`.
- A third test patch used `framebuffer-con0-type = 00080000`, but HDMI still went black after the Apple logo.
- HDMI connector patches are currently removed again. Use DisplayPort as the visible input, plug HDMI in at the same time, and collect another IORegistry dump so the inactive/attached HDMI path can be inspected.
- If DisplayPort stops working after this test, revert this connector patch and try the next connector index instead.

Post-install HDMI diagnosis from macOS:

Boot with DisplayPort, open Terminal, and run:

```bash
mkdir -p ~/Desktop/igpu-debug

ioreg -lw0 -p IOService -n IGPU > ~/Desktop/igpu-debug/igpu.txt
ioreg -lw0 -p IOService -c AppleIntelFramebuffer > ~/Desktop/igpu-debug/framebuffers.txt
ioreg -lw0 -p IOService | grep -i "AppleIntelFramebuffer@\|connector-type\|display0" > ~/Desktop/igpu-debug/connectors.txt
```

Then show the connector summary:

```bash
cat ~/Desktop/igpu-debug/connectors.txt
```

The important clue is which `AppleIntelFramebuffer@X` entries have `display0` and what `connector-type` they report. Use that output to choose the correct `framebuffer-conX-*` HDMI patch.

Arch Linux HDMI diagnostics:

Arch cannot expose the macOS `framebuffer-conX-*` names directly, but it can confirm whether the HDMI port is detected by the kernel, whether EDID is readable, and which DRM connector is active.

Boot Arch with the HDMI cable plugged in. If HDMI is black and you need DisplayPort to see the terminal, leave HDMI plugged in too and note which cables were connected.

If the flash drive auto-mounts, run the helper from the flash drive:

```bash
cd /run/media/$USER/F7EA-A0F8
sudo bash ./collect_linux_igpu_debug.sh
```

If the flash drive does not auto-mount:

```bash
lsblk -f
sudo mkdir -p /mnt/usb
sudo mount /dev/sdX1 /mnt/usb
cd /mnt/usb
sudo bash ./collect_linux_igpu_debug.sh
```

Replace `/dev/sdX1` with the FAT32 flash-drive partition shown by `lsblk -f`.

The script writes a folder named like `igpu-linux-debug-YYYYMMDD-HHMMSS`. The most useful files are:

- `connector-summary.txt`: HDMI/DP connector status and modes.
- `edid/*.txt` or `edid/*.hex`: monitor EDID, if Linux can read it.
- `debugfs/dri-*/i915_display_info`: Intel display routing details, when available.
- `commands/dmesg_i915.txt`: i915/DRM display log lines.

## BIOS Settings

Use these as the starting point:

- Disable Fast Boot.
- Disable Secure Boot.
- Disable CSM.
- Disable Serial/COM port if present.
- Disable VT-d if possible. The config also enables `DisableIoMapper`.
- Disable CFG Lock if possible. The config also enables `AppleXcpmCfgLock`.
- Set SATA mode to AHCI.
- Set primary display to CPU/iGPU.
- Set DVMT pre-allocated memory to 64 MB or higher if available.
- Enable XHCI hand-off if available.

## USB Installer Use

No removable USB drive was mounted when this workspace was prepared, so no physical disk was written. The local staging folder is ready to copy to a FAT32 USB partition.

Expected USB root layout:

```text
EFI/
com.apple.recovery.boot/
```

Use `USB-Installer/` as the source. Copy both folders to the root of the USB partition.

After copying, boot from the USB and select the OpenCore picker entry for the macOS recovery installer.

The config uses verbose boot arguments:

```text
-v debug=0x100 keepsyms=1 alcid=1 revpatch=sbvmm forceRenderStandby=0
```

Keep verbose mode for the first install. It is useful if boot stops or reboots.

`-igfxvesa` was used temporarily after Setup Assistant froze a few minutes after first boot. It stopped the freeze but disabled Intel graphics acceleration, making the system very slow. It has been removed.

`forceRenderStandby=0` is now enabled instead. WhateverGreen documents this as the general workaround for some Kaby Lake and Coffee Lake iGPU systems that become unstable in lower graphics power states.

## Tahoe Notes

- `SecureBootModel` is set to `Disabled` for the initial Tahoe install/update flow.
- `RestrictEvents.kext` and `revpatch=sbvmm` are enabled for Tahoe update behavior.
- USB is not mapped yet. `XhciPortLimit` is enabled as a temporary install aid, but you should create a proper USB map after macOS boots.
- Wi-Fi and Bluetooth kexts are not included because no Wi-Fi/Bluetooth hardware was specified.

## Validation

Both validators pass in this workspace:

```text
$ python3 scripts/validate_efi.py
EFI validation passed
```

The local validator also checks that `BOOTx64.efi`, `OpenCore.efi`, and enabled UEFI drivers are x86-64 EFI binaries. That prevents a 64-bit firmware from failing with `Failed to start OpenCore image - Unsupported`.

```text
$ build/OpenCorePkg-1.0.7/Utilities/ocvalidate/ocvalidate.linux EFI/OC/config.plist
Completed validating EFI/OC/config.plist in 1 ms. No issues found.
```

The staged USB EFI was also checked:

```text
$ build/OpenCorePkg-1.0.7/Utilities/ocvalidate/ocvalidate.linux USB-Installer/EFI/OC/config.plist
Completed validating USB-Installer/EFI/OC/config.plist in 1 ms. No issues found.
```

To regenerate the EFI from current official release assets, run:

```bash
python3 scripts/build_efi.py
python3 scripts/validate_efi.py
build/OpenCorePkg-1.0.7/Utilities/ocvalidate/ocvalidate.linux EFI/OC/config.plist
```
