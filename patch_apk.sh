#!/bin/bash
set -e

# MAUI APK Patcher Script
# Usage: ./patch_apk.sh <input.apk> <output.apk>

if [ "$#" -lt 2 ]; then
    echo "Usage: $0 <input.apk> <output.apk>"
    echo ""
    echo "This script will:"
    echo "  1. Extract assemblies from APK"
    echo "  2. Let you patch DLLs in 'patched_dlls' folder"
    echo "  3. Repack and create new APK (without AOT)"
    exit 1
fi

INPUT_APK="$1"
OUTPUT_APK="$2"
WORK_DIR="patch_work"
SCRIPT_DIR="$(cd "$(dirname "$0")" && pwd)"

echo "=== MAUI APK Patcher ==="
echo "Input:  $INPUT_APK"
echo "Output: $OUTPUT_APK"
echo ""

# Clean up previous work
rm -rf "$WORK_DIR"
mkdir -p "$WORK_DIR"

# Step 1: Decompile APK with apktool
echo "[1/6] Decompiling APK with apktool..."
apktool d -f -o "$WORK_DIR/apk" "$INPUT_APK"

# Step 2: Extract assemblies from both architectures
echo "[2/6] Extracting assemblies..."

mkdir -p "$WORK_DIR/dlls_arm64"
mkdir -p "$WORK_DIR/dlls_arm32"

if [ -f "$WORK_DIR/apk/lib/arm64-v8a/libassemblies.arm64-v8a.blob.so" ]; then
    python3 "$SCRIPT_DIR/maui_packer.py" extract \
        "$WORK_DIR/apk/lib/arm64-v8a/libassemblies.arm64-v8a.blob.so" \
        "$WORK_DIR/dlls_arm64" > /dev/null
    # Backup metadata
    cp "$WORK_DIR/dlls_arm64/_metadata.bin" "$WORK_DIR/dlls_arm64/_metadata.bin.bak"
    echo "  - Extracted arm64-v8a assemblies"
fi

if [ -f "$WORK_DIR/apk/lib/armeabi-v7a/libassemblies.armeabi-v7a.blob.so" ]; then
    python3 "$SCRIPT_DIR/maui_packer.py" extract \
        "$WORK_DIR/apk/lib/armeabi-v7a/libassemblies.armeabi-v7a.blob.so" \
        "$WORK_DIR/dlls_arm32" > /dev/null
    # Backup metadata
    cp "$WORK_DIR/dlls_arm32/_metadata.bin" "$WORK_DIR/dlls_arm32/_metadata.bin.bak"
    echo "  - Extracted armeabi-v7a assemblies"
fi

# Step 3: Create patched_dlls folder with arm64 DLLs (they're usually identical)
echo "[3/6] Preparing DLLs for patching..."
mkdir -p patched_dlls
cp -r "$WORK_DIR/dlls_arm64/"* patched_dlls/ 2>/dev/null || cp -r "$WORK_DIR/dlls_arm32/"* patched_dlls/

echo ""
echo "============================================"
echo "DLLs extracted to: patched_dlls/"
echo ""
echo "Now patch the DLLs you need (using dnSpy, ILSpy, etc.)"
echo "Press ENTER when done patching..."
echo "============================================"
read -r

# Step 4: Repack assemblies
echo "[4/6] Repacking assemblies..."

# For ARM64: copy patched DLLs over original ARM64 extraction, then repack
if [ -f "$WORK_DIR/apk/lib/arm64-v8a/libassemblies.arm64-v8a.blob.so" ]; then
    # Copy patched DLLs over ARM64 originals (keeps arch-specific DLLs intact)
    cp -r patched_dlls/* "$WORK_DIR/dlls_arm64/" 2>/dev/null || true
    # Restore original metadata
    cp "$WORK_DIR/dlls_arm64/_metadata.bin.bak" "$WORK_DIR/dlls_arm64/_metadata.bin" 2>/dev/null || true

    python3 "$SCRIPT_DIR/maui_packer.py" repack \
        "$WORK_DIR/apk/lib/arm64-v8a/libassemblies.arm64-v8a.blob.so" \
        "$WORK_DIR/dlls_arm64" \
        "$WORK_DIR/apk/lib/arm64-v8a/libassemblies.arm64-v8a.blob.so" 2>&1 | tail -3
    echo "  - Repacked arm64-v8a"
fi

# For ARM32: copy patched DLLs over original ARM32 extraction, then repack
if [ -f "$WORK_DIR/apk/lib/armeabi-v7a/libassemblies.armeabi-v7a.blob.so" ]; then
    # Copy patched DLLs over ARM32 originals (keeps arch-specific DLLs intact)
    cp -r patched_dlls/* "$WORK_DIR/dlls_arm32/" 2>/dev/null || true
    # Restore original metadata
    cp "$WORK_DIR/dlls_arm32/_metadata.bin.bak" "$WORK_DIR/dlls_arm32/_metadata.bin" 2>/dev/null || true

    python3 "$SCRIPT_DIR/maui_packer.py" repack \
        "$WORK_DIR/apk/lib/armeabi-v7a/libassemblies.armeabi-v7a.blob.so" \
        "$WORK_DIR/dlls_arm32" \
        "$WORK_DIR/apk/lib/armeabi-v7a/libassemblies.armeabi-v7a.blob.so" 2>&1 | tail -3
    echo "  - Repacked armeabi-v7a"
fi

# Step 5: Remove AOT files
echo "[5/6] Removing AOT compiled files..."
rm -f "$WORK_DIR/apk/lib/arm64-v8a/libaot-"*.so 2>/dev/null && echo "  - Removed arm64-v8a AOT files" || true
rm -f "$WORK_DIR/apk/lib/armeabi-v7a/libaot-"*.so 2>/dev/null && echo "  - Removed armeabi-v7a AOT files" || true

# Step 6: Rebuild APK with apktool
echo "[6/6] Building APK with apktool..."
apktool b "$WORK_DIR/apk" -o "$OUTPUT_APK"

echo ""
echo "============================================"
echo "APK created: $OUTPUT_APK"
echo ""
echo "Now you need to sign it:"
echo "  apksigner sign --ks your-keystore.jks $OUTPUT_APK"
echo ""
echo "Or create a debug keystore and sign:"
echo "  keytool -genkey -v -keystore debug.keystore -alias debug -keyalg RSA -keysize 2048 -validity 10000 -storepass android -keypass android -dname 'CN=Debug'"
echo "  apksigner sign --ks debug.keystore --ks-pass pass:android $OUTPUT_APK"
echo "============================================"

# Cleanup
rm -rf "$WORK_DIR"
