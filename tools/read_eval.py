"""List or extract the members of an Inspect .eval log from this release.

The .eval files are zip archives whose members are zstd-compressed (zip method 93), which many
unzip tools cannot read. This script needs Python 3.9 or later and the `zstandard` package:

    pip install zstandard

    python tools/read_eval.py list   <file.eval>
    python tools/read_eval.py cat    <file.eval> <member>           # print one member to stdout
    python tools/read_eval.py unpack <file.eval> <output folder>    # write every member as a plain file

Members: header.json (run settings and results), samples/<question>_epoch_1.json (one question:
messages, events, scores), summaries.json, reductions.json and _journal/.
"""
import struct
import sys
import zipfile
import zlib
from pathlib import Path


def read_member(fh, info):
    """Return the decompressed bytes of one zip member (stored, deflate or zstd)."""
    fh.seek(info.header_offset)
    header = fh.read(30)
    if header[:4] != b"PK\x03\x04":
        raise ValueError("bad local file header for " + info.filename)
    name_len, extra_len = struct.unpack("<HH", header[26:30])
    fh.seek(info.header_offset + 30 + name_len + extra_len)
    raw = fh.read(info.compress_size)
    limit = info.file_size + 1          # never inflate more than the size the archive declares
    if info.compress_type == 0:
        data = raw
    elif info.compress_type == 8:
        data = zlib.decompressobj(-15).decompress(raw, limit)
    elif info.compress_type in (93, 20):
        import io
        import zstandard
        with zstandard.ZstdDecompressor().stream_reader(io.BytesIO(raw)) as reader:
            chunks, got = [], 0
            while got < limit:
                chunk = reader.read(min(1 << 20, limit - got))
                if not chunk:
                    break
                chunks.append(chunk)
                got += len(chunk)
        data = b"".join(chunks)
    else:
        raise ValueError("unsupported compression method %d in %s" % (info.compress_type, info.filename))
    if len(data) != info.file_size:
        raise ValueError("size mismatch for " + info.filename)
    return data


def main(argv):
    if len(argv) < 3 or argv[1] not in ("list", "cat", "unpack"):
        print(__doc__)
        return 2
    command, path = argv[1], Path(argv[2])
    with zipfile.ZipFile(path) as zf, open(path, "rb") as fh:
        infos = zf.infolist()
        if command == "list":
            for info in infos:
                print("%10d  %s" % (info.file_size, info.filename))
            return 0
        if command == "cat":
            if len(argv) != 4:
                print(__doc__)
                return 2
            wanted = [i for i in infos if i.filename == argv[3]]
            if not wanted:
                print("no such member: " + argv[3], file=sys.stderr)
                return 1
            sys.stdout.buffer.write(read_member(fh, wanted[0]))
            return 0
        if len(argv) != 4:
            print(__doc__)
            return 2
        out = Path(argv[3]).resolve()
        for info in infos:
            if info.is_dir():
                continue
            dest = (out / info.filename).resolve()
            if out != dest and out not in dest.parents:      # never write outside the output folder
                raise ValueError("unsafe member name: " + info.filename)
            dest.parent.mkdir(parents=True, exist_ok=True)
            dest.write_bytes(read_member(fh, info))
        print("wrote %d members to %s" % (len([i for i in infos if not i.is_dir()]), out))
        return 0


if __name__ == "__main__":
    try:
        sys.exit(main(sys.argv))
    except BrokenPipeError:              # output piped into a command that stopped reading, such as head
        sys.exit(0)
