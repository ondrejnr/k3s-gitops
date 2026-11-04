"""Convert a qcow2 image to a raw disk file without qemu-img.

Supports standalone qcow2 version 2 and 3 images: no backing file, no
encryption, no external data file, no extended L2 entries, and zlib
compression. That covers the official CentOS Stream GenericCloud images.
"""

import argparse
import os
import struct
import sys
import zlib

L1_OFFSET_MASK = 0x00FFFFFFFFFFFE00
L2_OFFSET_MASK = 0x00FFFFFFFFFFFE00
COMPRESSED = 1 << 62
ZERO = 1
INCOMPAT_DIRTY = 1 << 0
INCOMPAT_COMPRESSION = 1 << 3


def read_header(image):
    header = image.read(112)
    magic, version, backing_offset, _, cluster_bits, size, crypt, l1_size, l1_offset = struct.unpack(
        ">4sIQIIQIIQ", header[:48]
    )
    if magic != b"QFI\xfb" or version not in (2, 3):
        raise ValueError("not a qcow2 version 2 or 3 image")
    if backing_offset:
        raise ValueError("images with a backing file are not supported")
    if crypt:
        raise ValueError("encrypted images are not supported")
    incompatible = 0
    compression_type = 0
    if version == 3:
        incompatible = struct.unpack(">Q", header[72:80])[0]
        header_length = struct.unpack(">I", header[100:104])[0]
        if header_length > 104:
            compression_type = header[104]
    if incompatible & ~(INCOMPAT_DIRTY | INCOMPAT_COMPRESSION):
        raise ValueError(f"unsupported incompatible features: {incompatible:#x}")
    if compression_type != 0:
        raise ValueError("only zlib-compressed clusters are supported")
    return cluster_bits, size, l1_size, l1_offset


def read_cluster(image, entry, cluster_bits, cluster_size):
    if entry & COMPRESSED:
        offset_bits = 62 - (cluster_bits - 8)
        host_offset = entry & ((1 << offset_bits) - 1)
        extra_sectors = (entry >> offset_bits) & ((1 << (cluster_bits - 8)) - 1)
        length = 512 - (host_offset % 512) + extra_sectors * 512
        image.seek(host_offset)
        data = zlib.decompressobj(-15).decompress(image.read(length), cluster_size)
        if len(data) != cluster_size:
            raise ValueError(f"compressed cluster at {host_offset:#x} is truncated")
        return data
    if entry & ZERO:
        return None
    host_offset = entry & L2_OFFSET_MASK
    if not host_offset:
        return None
    image.seek(host_offset)
    data = image.read(cluster_size)
    if len(data) != cluster_size:
        raise ValueError(f"cluster at {host_offset:#x} is truncated")
    return data


def convert(source, target):
    with open(source, "rb") as image:
        cluster_bits, size, l1_size, l1_offset = read_header(image)
        cluster_size = 1 << cluster_bits
        l2_entries = cluster_size // 8
        image.seek(l1_offset)
        l1_table = struct.unpack(f">{l1_size}Q", image.read(l1_size * 8))
        zero_cluster = bytes(cluster_size)
        written = 0
        with open(target, "wb") as raw:
            raw.truncate(size)
            for l1_index, l1_entry in enumerate(l1_table):
                l2_offset = l1_entry & L1_OFFSET_MASK
                if not l2_offset:
                    continue
                image.seek(l2_offset)
                l2_table = struct.unpack(f">{l2_entries}Q", image.read(cluster_size))
                for l2_index, l2_entry in enumerate(l2_table):
                    guest_offset = (l1_index * l2_entries + l2_index) * cluster_size
                    if guest_offset >= size or not l2_entry & ~(1 << 63):
                        continue
                    data = read_cluster(image, l2_entry, cluster_bits, cluster_size)
                    if data is None or data == zero_cluster:
                        continue
                    raw.seek(guest_offset)
                    raw.write(data[: size - guest_offset])
                    written += 1
    return size, written * cluster_size


def main():
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("source", help="input .qcow2 file")
    parser.add_argument("target", help="output raw file; it must not exist")
    args = parser.parse_args()
    if os.path.exists(args.target):
        parser.error(f"{args.target} already exists")
    try:
        size, data = convert(args.source, args.target)
    except Exception:
        if os.path.exists(args.target):
            os.remove(args.target)
        raise
    print(f"Wrote {args.target}: {size} bytes virtual size, {data} bytes of data")


if __name__ == "__main__":
    sys.exit(main())
