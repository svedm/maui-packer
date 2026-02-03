# MAUI Assembly Packer

Extract and repack .NET MAUI Android assemblies from `libassemblies.*.blob.so` files.

This tool allows you to extract DLL assemblies from MAUI Android applications, modify them using tools like dnSpy or ILSpy, and repack them back into a working APK.

## Features

- Extract all DLL assemblies from `libassemblies.arm64-v8a.blob.so` or `libassemblies.armeabi-v7a.blob.so`
- Repack modified DLLs back into the blob.so file
- Preserves original compression for unchanged files (critical for app stability)
- Handles both compressed (XALZ/LZ4) and uncompressed assemblies
- Updates ELF section headers when payload size changes

## Installation

```bash
pip install -r requirements.txt
```

## Usage

### Extract assemblies

```bash
python3 maui_packer.py extract <blob.so> <output_dir>
```

Example:
```bash
python3 maui_packer.py extract lib/arm64-v8a/libassemblies.arm64-v8a.blob.so extracted_dlls/
```

This will:
- Extract all DLL files to the output directory
- Create a `_metadata.bin` file needed for repacking

### Repack assemblies

```bash
python3 maui_packer.py repack <original.so> <dll_dir> <output.so>
```

Example:
```bash
python3 maui_packer.py repack lib/arm64-v8a/libassemblies.arm64-v8a.blob.so extracted_dlls/ lib/arm64-v8a/libassemblies.arm64-v8a.blob.so
```

## Full APK Patching Workflow

For a complete APK patching workflow, use the included `patch_apk.sh` script:

```bash
./patch_apk.sh input.apk output.apk
```

This script will:
1. Decompile APK with apktool
2. Extract assemblies from both arm64 and arm32 architectures
3. Wait for you to patch DLLs in the `patched_dlls/` folder
4. Repack assemblies back into the blob.so files
5. Remove AOT compiled files (required for patched apps to work)
6. Rebuild APK with apktool

After running the script, sign the APK:
```bash
# Create debug keystore (first time only)
keytool -genkey -v -keystore debug.keystore -alias debug -keyalg RSA -keysize 2048 -validity 10000 -storepass android -keypass android -dname 'CN=Debug'

# Sign the APK
apksigner sign --ks debug.keystore --ks-pass pass:android output.apk
```

## Requirements

- Python 3.6+
- apktool (for APK decompile/recompile)
- apksigner or jarsigner (for signing)
- keytool (for creating keystores)

## How It Works

### XABA Format

MAUI Android apps store assemblies in a custom format called XABA (Xamarin Android Blob Assemblies) embedded in the `payload` section of an ELF shared library.

Structure:
```
Header (20 bytes):
  - Magic: "XABA" (4 bytes)
  - Version (4 bytes)
  - Entry count (4 bytes)
  - Index entry count (4 bytes)
  - Index size (4 bytes)

Index (hash table for fast lookup)
Descriptors (28 bytes each)
Names (length-prefixed strings)
Assembly data (XALZ compressed or raw)
```

### XALZ Compression

Individual assemblies are compressed using LZ4 with a custom header:
```
XALZ Header (12 bytes):
  - Magic: "XALZ" (4 bytes)
  - Descriptor index (4 bytes)
  - Uncompressed size (4 bytes)

Compressed data (LZ4 block format)
```

### Why Remove AOT Files?

MAUI apps often include AOT (Ahead-of-Time) compiled native code (`libaot-*.so` files). When you modify a DLL, the AOT code becomes invalid and causes crashes. Removing AOT files forces the runtime to use JIT compilation instead.

### Preserving Compression

The `libxamarin-app.so` library contains hash tables that verify assembly integrity. If you recompress unchanged files, the hashes will differ and the app will crash. This tool preserves the original compressed bytes for unmodified assemblies to maintain compatibility.

## Troubleshooting

### App crashes on startup

1. Make sure you removed AOT files (`libaot-*.so`)
2. Check that you're using the same DLLs for both arm64 and arm32 (if both architectures are present)
3. Verify the APK is properly signed

### "Payload section not found" error

The .so file doesn't have the expected structure. Make sure you're working with a MAUI app (not Xamarin.Forms or other framework).

### Modified DLL causes crash

Some DLLs may have dependencies or be verified by the app. Try making minimal changes and test incrementally.

## License

MIT License

## Credits

Inspired by [pyxamstore](https://github.com/nickcapt/pyxamstore) and [pymauistore](https://github.com/nickcapt/pymauistore).
