"""Which glibc does a one-file PyInstaller build need? Unpacks the archive (read only) and reads the version names."""
import re, struct, sys, zlib, collections
for path in sys.argv[1:]:
    data = open(path, "rb").read()
    magic = b"MEI\014\013\012\013\016"
    at = data.rfind(magic); (_m, plen, tocoff, toclen, pyver) = struct.unpack("!8sIIII", data[at:at + 24]); start = at + 88 - plen
    pos, end, need = start + tocoff, start + tocoff + toclen, collections.defaultdict(list)
    while pos < end:
        (size, off, clen, ulen, comp, kind) = struct.unpack("!IIIIBc", data[pos:pos + 18]); name = data[pos + 18:pos + size].rstrip(b"\0").decode(); pos += size
        if kind not in b"b": continue
        blob = data[start + off:start + off + clen]; blob = zlib.decompress(blob) if comp else blob
        v = {tuple(map(int, x.split(b"."))) for x in re.findall(rb"GLIBC_(\d+\.\d+)", blob)}
        if v: need[max(v)].append(name)
    top = sorted(need, reverse=True)[:3]
    print(path.split("/")[-1], "python", pyver, {".".join(map(str, t)): need[t][:6] + ([f"and {len(need[t]) - 6} more"] if len(need[t]) > 6 else []) for t in top})
