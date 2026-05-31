#!/usr/bin/env python3
import plistlib
import re
import struct
import sys
from pathlib import Path


ROOT = Path(__file__).resolve().parents[1]
EFI = ROOT / "EFI"
CONFIG = EFI / "OC" / "config.plist"


def fail(message):
    print(f"ERROR: {message}", file=sys.stderr)
    return 1


def require_path(path, label):
    if not path.exists():
        raise FileNotFoundError(f"{label} missing: {path.relative_to(ROOT)}")


def require_x64_efi(path, label):
    require_path(path, label)
    data = path.read_bytes()
    if len(data) < 0x40 or data[:2] != b"MZ":
        raise ValueError(f"{label} is not a PE/EFI image: {path.relative_to(ROOT)}")
    pe_offset = struct.unpack_from("<I", data, 0x3C)[0]
    if len(data) < pe_offset + 6 or data[pe_offset:pe_offset + 4] != b"PE\0\0":
        raise ValueError(f"{label} has an invalid PE header: {path.relative_to(ROOT)}")
    machine = struct.unpack_from("<H", data, pe_offset + 4)[0]
    if machine != 0x8664:
        raise ValueError(f"{label} is not x86-64 EFI; machine=0x{machine:04x}: {path.relative_to(ROOT)}")


def enabled_items(items):
    return [item for item in items if item.get("Enabled", False)]


def enabled_kext(config, bundle_path):
    return next(
        (item for item in enabled_items(config["Kernel"]["Add"]) if item.get("BundlePath") == bundle_path),
        None,
    )


def main():
    require_path(CONFIG, "OpenCore config")
    with CONFIG.open("rb") as handle:
        config = plistlib.load(handle)

    require_x64_efi(EFI / "BOOT" / "BOOTx64.efi", "BOOTx64.efi")
    require_x64_efi(EFI / "OC" / "OpenCore.efi", "OpenCore.efi")

    for item in enabled_items(config["ACPI"]["Add"]):
        require_path(EFI / "OC" / "ACPI" / item["Path"], f"ACPI {item['Path']}")

    for item in enabled_items(config["Kernel"]["Add"]):
        kext_root = EFI / "OC" / "Kexts" / item["BundlePath"]
        require_path(kext_root, f"kext {item['BundlePath']}")
        if item.get("PlistPath"):
            require_path(kext_root / item["PlistPath"], f"kext plist {item['BundlePath']}")
        if item.get("ExecutablePath"):
            require_path(kext_root / item["ExecutablePath"], f"kext executable {item['BundlePath']}")

    sata_kext = enabled_kext(config, "CtlnaAHCIPort.kext")
    if not sata_kext:
        return fail("CtlnaAHCIPort.kext must be enabled for SATA fallback support")
    if sata_kext.get("MinKernel") != "20.0.0":
        return fail("CtlnaAHCIPort.kext must use MinKernel 20.0.0 for Big Sur and newer")

    for item in enabled_items(config["UEFI"]["Drivers"]):
        require_x64_efi(EFI / "OC" / "Drivers" / item["Path"], f"UEFI driver {item['Path']}")

    for item in enabled_items(config["Misc"].get("Tools", [])):
        require_path(EFI / "OC" / "Tools" / item["Path"], f"OpenCore tool {item['Path']}")

    igpu_path = "PciRoot(0x0)/Pci(0x2,0x0)"
    igpu_props = config["DeviceProperties"]["Add"].get(igpu_path)
    if not igpu_props:
        return fail(f"missing iGPU DeviceProperties at {igpu_path}")

    expected_igpu = {
        "AAPL,ig-platform-id": bytes.fromhex("00001259"),
        "framebuffer-patch-enable": bytes.fromhex("01000000"),
        "framebuffer-stolenmem": bytes.fromhex("00003001"),
    }
    for key, expected in expected_igpu.items():
        actual = igpu_props.get(key)
        if actual != expected:
            return fail(f"unexpected iGPU property {key}: {actual!r}")

    nvram = config["NVRAM"]["Add"].get("7C436110-AB2A-4BBB-A880-FE41995C9F82", {})
    boot_args = nvram.get("boot-args", "")
    for arg in ["-v", "debug=0x100", "keepsyms=1", "revpatch=sbvmm", "forceRenderStandby=0"]:
        if arg not in boot_args.split():
            return fail(f"missing boot argument {arg}")
    if "-igfxvesa" in boot_args.split():
        return fail("-igfxvesa is still enabled; graphics acceleration will be disabled")

    generic = config["PlatformInfo"]["Generic"]
    if generic["SystemProductName"] != "MacBookPro16,2":
        return fail(f"unexpected SMBIOS {generic['SystemProductName']}")
    if not generic["SystemSerialNumber"] or not generic["MLB"] or not generic["SystemUUID"]:
        return fail("SMBIOS identifiers are incomplete")
    if not re.fullmatch(r"[A-Z0-9]{10,12}", generic["SystemSerialNumber"]):
        return fail(f"SystemSerialNumber has an invalid format: {generic['SystemSerialNumber']!r}")
    if not re.fullmatch(r"[A-Z0-9]{17}", generic["MLB"]):
        return fail(f"MLB has an invalid format: {generic['MLB']!r}")
    if generic["SystemSerialNumber"] in {"C02Z2CZ5H7JY", "W00000000001"}:
        return fail("config contains an example serial number")

    security = config["Misc"]["Security"]
    if security["SecureBootModel"] != "Disabled":
        return fail("SecureBootModel must be Disabled for the initial Tahoe install/update flow")
    if security["Vault"] != "Optional":
        return fail("Vault must be Optional unless vaulting files")

    print("EFI validation passed")
    return 0


if __name__ == "__main__":
    try:
        raise SystemExit(main())
    except Exception as error:
        print(f"ERROR: {error}", file=sys.stderr)
        raise SystemExit(1)
