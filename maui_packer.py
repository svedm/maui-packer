#!/usr/bin/env python3
"""
MAUI Assembly Store Packer/Unpacker

Extracts and repacks .NET MAUI Android assemblies from libassemblies.*.blob.so files.
Supports patching DLLs and rebuilding the blob.so file.

Usage:
    Extract:  python3 maui_packer.py extract <blob.so> <output_dir>
    Repack:   python3 maui_packer.py repack <blob.so> <dll_dir> <output.so>
"""

import struct
import sys
import os
import shutil
import lz4.block
from elftools.elf.elffile import ELFFile


XABA_MAGIC = b'XABA'
XALZ_MAGIC = b'XALZ'


class AssemblyStore:
    def __init__(self):
        self.header = None
        self.index_data = None
        self.descriptors = []
        self.names = []
        self.assembly_data = []  # List of (compressed_data, is_compressed, uncompressed_size)

    def load_from_payload(self, payload_data):
        """Load assembly store from payload binary data."""
        data = payload_data

        # Parse header (20 bytes)
        if data[:4] != XABA_MAGIC:
            raise ValueError("Invalid XABA magic")

        self.header = {
            'magic': data[:4],
            'version': struct.unpack('<I', data[4:8])[0],
            'entry_count': struct.unpack('<I', data[8:12])[0],
            'index_entry_count': struct.unpack('<I', data[12:16])[0],
            'index_size': struct.unpack('<I', data[16:20])[0],
        }

        print(f"Header: version=0x{self.header['version']:08x}, entries={self.header['entry_count']}")

        # Save index data as-is (we won't modify it since names stay the same)
        index_start = 20
        index_end = index_start + self.header['index_size']
        self.index_data = data[index_start:index_end]

        # Parse descriptors (28 bytes each)
        desc_start = index_end
        pos = desc_start
        self.descriptors = []
        for i in range(self.header['entry_count']):
            vals = struct.unpack('<7I', data[pos:pos+28])
            desc = {
                'mapping_index': vals[0],
                'data_offset': vals[1],
                'data_size': vals[2],
                'debug_offset': vals[3],
                'debug_size': vals[4],
                'config_offset': vals[5],
                'config_size': vals[6],
            }
            self.descriptors.append(desc)
            pos += 28

        # Parse names
        self.names = []
        for i in range(self.header['entry_count']):
            name_len = struct.unpack('<I', data[pos:pos+4])[0]
            name = data[pos+4:pos+4+name_len].decode('utf-8')
            self.names.append(name)
            pos += 4 + name_len

        self.names_end_offset = pos

        # Load assembly data
        self.assembly_data = []
        for i, desc in enumerate(self.descriptors):
            offset = desc['data_offset']
            size = desc['data_size']
            asm_data = data[offset:offset+size]

            is_compressed = asm_data[:4] == XALZ_MAGIC
            if is_compressed:
                uncompressed_size = struct.unpack('<I', asm_data[8:12])[0]
            else:
                uncompressed_size = size

            self.assembly_data.append({
                'data': asm_data,
                'is_compressed': is_compressed,
                'uncompressed_size': uncompressed_size,
            })

    def extract_assemblies(self, output_dir):
        """Extract all assemblies to output directory."""
        os.makedirs(output_dir, exist_ok=True)

        for i, (desc, name) in enumerate(zip(self.descriptors, self.names)):
            asm_info = self.assembly_data[i]
            asm_data = asm_info['data']

            if asm_info['is_compressed']:
                # Decompress XALZ
                try:
                    compressed_payload = asm_data[12:]
                    decompressed = lz4.block.decompress(
                        compressed_payload,
                        uncompressed_size=asm_info['uncompressed_size']
                    )
                    asm_data = decompressed
                except Exception as e:
                    print(f"Warning: Failed to decompress {name}: {e}")
                    continue

            # Add .dll extension if not present
            out_name = name if name.endswith('.dll') else name + '.dll'
            out_path = os.path.join(output_dir, out_name)

            # Create subdirectories if needed
            os.makedirs(os.path.dirname(out_path) if os.path.dirname(out_path) else output_dir, exist_ok=True)

            with open(out_path, 'wb') as f:
                f.write(asm_data)

            print(f"Extracted: {out_name} ({len(asm_data)} bytes)")

        # Save metadata for repacking
        metadata_path = os.path.join(output_dir, '_metadata.bin')
        self._save_metadata(metadata_path)
        print(f"\nSaved metadata to {metadata_path}")

    def _save_metadata(self, path):
        """Save metadata needed for repacking."""
        with open(path, 'wb') as f:
            # Header
            f.write(self.header['magic'])
            f.write(struct.pack('<4I',
                self.header['version'],
                self.header['entry_count'],
                self.header['index_entry_count'],
                self.header['index_size']
            ))
            # Index data
            f.write(self.index_data)
            # Descriptor mapping_index values and other fields we need to preserve
            for desc in self.descriptors:
                f.write(struct.pack('<I', desc['mapping_index']))
                f.write(struct.pack('<I', desc['debug_offset']))
                f.write(struct.pack('<I', desc['debug_size']))
                f.write(struct.pack('<I', desc['config_offset']))
                f.write(struct.pack('<I', desc['config_size']))
            # Names
            for name in self.names:
                name_bytes = name.encode('utf-8')
                f.write(struct.pack('<I', len(name_bytes)))
                f.write(name_bytes)

    def load_from_metadata(self, metadata_path):
        """Load store structure from metadata file."""
        with open(metadata_path, 'rb') as f:
            data = f.read()

        pos = 0
        # Header
        self.header = {
            'magic': data[pos:pos+4],
            'version': struct.unpack('<I', data[pos+4:pos+8])[0],
            'entry_count': struct.unpack('<I', data[pos+8:pos+12])[0],
            'index_entry_count': struct.unpack('<I', data[pos+12:pos+16])[0],
            'index_size': struct.unpack('<I', data[pos+16:pos+20])[0],
        }
        pos = 20

        # Index
        self.index_data = data[pos:pos+self.header['index_size']]
        pos += self.header['index_size']

        # Descriptors (partial - we'll fill in offsets/sizes during repack)
        self.descriptors = []
        for i in range(self.header['entry_count']):
            desc = {
                'mapping_index': struct.unpack('<I', data[pos:pos+4])[0],
                'debug_offset': struct.unpack('<I', data[pos+4:pos+8])[0],
                'debug_size': struct.unpack('<I', data[pos+8:pos+12])[0],
                'config_offset': struct.unpack('<I', data[pos+12:pos+16])[0],
                'config_size': struct.unpack('<I', data[pos+16:pos+20])[0],
                'data_offset': 0,  # Will be calculated
                'data_size': 0,    # Will be calculated
            }
            self.descriptors.append(desc)
            pos += 20

        # Names
        self.names = []
        for i in range(self.header['entry_count']):
            name_len = struct.unpack('<I', data[pos:pos+4])[0]
            name = data[pos+4:pos+4+name_len].decode('utf-8')
            self.names.append(name)
            pos += 4 + name_len

    def repack_from_directory(self, dll_dir, original_store=None):
        """Load assemblies from directory. If original_store provided, preserve compression for unchanged files."""
        self.assembly_data = []

        for i, name in enumerate(self.names):
            dll_name = name if name.endswith('.dll') else name + '.dll'
            dll_path = os.path.join(dll_dir, dll_name)

            if not os.path.exists(dll_path):
                raise FileNotFoundError(f"Missing assembly: {dll_path}")

            with open(dll_path, 'rb') as f:
                dll_data = f.read()

            # Check if file was modified by comparing with original
            use_original_compression = False
            if original_store and i < len(original_store.assembly_data):
                orig_asm = original_store.assembly_data[i]
                if orig_asm['is_compressed']:
                    # Decompress original and compare
                    try:
                        orig_compressed = orig_asm['data'][12:]
                        orig_decompressed = lz4.block.decompress(
                            orig_compressed,
                            uncompressed_size=orig_asm['uncompressed_size']
                        )
                        if orig_decompressed == dll_data:
                            # File unchanged - use original compressed data
                            use_original_compression = True
                            self.assembly_data.append(orig_asm)
                            print(f"Unchanged: {dll_name} (keeping original compression)")
                            continue
                    except:
                        pass

            # File was modified or no original
            # Check if original was uncompressed
            if original_store and i < len(original_store.assembly_data):
                orig_asm = original_store.assembly_data[i]
                if not orig_asm['is_compressed']:
                    # Keep uncompressed format
                    self.assembly_data.append({
                        'data': dll_data,
                        'is_compressed': False,
                        'uncompressed_size': len(dll_data),
                    })
                    print(f"Modified (uncompressed): {dll_name} ({len(dll_data)} bytes)")
                    continue

            # Compress fresh
            compressed = lz4.block.compress(dll_data, mode='high_compression', store_size=False)

            # Build XALZ header: magic (4) + descriptor_index (4) + uncompressed_size (4)
            xalz_data = XALZ_MAGIC
            xalz_data += struct.pack('<I', i)  # descriptor index
            xalz_data += struct.pack('<I', len(dll_data))  # uncompressed size
            xalz_data += compressed

            self.assembly_data.append({
                'data': xalz_data,
                'is_compressed': True,
                'uncompressed_size': len(dll_data),
            })

            print(f"Modified (compressed): {dll_name} ({len(dll_data)} -> {len(xalz_data)} bytes)")

    def build_payload(self):
        """Build the complete payload binary."""
        # Calculate data offset (after header + index + descriptors + names)
        header_size = 20
        index_size = len(self.index_data)
        descriptors_size = len(self.descriptors) * 28

        # Calculate names size
        names_data = b''
        for name in self.names:
            name_bytes = name.encode('utf-8')
            names_data += struct.pack('<I', len(name_bytes))
            names_data += name_bytes

        data_start = header_size + index_size + descriptors_size + len(names_data)

        # Update descriptor offsets
        current_offset = data_start
        for i, desc in enumerate(self.descriptors):
            desc['data_offset'] = current_offset
            desc['data_size'] = len(self.assembly_data[i]['data'])
            current_offset += desc['data_size']

        # Build payload
        payload = b''

        # Header
        payload += self.header['magic']
        payload += struct.pack('<4I',
            self.header['version'],
            self.header['entry_count'],
            self.header['index_entry_count'],
            self.header['index_size']
        )

        # Index
        payload += self.index_data

        # Descriptors
        for desc in self.descriptors:
            payload += struct.pack('<7I',
                desc['mapping_index'],
                desc['data_offset'],
                desc['data_size'],
                desc['debug_offset'],
                desc['debug_size'],
                desc['config_offset'],
                desc['config_size']
            )

        # Names
        payload += names_data

        # Verify data_start alignment
        assert len(payload) == data_start, f"Payload size mismatch: {len(payload)} vs {data_start}"

        # Assembly data
        for asm in self.assembly_data:
            payload += asm['data']

        return payload


def extract_payload_from_so(so_path):
    """Extract payload section from .so file."""
    with open(so_path, 'rb') as f:
        elf = ELFFile(f)
        section = elf.get_section_by_name('payload')
        if not section:
            raise ValueError("Payload section not found in .so file")
        return section.data()


def inject_payload_to_so(original_so, payload_data, output_so):
    """Inject new payload into .so file."""
    # First, read the entire file
    with open(original_so, 'rb') as f:
        original_data = f.read()

    # Parse ELF to find payload section
    from io import BytesIO
    elf = ELFFile(BytesIO(original_data))

    section = elf.get_section_by_name('payload')
    if not section:
        raise ValueError("Payload section not found")

    payload_offset = section.header.sh_offset
    original_size = section.header.sh_size
    elfclass = elf.elfclass

    print(f"Original payload: offset=0x{payload_offset:x}, size={original_size}")
    print(f"New payload size: {len(payload_data)}")

    so_data = bytearray(original_data)

    if len(payload_data) > original_size:
        print(f"WARNING: New payload is larger than original!")
        print(f"  Original: {original_size} bytes")
        print(f"  New: {len(payload_data)} bytes")
        print(f"  Difference: {len(payload_data) - original_size} bytes")

        size_diff = len(payload_data) - original_size

        # Build new file: everything before payload + new payload + everything after
        new_data = bytearray(original_data[:payload_offset])
        new_data.extend(payload_data)
        new_data.extend(original_data[payload_offset + original_size:])

        # Update ELF headers for size change
        e_shoff = struct.unpack('<Q' if elfclass == 64 else '<I',
                               original_data[0x28:0x30] if elfclass == 64 else original_data[0x20:0x24])[0]
        e_shentsize = struct.unpack('<H', original_data[0x3a:0x3c] if elfclass == 64 else original_data[0x2e:0x30])[0]
        e_shnum = struct.unpack('<H', original_data[0x3c:0x3e] if elfclass == 64 else original_data[0x30:0x32])[0]

        # Adjust section header offset if it's after payload
        if e_shoff > payload_offset:
            new_shoff = e_shoff + size_diff
            if elfclass == 64:
                new_data[0x28:0x30] = struct.pack('<Q', new_shoff)
            else:
                new_data[0x20:0x24] = struct.pack('<I', new_shoff)

        # Update section headers
        for i in range(e_shnum):
            sh_offset_in_file = e_shoff + i * e_shentsize
            if sh_offset_in_file > payload_offset:
                sh_offset_in_file += size_diff

            if elfclass == 64:
                sh_offset = struct.unpack('<Q', new_data[sh_offset_in_file+0x18:sh_offset_in_file+0x20])[0]

                if sh_offset == payload_offset:
                    # This is the payload section - update size
                    new_data[sh_offset_in_file+0x20:sh_offset_in_file+0x28] = struct.pack('<Q', len(payload_data))
                elif sh_offset > payload_offset:
                    # Section after payload - update offset
                    new_data[sh_offset_in_file+0x18:sh_offset_in_file+0x20] = struct.pack('<Q', sh_offset + size_diff)

        so_data = new_data
    else:
        # Payload fits or is smaller - just replace and pad
        so_data[payload_offset:payload_offset+len(payload_data)] = payload_data

        if len(payload_data) < original_size:
            # Pad with zeros
            padding = original_size - len(payload_data)
            so_data[payload_offset+len(payload_data):payload_offset+original_size] = b'\x00' * padding
            print(f"Padded with {padding} zero bytes")

    with open(output_so, 'wb') as f:
        f.write(so_data)

    print(f"Written: {output_so}")


def cmd_extract(so_path, output_dir):
    """Extract assemblies from .so file."""
    print(f"Extracting from: {so_path}")
    print(f"Output directory: {output_dir}")

    # Extract payload
    payload = extract_payload_from_so(so_path)

    # Load and extract
    store = AssemblyStore()
    store.load_from_payload(payload)
    store.extract_assemblies(output_dir)

    print(f"\nExtracted {len(store.names)} assemblies")


def cmd_repack(original_so, dll_dir, output_so):
    """Repack assemblies into new .so file."""
    print(f"Original .so: {original_so}")
    print(f"DLL directory: {dll_dir}")
    print(f"Output .so: {output_so}")

    # Load original store to preserve compression for unchanged files
    original_payload = extract_payload_from_so(original_so)
    original_store = AssemblyStore()
    original_store.load_from_payload(original_payload)

    # Load metadata
    metadata_path = os.path.join(dll_dir, '_metadata.bin')
    if not os.path.exists(metadata_path):
        raise FileNotFoundError(f"Metadata file not found: {metadata_path}")

    store = AssemblyStore()
    store.load_from_metadata(metadata_path)

    # Load assemblies, preserving original compression for unchanged files
    store.repack_from_directory(dll_dir, original_store=original_store)

    # Build new payload
    payload = store.build_payload()
    print(f"\nNew payload size: {len(payload)} bytes")

    # Inject into .so
    inject_payload_to_so(original_so, payload, output_so)


def main():
    if len(sys.argv) < 2:
        print(__doc__)
        sys.exit(1)

    cmd = sys.argv[1]

    if cmd == 'extract':
        if len(sys.argv) != 4:
            print("Usage: python3 maui_packer.py extract <blob.so> <output_dir>")
            sys.exit(1)
        cmd_extract(sys.argv[2], sys.argv[3])

    elif cmd == 'repack':
        if len(sys.argv) != 5:
            print("Usage: python3 maui_packer.py repack <original.so> <dll_dir> <output.so>")
            sys.exit(1)
        cmd_repack(sys.argv[2], sys.argv[3], sys.argv[4])

    else:
        print(f"Unknown command: {cmd}")
        print(__doc__)
        sys.exit(1)


if __name__ == '__main__':
    main()
