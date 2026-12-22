"""Print the entitlements a simulator build carries, and fail unless HealthKit is among them.

    python -I entitlements.py path/to/healthsync.app

HealthKit refuses an app without com.apple.developer.healthkit. A simulator build is signed ad hoc
(CODE_SIGN_IDENTITY=-), and Xcode may put its entitlements in the signature or only in the
binary's __TEXT,__entitlements section, which the simulator reads instead. Both are printed, and
either one is enough.
"""

import plistlib
import struct
import subprocess
import sys
from pathlib import Path

KEY = "com.apple.developer.healthkit"
FAT_MAGIC = 0xCAFEBABE
MH_MAGIC_64 = 0xFEEDFACF
LC_SEGMENT_64 = 0x19


def signed(app: Path) -> bytes:
    """The entitlements in the code signature, as codesign prints them."""
    out = subprocess.run(["codesign", "-d", "--entitlements", ":-", str(app)], capture_output=True)
    return out.stdout


def section(data: bytes, offset: int = 0) -> bytes:
    """The __TEXT,__entitlements section of a Mach-O file, or of each slice of a fat one."""
    (magic,) = struct.unpack_from(">I", data, offset)
    if magic == FAT_MAGIC:
        (count,) = struct.unpack_from(">I", data, offset + 4)
        slices = [struct.unpack_from(">IIIII", data, offset + 8 + 20 * i) for i in range(count)]
        return next((found for _, _, start, _, _ in slices if (found := section(data, start))), b"")
    (magic,) = struct.unpack_from("<I", data, offset)
    if magic != MH_MAGIC_64:
        return b""
    ncmds = struct.unpack_from("<I", data, offset + 16)[0]
    at = offset + 32
    for _ in range(ncmds):
        cmd, size = struct.unpack_from("<II", data, at)
        if cmd == LC_SEGMENT_64:
            nsects = struct.unpack_from("<I", data, at + 64)[0]
            for i in range(nsects):
                s = at + 72 + 80 * i
                name, segment = data[s:s + 16].rstrip(b"\0"), data[s + 16:s + 32].rstrip(b"\0")
                if (segment, name) == (b"__TEXT", b"__entitlements"):
                    sect_size = struct.unpack_from("<Q", data, s + 40)[0]
                    sect_offset = struct.unpack_from("<I", data, s + 48)[0]
                    return data[offset + sect_offset:offset + sect_offset + sect_size]
        at += size
    return b""


def has_key(raw: bytes) -> bool:
    try:
        return KEY in plistlib.loads(raw.rstrip(b"\0"))
    except Exception:
        return False


def main() -> None:
    if len(sys.argv) != 2:
        raise SystemExit("usage: entitlements.py path/to/App.app")
    app = Path(sys.argv[1])
    binary = app / plistlib.loads((app / "Info.plist").read_bytes())["CFBundleExecutable"]
    sources = {"the code signature": signed(app), "the binary's __TEXT,__entitlements section": section(binary.read_bytes())}
    for where, raw in sources.items():
        print(f"In {where}:")
        print(raw.decode(errors="replace").strip() or "(nothing)")
    if not any(has_key(raw) for raw in sources.values()):
        raise SystemExit(f"Failed, the app has no {KEY} entitlement, so HealthKit will refuse it.")
    print(f"The app has the {KEY} entitlement.")


if __name__ == "__main__":
    main()
