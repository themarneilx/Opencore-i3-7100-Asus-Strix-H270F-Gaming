#!/usr/bin/env python3
import json
import os
import plistlib
import re
import secrets
import shutil
import stat
import subprocess
import sys
import urllib.request
import uuid
import zipfile
from pathlib import Path


ROOT = Path(__file__).resolve().parents[1]
DOWNLOADS = ROOT / "downloads"
BUILD = ROOT / "build"
EFI = ROOT / "EFI"

USER_AGENT = "hackintosh-i3-opencore-builder/1.0"
SMBIOS = "MacBookPro16,2"

RELEASE_REPOS = {
    "OpenCorePkg": "acidanthera/OpenCorePkg",
    "Lilu": "acidanthera/Lilu",
    "VirtualSMC": "acidanthera/VirtualSMC",
    "WhateverGreen": "acidanthera/WhateverGreen",
    "AppleALC": "acidanthera/AppleALC",
    "IntelMausi": "acidanthera/IntelMausi",
    "RestrictEvents": "acidanthera/RestrictEvents",
    "NVMeFix": "acidanthera/NVMeFix",
}

SSDT_URLS = {
    "SSDT-PLUG-DRTNIA.aml": "https://raw.githubusercontent.com/dortania/Getting-Started-With-ACPI/master/extra-files/compiled/SSDT-PLUG-DRTNIA.aml",
    "SSDT-EC-USBX-DESKTOP.aml": "https://raw.githubusercontent.com/dortania/Getting-Started-With-ACPI/master/extra-files/compiled/SSDT-EC-USBX-DESKTOP.aml",
}

HFSPLUS_URL = "https://raw.githubusercontent.com/acidanthera/OcBinaryData/master/Drivers/HfsPlus.efi"
CTLNAAHCIPORT_URL = "https://github.com/dortania/OpenCore-Install-Guide/raw/master/extra-files/CtlnaAHCIPort.kext.zip"


def request_json(url):
    req = urllib.request.Request(url, headers={"User-Agent": USER_AGENT, "Accept": "application/vnd.github+json"})
    with urllib.request.urlopen(req, timeout=60) as response:
        return json.loads(response.read().decode("utf-8"))


def download(url, destination):
    destination.parent.mkdir(parents=True, exist_ok=True)
    if destination.exists() and destination.stat().st_size > 0:
        return
    req = urllib.request.Request(url, headers={"User-Agent": USER_AGENT})
    with urllib.request.urlopen(req, timeout=180) as response:
        destination.write_bytes(response.read())


def reset_directory(path):
    if path.exists():
        shutil.rmtree(path)
    path.mkdir(parents=True)


def select_release_zip(release):
    release_zips = [
        asset for asset in release.get("assets", [])
        if asset.get("name", "").endswith(".zip") and "RELEASE" in asset.get("name", "")
    ]
    if not release_zips:
        raise RuntimeError(f"No RELEASE zip asset found for {release.get('html_url')}")
    release_zips.sort(key=lambda asset: asset["name"])
    return release_zips[0]


def extract_zip(zip_path, extract_dir):
    if extract_dir.exists():
        shutil.rmtree(extract_dir)
    extract_dir.mkdir(parents=True)
    with zipfile.ZipFile(zip_path) as archive:
        archive.extractall(extract_dir)


def find_one(root, filename):
    matches = sorted(root.rglob(filename))
    if not matches:
        raise FileNotFoundError(f"Could not find {filename} under {root}")
    return matches[0]


def require_file(path):
    if not path.is_file():
        raise FileNotFoundError(path)
    return path


def copy_file(source, destination):
    destination.parent.mkdir(parents=True, exist_ok=True)
    shutil.copy2(source, destination)


def copy_tree(source, destination):
    if destination.exists():
        shutil.rmtree(destination)
    shutil.copytree(source, destination)


def make_executable(path):
    current = path.stat().st_mode
    path.chmod(current | stat.S_IXUSR | stat.S_IXGRP | stat.S_IXOTH)


def random_serial(length):
    alphabet = "0123456789ABCDEFGHIJKLMNOPQRSTUVWXYZ"
    return "".join(secrets.choice(alphabet) for _ in range(length))


def generate_smbios(opencore_dir):
    serial = None
    mlb = None
    macserial_candidates = sorted(opencore_dir.rglob("macserial.linux")) + sorted(opencore_dir.rglob("macserial"))
    for candidate in macserial_candidates:
        if not candidate.is_file():
            continue
        try:
            make_executable(candidate)
            output = subprocess.check_output([str(candidate), "-m", SMBIOS, "-n", "1"], text=True, stderr=subprocess.STDOUT)
        except (OSError, subprocess.CalledProcessError):
            continue
        for line in reversed(output.splitlines()):
            if "|" not in line:
                continue
            fields = [field.strip() for field in line.split("|")]
            if len(fields) >= 2 and re.fullmatch(r"[A-Z0-9]{10,12}", fields[0]) and re.fullmatch(r"[A-Z0-9]{17}", fields[1]):
                serial, mlb = fields[0], fields[1]
                break
        if serial and mlb:
            break

    if not serial or not mlb:
        serial = "C02" + random_serial(9)
        mlb = serial + random_serial(5)

    return {
        "SystemProductName": SMBIOS,
        "SystemSerialNumber": serial,
        "MLB": mlb,
        "SystemUUID": str(uuid.uuid4()).upper(),
        "ROM": secrets.token_bytes(6),
    }


def kext_executable_name(kext_name):
    return kext_name.removesuffix(".kext")


def kext_entry(kext_name, comment, min_kernel=""):
    executable = kext_executable_name(kext_name)
    return {
        "Arch": "x86_64",
        "BundlePath": kext_name,
        "Comment": comment,
        "Enabled": True,
        "ExecutablePath": f"Contents/MacOS/{executable}",
        "MaxKernel": "",
        "MinKernel": min_kernel,
        "PlistPath": "Contents/Info.plist",
    }


def acpi_entry(path, comment):
    return {
        "Comment": comment,
        "Enabled": True,
        "Path": path,
    }


def driver_entry(path, comment, load_early=False):
    return {
        "Arguments": "",
        "Comment": comment,
        "Enabled": True,
        "LoadEarly": load_early,
        "Path": path,
    }


def set_existing(mapping, key, value):
    if key in mapping:
        mapping[key] = value


def configure_plist(sample_plist, destination, smbios):
    with sample_plist.open("rb") as handle:
        config = plistlib.load(handle)

    config["#WARNING - 1"] = "Generated for i3-7100 / ASUS ROG Strix H270F Gaming / macOS Tahoe 26.5"
    config["#WARNING - 2"] = "Regenerate SMBIOS before using Apple services."
    config["#WARNING - 3"] = "USB is temporary; create a proper USB map after install."

    config["ACPI"]["Add"] = [
        acpi_entry("SSDT-PLUG-DRTNIA.aml", "Dortania CPU power management SSDT"),
        acpi_entry("SSDT-EC-USBX-DESKTOP.aml", "Dortania desktop EC and USB power SSDT"),
    ]
    config["ACPI"]["Delete"] = []
    config["ACPI"]["Patch"] = []

    booter_quirks = config["Booter"]["Quirks"]
    for key, value in {
        "AvoidRuntimeDefrag": True,
        "EnableSafeModeSlide": True,
        "EnableWriteUnprotector": True,
        "ProvideCustomSlide": True,
        "SetupVirtualMap": True,
        "RebuildAppleMemoryMap": True,
        "SyncRuntimePermissions": True,
    }.items():
        set_existing(booter_quirks, key, value)

    config["DeviceProperties"]["Add"] = {
        "PciRoot(0x0)/Pci(0x2,0x0)": {
            "AAPL,ig-platform-id": bytes.fromhex("00001259"),
            "framebuffer-patch-enable": bytes.fromhex("01000000"),
            "framebuffer-stolenmem": bytes.fromhex("00003001"),
        }
    }
    config["DeviceProperties"]["Delete"] = {}

    config["Kernel"]["Add"] = [
        kext_entry("Lilu.kext", "Patch engine required by several kexts"),
        kext_entry("VirtualSMC.kext", "SMC emulator"),
        kext_entry("SMCProcessor.kext", "VirtualSMC CPU sensor plugin"),
        kext_entry("SMCSuperIO.kext", "VirtualSMC Super I/O sensor plugin"),
        kext_entry("WhateverGreen.kext", "Intel HD 630 graphics support"),
        kext_entry("IntelMausi.kext", "Intel I219V Ethernet"),
        kext_entry("RestrictEvents.kext", "Tahoe update compatibility support"),
        kext_entry("NVMeFix.kext", "NVMe power and compatibility fixes"),
        kext_entry("CtlnaAHCIPort.kext", "SATA AHCI fallback support for Big Sur and newer", min_kernel="20.0.0"),
        kext_entry("AppleALC.kext", "Audio layout injection; analog audio is limited on Tahoe"),
    ]
    config["Kernel"]["Block"] = []
    config["Kernel"]["Force"] = []
    config["Kernel"]["Patch"] = []

    kernel_quirks = config["Kernel"]["Quirks"]
    for key, value in {
        "AppleCpuPmCfgLock": False,
        "AppleXcpmCfgLock": True,
        "DisableIoMapper": True,
        "DisableLinkeditJettison": True,
        "LapicKernelPanic": False,
        "PanicNoKextDump": True,
        "PowerTimeoutKernelPanic": True,
        "SetApfsTrimTimeout": -1,
        "XhciPortLimit": True,
    }.items():
        set_existing(kernel_quirks, key, value)

    config["Misc"]["Boot"]["HideAuxiliary"] = False
    config["Misc"]["Boot"]["ShowPicker"] = True

    misc_debug = config["Misc"]["Debug"]
    for key, value in {
        "AppleDebug": True,
        "ApplePanic": True,
        "DisableWatchDog": True,
        "Target": 67,
    }.items():
        set_existing(misc_debug, key, value)

    misc_security = config["Misc"]["Security"]
    for key, value in {
        "AllowSetDefault": True,
        "BlacklistAppleUpdate": True,
        "DmgLoading": "Signed",
        "ExposeSensitiveData": 6,
        "ScanPolicy": 0,
        "SecureBootModel": "Disabled",
        "Vault": "Optional",
    }.items():
        set_existing(misc_security, key, value)

    config["Misc"]["Tools"] = []

    nvram_add = config["NVRAM"]["Add"]
    nvram_add["7C436110-AB2A-4BBB-A880-FE41995C9F82"] = {
        "boot-args": "-v debug=0x100 keepsyms=1 alcid=1 revpatch=sbvmm forceRenderStandby=0",
        "csr-active-config": bytes.fromhex("00000000"),
        "prev-lang:kbd": bytes.fromhex("656e2d55533a30"),
        "run-efi-updater": "No",
    }
    nvram_add["4D1EDE05-38C7-4A6A-9CC6-4BCCA8B38C14"] = {
        "DefaultBackgroundColor": bytes.fromhex("00000000"),
    }
    config["NVRAM"]["Delete"] = {
        "7C436110-AB2A-4BBB-A880-FE41995C9F82": ["boot-args"],
        "4D1FDA02-38C7-4A6A-9CC6-4BCCA8B30102": [],
    }

    platform_info = config["PlatformInfo"]
    platform_info["Automatic"] = True
    generic = platform_info["Generic"]
    generic["AdviseFeatures"] = False
    generic["MLB"] = smbios["MLB"]
    generic["MaxBIOSVersion"] = False
    generic["ProcessorType"] = 0
    generic["ROM"] = smbios["ROM"]
    generic["SpoofVendor"] = True
    generic["SystemMemoryStatus"] = "Auto"
    generic["SystemProductName"] = smbios["SystemProductName"]
    generic["SystemSerialNumber"] = smbios["SystemSerialNumber"]
    generic["SystemUUID"] = smbios["SystemUUID"]
    platform_info["UpdateDataHub"] = True
    platform_info["UpdateNVRAM"] = True
    platform_info["UpdateSMBIOS"] = True
    platform_info["UpdateSMBIOSMode"] = "Create"

    config["UEFI"]["Drivers"] = [
        driver_entry("HfsPlus.efi", "HFS+ filesystem support"),
        driver_entry("OpenRuntime.efi", "OpenCore runtime services"),
    ]

    uefi_quirks = config["UEFI"]["Quirks"]
    for key, value in {
        "RequestBootVarRouting": True,
        "UnblockFsConnect": False,
    }.items():
        set_existing(uefi_quirks, key, value)

    destination.parent.mkdir(parents=True, exist_ok=True)
    with destination.open("wb") as handle:
        plistlib.dump(config, handle, sort_keys=False)


def copy_kexts(extracted):
    kext_sources = {}
    for name, root in extracted.items():
        if name == "OpenCorePkg":
            continue
        for kext in root.rglob("*.kext"):
            kext_sources[kext.name] = kext

    wanted = [
        "Lilu.kext",
        "VirtualSMC.kext",
        "SMCProcessor.kext",
        "SMCSuperIO.kext",
        "WhateverGreen.kext",
        "IntelMausi.kext",
        "RestrictEvents.kext",
        "NVMeFix.kext",
        "CtlnaAHCIPort.kext",
        "AppleALC.kext",
    ]

    for kext_name in wanted:
        source = kext_sources.get(kext_name)
        if not source:
            raise FileNotFoundError(f"Could not find {kext_name} in downloaded releases")
        copy_tree(source, EFI / "OC" / "Kexts" / kext_name)


def main():
    DOWNLOADS.mkdir(exist_ok=True)
    reset_directory(BUILD)
    reset_directory(EFI)

    extracted = {}
    versions = {
        "target": {
            "macOS": "macOS Tahoe 26.5",
            "hardware": "Intel Core i3-7100 / ASUS ROG Strix H270F Gaming / Intel HD 630",
            "smbios": SMBIOS,
        },
        "releases": {},
        "downloads": {},
    }

    for local_name, repo in RELEASE_REPOS.items():
        release = request_json(f"https://api.github.com/repos/{repo}/releases/latest")
        asset = select_release_zip(release)
        metadata_path = DOWNLOADS / f"{local_name}-latest.json"
        metadata_path.write_text(json.dumps(release, indent=2), encoding="utf-8")

        tag = release["tag_name"]
        asset_path = DOWNLOADS / asset["name"]
        print(f"Downloading {local_name} {tag}: {asset['name']}")
        download(asset["browser_download_url"], asset_path)

        extract_dir = BUILD / f"{local_name}-{tag}"
        extract_zip(asset_path, extract_dir)
        extracted[local_name] = extract_dir

        versions["releases"][local_name] = {
            "repo": repo,
            "tag": tag,
            "asset": asset["name"],
            "url": release["html_url"],
        }
        versions["downloads"][asset["name"]] = str(asset_path.relative_to(ROOT))

    print("Downloading HfsPlus.efi")
    hfsplus_path = DOWNLOADS / "HfsPlus.efi"
    download(HFSPLUS_URL, hfsplus_path)
    versions["downloads"]["HfsPlus.efi"] = str(hfsplus_path.relative_to(ROOT))
    versions["releases"]["HfsPlus"] = {
        "repo": "acidanthera/OcBinaryData",
        "path": "Drivers/HfsPlus.efi",
        "url": HFSPLUS_URL,
    }

    print("Downloading CtlnaAHCIPort.kext")
    ctlna_zip_path = DOWNLOADS / "CtlnaAHCIPort.kext.zip"
    download(CTLNAAHCIPORT_URL, ctlna_zip_path)
    ctlna_extract_dir = BUILD / "CtlnaAHCIPort"
    extract_zip(ctlna_zip_path, ctlna_extract_dir)
    extracted["CtlnaAHCIPort"] = ctlna_extract_dir
    versions["downloads"]["CtlnaAHCIPort.kext.zip"] = str(ctlna_zip_path.relative_to(ROOT))
    versions["releases"]["CtlnaAHCIPort"] = {
        "repo": "dortania/OpenCore-Install-Guide",
        "path": "extra-files/CtlnaAHCIPort.kext.zip",
        "url": CTLNAAHCIPORT_URL,
    }

    for ssdt_name, url in SSDT_URLS.items():
        print(f"Downloading {ssdt_name}")
        ssdt_path = DOWNLOADS / ssdt_name
        download(url, ssdt_path)
        versions["downloads"][ssdt_name] = str(ssdt_path.relative_to(ROOT))

    oc_dir = extracted["OpenCorePkg"]
    for utility_name in ["macserial.linux", "ocvalidate.linux"]:
        for utility_path in oc_dir.rglob(utility_name):
            if utility_path.is_file():
                make_executable(utility_path)

    copy_file(require_file(oc_dir / "X64" / "EFI" / "BOOT" / "BOOTx64.efi"), EFI / "BOOT" / "BOOTx64.efi")
    copy_file(require_file(oc_dir / "X64" / "EFI" / "OC" / "OpenCore.efi"), EFI / "OC" / "OpenCore.efi")
    copy_file(require_file(oc_dir / "X64" / "EFI" / "OC" / "Drivers" / "OpenRuntime.efi"), EFI / "OC" / "Drivers" / "OpenRuntime.efi")
    copy_file(hfsplus_path, EFI / "OC" / "Drivers" / "HfsPlus.efi")

    for ssdt_name in SSDT_URLS:
        copy_file(DOWNLOADS / ssdt_name, EFI / "OC" / "ACPI" / ssdt_name)

    copy_kexts(extracted)

    sample_plist = find_one(oc_dir, "Sample.plist")
    smbios = generate_smbios(oc_dir)
    versions["smbios"] = {
        "SystemProductName": smbios["SystemProductName"],
        "SystemSerialNumber": smbios["SystemSerialNumber"],
        "MLB": smbios["MLB"],
        "SystemUUID": smbios["SystemUUID"],
        "ROM": smbios["ROM"].hex().upper(),
    }
    configure_plist(sample_plist, EFI / "OC" / "config.plist", smbios)

    versions_path = BUILD / "versions.json"
    versions_path.write_text(json.dumps(versions, indent=2), encoding="utf-8")
    print(f"Wrote {versions_path.relative_to(ROOT)}")
    print(f"Wrote {EFI.relative_to(ROOT)}/OC/config.plist")


if __name__ == "__main__":
    try:
        main()
    except Exception as error:
        print(f"build_efi.py: {error}", file=sys.stderr)
        sys.exit(1)
