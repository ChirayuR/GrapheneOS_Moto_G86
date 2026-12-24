"""Minimal read-only EROFS reader (pure Python, no external tools).

Supports: superblock, compact/extended inodes, inline + flat directories,
flat/inline regular files, and reports compressed inodes for the caller.
Directory entries are 12 bytes: nid u64, nameoff u16, file_type u8, reserved u8;
names live in a concatenated blob whose offsets are relative to the start of
the directory data. Inode slot = meta_blkaddr*4096 + (nid & (2**48-1)) * 32.
"""
import struct


class EROFSError(Exception):
    pass


def rounddown(x, n):
    return (x // n) * n


def _lz4_block(src, max_output):
    """Read one leading-zero-padded LZ4 stream without exceeding its extent."""
    out = bytearray()
    i = 0

    def length(n):
        nonlocal i
        if n == 15:
            while True:
                if i == len(src):
                    raise EROFSError('truncated LZ4 length')
                extra = src[i]
                i += 1
                n += extra
                if extra != 255:
                    break
        return n

    while i < len(src) and src[i] == 0:
        i += 1
    last_match = None
    while i < len(src):
        tok = src[i]
        i += 1
        lit = length(tok >> 4)
        if lit > len(src) - i:
            raise EROFSError('truncated LZ4 literals')
        if lit > max_output - len(out):
            raise EROFSError('LZ4 literals exceed extent')
        out += src[i:i + lit]
        i += lit
        if i == len(src):
            if last_match is not None and (lit < 5 or len(out) - last_match < 12):
                raise EROFSError('invalid LZ4 final sequence')
            return bytes(out)
        if len(src) - i < 2:
            raise EROFSError('truncated LZ4 offset')
        off = _u16(src, i)
        i += 2
        if not 0 < off <= len(out):
            raise EROFSError('invalid LZ4 offset')
        ml = length(tok & 15) + 4
        if ml > max_output - len(out):
            raise EROFSError('LZ4 match exceeds extent')
        last_match = len(out)
        # Match ranges can overlap the destination.
        for _ in range(ml):
            out.append(out[-off])
    raise EROFSError('missing LZ4 final literals')


def _u16(b, o):
    return struct.unpack_from('<H', b, o)[0]


def _u32(b, o):
    return struct.unpack_from('<I', b, o)[0]


def _u64(b, o):
    return struct.unpack_from('<Q', b, o)[0]


class PartitionImage:
    """Byte reader over one LP partition's extents (logical offsets)."""

    def __init__(self, read_super, extents, logical_bytes):
        self.read_super = read_super  # (offset, length) -> bytes on super image
        self.extents = extents        # list of {num_sectors, target_sector}
        self.logical_bytes = logical_bytes
        self._starts = []
        pos = 0
        for e in extents:
            self._starts.append(pos)
            pos += e['num_sectors'] * 512

    def read(self, offset, length):
        out = bytearray()
        while length > 0:
            if offset >= self.logical_bytes:
                raise EROFSError(f'read past partition end at {offset}')
            import bisect
            i = bisect.bisect_right(self._starts, offset) - 1
            if i < 0 or offset >= self._starts[i] + self.extents[i]['num_sectors'] * 512:
                raise EROFSError(f'no extent covers offset {offset}')
            avail = min(self._starts[i] + self.extents[i]['num_sectors'] * 512 - offset, length)
            out += self.read_super((self.extents[i]['target_sector'] * 512
                                    + (offset - self._starts[i])), avail)
            offset += avail
            length -= avail
        return bytes(out)


class Inode:
    def __init__(self, fs, nid, raw, iloc):
        self.fs = fs
        self.nid = nid
        self.iloc = iloc  # byte offset of inode in image
        fmt = _u16(raw, 0)
        self.xattr_icount = _u16(raw, 2)
        self.mode = _u16(raw, 4)
        self.i_nb = _u16(raw, 6)
        self.version = fmt & 1
        self.datalayout = (fmt >> 1) & 7
        self.isize = 64 if self.version else 32
        self.xattr_isize = 0 if self.xattr_icount == 0 else 12 + 4 * (self.xattr_icount - 1)
        self.size = _u64(raw, 8) if self.version else _u32(raw, 8)
        self.i_u = _u32(raw, 16)
        self.i_ino = _u32(raw, 20)
        self.uid, self.gid = struct.unpack_from('<II' if self.version else '<HH', raw, 24)
        # startblk / blocks_lo: hi part lives in i_nb when NLINK_1 bit (bit 4) set
        if fmt & 0x10:
            self.hi = self.i_nb
        else:
            self.hi = 0
        self.startblk = self.i_u | (self.hi << 32)

    @property
    def is_dir(self):
        return self.mode & 0o170000 == 0o040000

    @property
    def is_reg(self):
        return self.mode & 0o170000 == 0o100000

    @property
    def is_link(self):
        return self.mode & 0o170000 == 0o120000

    def read_data(self):
        """Return full file content for flat/inline layouts; raise for compressed."""
        if self.datalayout == 0:
            return self.fs.image.read(self.startblk * self.fs.blksz, self.size)
        if self.datalayout == 2:
            # full blocks from startblk; last partial block inline after inode
            blksz = self.fs.blksz
            full = ((self.size - 1) // blksz) * blksz if self.size else 0
            head = self.fs.image.read(self.startblk * blksz, full) if full else b''
            tail = self.fs.image.read(self.iloc + self.isize + self.xattr_isize,
                                      self.size - full)
            return head + tail
        if self.datalayout == 4:
            return self._read_chunk_based()
        if self.datalayout in (1, 3):
            return self._read_compressed()
        raise EROFSError(f'nid {self.nid}: unsupported datalayout {self.datalayout}')

    def _read_compressed(self):
        if self.datalayout == 1:
            return self._read_compressed_full()
        if self.datalayout != 3:
            raise EROFSError(f'nid {self.nid}: unsupported datalayout {self.datalayout}')
        hdr_off = (self.iloc + self.isize + self.xattr_isize + 7) & ~7
        hdr = self.fs.image.read(hdr_off, 8)
        if len(hdr) < 8:
            raise EROFSError(f'nid {self.nid}: short map header')
        advise = _u16(hdr, 4)
        algbyte = hdr[6]
        if advise & ~0x1:
            raise EROFSError(f'nid {self.nid}: unsupported compact advise {advise:#x}')
        if hdr[7]:
            raise EROFSError(f'nid {self.nid}: unsupported clusterbits byte {hdr[7]:#x}')
        if algbyte:
            raise EROFSError(f'nid {self.nid}: unsupported compact algorithms {algbyte:#x}')
        lclusterbits = self.fs.blkszbits
        if lclusterbits > 14:
            raise EROFSError(f'nid {self.nid}: lclusterbits {lclusterbits} too large')
        if not self.size:
            return b''
        lcluster_size = 1 << lclusterbits
        totalidx = (self.size + lcluster_size - 1) // lcluster_size
        indexes = self._decode_compact_indexes(hdr_off + 8, totalidx, advise, lclusterbits)
        if len(indexes) != totalidx:
            raise EROFSError(f'nid {self.nid}: index count {len(indexes)} != {totalidx}')
        # Extents start at non-NONHEAD entries; a NONHEAD belongs to the
        # previous extent. Logical length runs to the next extent start
        # (or EOF), so a HEAD may span several lclusters and a PLAIN may
        # start at a clusterofs (e.g. lcn 3, offset 337).
        starts = []
        for lcn, (typ, lo, pblk) in enumerate(indexes):
            if typ == 2:  # NONHEAD: CBLKCNT only exists in big-pcluster mode
                if lo & 0x800 or not lo:
                    raise EROFSError(f'nid {self.nid}: malformed NONHEAD at lcn {lcn}')
                continue
            if lo >= lcluster_size:
                raise EROFSError(f'nid {self.nid}: clusterofs {lo} at lcn {lcn}')
            start = (lcn << lclusterbits) | lo
            if start > self.size or (starts and start <= starts[-1][0]):
                raise EROFSError(f'nid {self.nid}: malformed extent start {start} at lcn {lcn}')
            if start == self.size:  # zero-length tail marker at last lcn
                if lcn != len(indexes) - 1:
                    raise EROFSError(f'nid {self.nid}: tail extent not last at lcn {lcn}')
                continue
            starts.append((start, typ, lo, pblk))
        if not starts or starts[0][0] != 0:
            raise EROFSError(f'nid {self.nid}: first extent does not start at 0')
        out = bytearray()
        for i, (start, typ, lo, pblk) in enumerate(starts):
            end = starts[i + 1][0] if i + 1 < len(starts) else self.size
            if typ == 0:  # PLAIN, non-interlaced: raw bytes at pblk
                if end - start > self.fs.blksz:
                    raise EROFSError(f'nid {self.nid}: PLAIN extent exceeds one block at {start}')
                raw = self.fs.image.read(pblk * self.fs.blksz, end - start)
                if len(raw) != end - start:
                    raise EROFSError(f'nid {self.nid}: short PLAIN read at {start}')
                out += raw
            elif typ in (1, 3):  # HEAD1 / HEAD2, one physical block
                alg = (algbyte >> (4 * (typ == 3))) & 15
                dec = self._decompress(pblk, 1, alg, end - start)
                if len(dec) != end - start:
                    raise EROFSError(f'nid {self.nid}: decompressed {len(dec)} != {end - start} at {start}')
                out += dec
            else:
                raise EROFSError(f'nid {self.nid}: bad lcluster type {typ}')
        if len(out) != self.size:
            raise EROFSError(f'nid {self.nid}: got {len(out)}, expected {self.size}')
        return bytes(out)

    def _decode_compact_indexes(self, ebase, totalidx, advise=0, lclusterbits=12):
        """Return [(type, lo, pblk)] per lcn, non-big-pcluster mode only."""
        lobits = max(lclusterbits, 12)
        initial = min(((32 - ebase % 32) // 4) & 7, totalidx)
        compacted_2b = rounddown(totalidx - initial, 16) if (advise & 1) and initial < totalidx else 0
        if compacted_2b and lclusterbits > 12:
            raise EROFSError(f'nid {self.nid}: 2b section with lclusterbits {lclusterbits}')
        rest = totalidx - initial - compacted_2b
        need = ((initial + 1) // 2) * 8 if initial else 0
        need += ((compacted_2b + 15) // 16) * 32
        need += ((rest + 1) // 2) * 8 if rest else 0
        raw = self.fs.image.read(ebase, need) if need else b''
        if len(raw) < need:
            raise EROFSError(f'nid {self.nid}: truncated index area')
        results = []
        latest_head = None
        pos = 0
        for count, encodebits, packsize, blkoff in ((initial, 16, 8, 4), (compacted_2b, 14, 32, 28), (rest, 16, 8, 4)):
            if not count:
                continue
            per_pack = (packsize - 4) * 8 // encodebits
            n_packs = (count + per_pack - 1) // per_pack
            for pk in range(n_packs):
                pack = raw[pos + pk * packsize:pos + (pk + 1) * packsize]
                blkaddr = _u32(pack, blkoff)
                whole = int.from_bytes(pack, 'little')
                for j in range(min(per_pack, count - pk * per_pack)):
                    v = whole >> (encodebits * j)
                    lo, typ = v & ((1 << lobits) - 1), (v >> lobits) & 3
                    # Last slot uses a forward distance, unlike earlier slots.
                    if typ != 2:
                        latest_head = len(results)
                    elif latest_head is None or (j + 1 < per_pack and lo != len(results) - latest_head):
                        raise EROFSError(f'nid {self.nid}: invalid NONHEAD distance at {len(results)}')
                    nblk, i = 1, j  # backward scan within pack (kernel)
                    while i > 0:
                        i -= 1
                        pv = whole >> (encodebits * i)
                        if ((pv >> lobits) & 3) == 2:
                            i -= pv & ((1 << lobits) - 1)
                        if i >= 0:
                            nblk += 1
                    results.append((typ, lo, blkaddr + nblk))
            pos += n_packs * packsize
        return results

    def _read_compressed_full(self):
        hdr_off = (self.iloc + self.isize + self.xattr_isize + 7) & ~7
        hdr = self.fs.image.read(hdr_off, 8)
        self._hdr_advise = _u16(hdr, 4)
        self._hdr_alg = hdr[6]
        # FULL indexes: 8 bytes each at hdr_off+16
        totalidx = (self.size + self.fs.blksz - 1) // self.fs.blksz
        raw = self.fs.image.read(hdr_off + 16, totalidx * 8)
        out = bytearray()
        for i in range(totalidx):
            advise, clusterofs, u = struct.unpack_from('<HHI', raw, i * 8)
            typ = advise & 3
            if typ in (1, 3):
                alg = (self._hdr_alg >> (4 * (typ == 3))) & 15
                out += self._decompress(u, 1, alg, self.size - len(out))
        return bytes(out[:self.size])

    def _decompress(self, blkaddr, nblocks, alg, max_output):
        if alg != 0:
            raise EROFSError(f'nid {self.nid}: unsupported compression alg {alg}')
        data = self.fs.image.read(blkaddr * self.fs.blksz, nblocks * self.fs.blksz)
        if len(data) != nblocks * self.fs.blksz:
            raise EROFSError(f'nid {self.nid}: short compressed block {blkaddr}')
        try:
            return _lz4_block(data, max_output)
        except EROFSError as exc:
            raise EROFSError(f'nid {self.nid}: compressed block {blkaddr}: {exc}') from exc

    def _read_chunk_based(self):
        # chunk indexes follow inode + xattrs: u32 block addresses, one per block
        blksz = self.fs.blksz
        idx_off = self.iloc + self.isize + self.xattr_isize
        nblk = (self.size + blksz - 1) // blksz
        raw = self.fs.image.read(idx_off, nblk * 4)
        out = bytearray()
        for i in range(nblk):
            blk = _u32(raw, i * 4)
            if blk == 0xFFFFFFFF:
                continue
            out += self.fs.image.read(blk * blksz, min(blksz, self.size - len(out)))
        return bytes(out[:self.size])


class EROFS:
    def __init__(self, image):
        self.image = image  # PartitionImage
        sb = image.read(1024, 144)
        if _u32(sb, 0) != 0xE0F5E1E2:
            raise EROFSError('bad erofs magic')
        self.feature_compat = _u32(sb, 8)
        self.blkszbits = sb[12]
        self.blksz = 1 << self.blkszbits
        self.sb_extslots = sb[13]
        self.meta_blkaddr = _u32(sb, 40)
        self.xattr_blkaddr = _u32(sb, 44)
        self.feature_incompat = _u32(sb, 80)
        self.compr_algs = _u16(sb, 84)
        self.root_nid = _u16(sb, 14)
        if self.feature_incompat & 0x80:  # 48BIT
            self.root_nid = _u64(sb, 112)
        self.blocks_lo = _u32(sb, 36)

    def inode(self, nid):
        iloc = self.meta_blkaddr * self.blksz + (nid & ((1 << 48) - 1)) * 32
        raw = self.image.read(iloc, 64)
        return Inode(self, nid, raw, iloc)

    def listdir(self, nid):
        # Each block carries its own table: nameoff is relative to the
        # block start, not to the directory data. See check_directory_blocks.
        ino = self.inode(nid)
        if not ino.is_dir:
            raise EROFSError(f'nid {nid} is not a directory')
        data = ino.read_data()
        if not data:
            return []
        entries = []
        for offset in range(0, len(data), self.blksz):
            block = data[offset:offset + self.blksz]
            if len(block) < 12:
                raise EROFSError(f'nid {nid}: short directory block at {offset}')
            table = _u16(block, 8)  # first entry's nameoff == table size
            if table < 12 or table % 12 or table >= len(block):
                raise EROFSError(f'nid {nid}: invalid directory table {table} at {offset}')
            records = [struct.unpack_from('<QHBB', block, i * 12)
                       for i in range(table // 12)]
            for i, (child_nid, start, ftype, _) in enumerate(records):
                end = records[i + 1][1] if i + 1 < len(records) else len(block)
                if not table <= start < end <= len(block):
                    raise EROFSError(f'nid {nid}: invalid name bounds at {offset}+{i * 12}')
                raw = block[start:end].rstrip(b'\0')
                if not raw or b'\0' in raw or b'/' in raw:
                    raise EROFSError(f'nid {nid}: invalid directory name at {offset}+{i * 12}')
                entries.append((child_nid, raw.decode('utf-8', 'replace'), ftype))
        return entries

    def walk(self, nid=None, prefix='', _seen=None):
        if nid is None:
            nid = self.root_nid
        if _seen is None:
            _seen = set()
        if nid in _seen:
            return
        _seen.add(nid)
        for child_nid, name, ftype in self.listdir(nid):
            if name in ('.', '..'):
                continue
            path = f'{prefix}/{name}' if prefix else name
            try:
                ino = self.inode(child_nid)
            except Exception:
                yield path, child_nid, None
                continue
            yield path, child_nid, ino
            if ino.is_dir:
                yield from self.walk(child_nid, path, _seen)
