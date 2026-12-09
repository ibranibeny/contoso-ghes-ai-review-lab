#!/usr/bin/env python3
"""Re-pack the MAI-Voice narration into small text parts (24 kbps Opus, base64url, 46,000 characters each)
so it can be read back through a connector that returns at most ~48,000 characters per call. No re-synthesis."""
import base64, glob, hashlib, io, json, os, subprocess, tarfile, tempfile

parts = sorted(glob.glob("ghcp-voice/out/bundle.b64.*"))
raw = base64.decodebytes("".join(open(p).read() for p in parts).encode())
man = json.load(open("ghcp-voice/out/manifest.json"))
assert hashlib.sha256(raw).hexdigest() == man["bundle_sha256"], "bundle checksum mismatch"
tmp = tempfile.mkdtemp()
with tarfile.open(fileobj=io.BytesIO(raw)) as t:
    t.extractall(tmp + "/src")
os.makedirs(tmp + "/dst")
files = {}
for seg in man["segments"]:
    dst = f"{tmp}/dst/{seg['id']}.ogg"
    subprocess.run(["ffmpeg", "-nostdin", "-loglevel", "error", "-i", f"{tmp}/src/{seg['file']}",
                    "-c:a", "libopus", "-b:a", "24k", "-ac", "1", "-application", "audio", dst], check=True)
    files[seg["id"]] = open(dst, "rb").read()
buf = io.BytesIO()
with tarfile.open(fileobj=buf, mode="w") as t:
    for k, b in files.items():
        ti = tarfile.TarInfo(k + ".ogg"); ti.size, ti.mtime = len(b), 0
        t.addfile(ti, io.BytesIO(b))
small = buf.getvalue()
s = base64.urlsafe_b64encode(small).decode()
os.makedirs("ghcp-voice/out24", exist_ok=True)
for f in glob.glob("ghcp-voice/out24/*"):
    os.remove(f)
N = 46000
chunks = [s[i:i + N] for i in range(0, len(s), N)]
for i, c in enumerate(chunks):
    with open(f"ghcp-voice/out24/part.{i:03d}", "w") as fh:
        fh.write(c)
json.dump({"parts": len(chunks), "chunk": N, "bytes": len(small), "sha256": hashlib.sha256(small).hexdigest(),
           "files": {k: len(v) for k, v in files.items()}, "codec": "opus 24k mono", "source_bundle": man["bundle_sha256"]},
          open("ghcp-voice/out24/manifest.json", "w"), indent=1)
print(len(small), "bytes in", len(chunks), "parts")
