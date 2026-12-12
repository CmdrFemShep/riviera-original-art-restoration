"""Read and rebuild Riviera PC asset containers without changing installed files.

Format reference: caribbeansc/riviera-i18n docs/specs/SPEC-001-containers.md
"""
from __future__ import annotations

import argparse
import codecs
import hashlib
import json
from pathlib import Path
import struct
import zlib

U32 = struct.Struct('<I')
ENTRY = struct.Struct('<III')


def crypt(payload: bytes, name: str) -> bytes:
    # Include a partial final word. All 187 wrapped files in the Steam build
    # pass zlib checksums this way; skipping tail bytes breaks 137 of them.
    key = hashlib.md5(codecs.encode(name, 'rot_13').encode('utf-8')).digest()
    return bytes(value ^ key[i & 15] for i, value in enumerate(payload))


class Archive:
    def __init__(self, path: str | Path):
        self.path = Path(path)
        self.blob = self.path.read_bytes()
        self.header_size, self.data_size = struct.unpack_from('<II', self.blob)
        assert len(self.blob) == 8 + self.header_size + self.data_size
        header = crypt(self.blob[8:8 + self.header_size], 'InfoData')
        self.index = zlib.decompress(header[4:])
        assert len(self.index) == U32.unpack_from(header)[0]
        names_off, names_size = struct.unpack_from('<II', self.index)
        self.names_start = 8 + names_off
        assert self.names_start + names_size == len(self.index)
        self.files: dict[str, dict] = {}
        self._walk(0, '', set())

    def _walk(self, entry_offset: int, parent: str, visited: set[int]):
        assert entry_offset not in visited
        visited.add(entry_offset)
        name_off, info, value = ENTRY.unpack_from(self.index, 8 + entry_offset)
        start = self.names_start + name_off
        end = self.index.index(b'\0', start)
        name = self.index[start:end].decode('utf-8')
        assert name not in ('.', '..') and '/' not in name and '\\' not in name
        path = f'{parent}/{name}' if parent else name
        if info & 0x80000000:
            for i in range(info & 0x3fffffff):
                self._walk(value + 12 * i, path, visited)
        else:
            size = info & 0x3fffffff
            assert value + size <= self.data_size
            self.files[path] = dict(name=name, info=info, value=value,
                                    size=size, entry_offset=entry_offset)

    def stored(self, path: str) -> bytes:
        entry = self.files[path]
        start = 8 + self.header_size + entry['value']
        return self.blob[start:start + entry['size']]

    def read(self, path: str) -> bytes:
        entry = self.files[path]
        raw = crypt(self.stored(path), entry['name'])
        if entry['info'] & 0x40000000:
            expected = U32.unpack_from(raw)[0]
            raw = zlib.decompress(raw[4:])
            assert len(raw) == expected
        return raw

    def rebuild(self, replacements: dict[str, bytes]) -> bytes:
        if not replacements:
            return self.blob
        unknown = replacements.keys() - self.files.keys()
        if unknown:
            raise ValueError(f'Unknown replacement paths: {unknown}')
        replacements = {path: data for path, data in replacements.items()
                        if data != self.read(path)}
        if not replacements:
            return self.blob
        index = bytearray(self.index)
        payloads = []
        position = 0
        for path, entry in sorted(self.files.items(), key=lambda item: item[1]['value']):
            padding = (-position) % 4
            if padding:
                payloads.append(bytes(padding))
                position += padding
            if path in replacements:
                raw = replacements[path]
                if entry['info'] & 0x40000000:
                    raw = U32.pack(len(raw)) + zlib.compress(raw)
                stored = crypt(raw, entry['name'])
            else:
                stored = self.stored(path)
            assert len(stored) < 0x40000000
            struct.pack_into('<II', index, 8 + entry['entry_offset'] + 4,
                             (entry['info'] & 0xc0000000) | len(stored), position)
            payloads.append(stored)
            position += len(stored)
        # Original PC archives align all payload starts and the header to four
        # bytes. zlib accepts padding after the completed compressed stream.
        padding = (-position) % 4
        if padding:
            payloads.append(bytes(padding))
            position += padding
        header_clear = U32.pack(len(index)) + zlib.compress(index)
        header_clear += bytes((-len(header_clear)) % 4)
        header = crypt(header_clear, 'InfoData')
        return struct.pack('<II', len(header), position) + header + b''.join(payloads)


def read_pck(blob: bytes) -> list[tuple[str, bytes]]:
    count, start = struct.unpack_from('<II', blob)
    assert 8 + count * 72 <= start <= len(blob)
    entries = []
    for i in range(count):
        off = 8 + i * 72
        name_bytes, size, pos = struct.unpack_from('<64sII', blob, off)
        name = name_bytes.split(b'\0', 1)[0].decode('utf-8')
        assert start <= pos and pos + size <= len(blob)
        entries.append((name, blob[pos:pos + size]))
    return entries


def write_pck(entries: list[tuple[str, bytes]]) -> bytes:
    start = 8 + len(entries) * 72
    table = []
    payloads = []
    pos = 0
    for name, data in entries:
        name_bytes = name.encode('utf-8')
        assert len(name_bytes) < 64
        table.append(struct.pack('<64sII', name_bytes, len(data), start + pos))
        padding = (-len(data)) % 4
        payloads.append(data + bytes(padding))
        pos += len(data) + padding
    return struct.pack('<II', len(entries), start) + b''.join(table) + b''.join(payloads)


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument('archive', type=Path)
    parser.add_argument('--out', type=Path)
    parser.add_argument('--filter', default='')
    args = parser.parse_args()
    archive = Archive(args.archive)
    manifest = []
    for path, entry in archive.files.items():
        if args.filter not in path:
            continue
        record = dict(path=path, stored_size=entry['size'])
        if args.out:
            data = archive.read(path)
            target = args.out.joinpath(*path.split('/'))
            target.parent.mkdir(parents=True, exist_ok=True)
            target.write_bytes(data)
            record['size'] = len(data)
            record['sha256'] = hashlib.sha256(data).hexdigest()
        manifest.append(record)
    print(json.dumps(manifest, indent=2))


if __name__ == '__main__':
    main()
