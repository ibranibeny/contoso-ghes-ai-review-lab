#!/usr/bin/env python3
"""Narration for the GHCP Azure billing guide video: MAI-Voice through Azure AI Speech, keyless.

The workflow signs in with GitHub OIDC; AzureCliCredential picks up the token for the Speech resource's custom
domain (SPEECH_ENDPOINT). Writes ghcp-voice/out/manifest.json and bundle.b64.NN: a base64 tar holding one audio
file per segment, split into text parts so it can be read back as plain text.
"""
import base64, hashlib, html, io, json, os, sys, tarfile, time
import azure.cognitiveservices.speech as speechsdk
from azure.identity import AzureCliCredential

CFG = json.load(open("ghcp-voice/narration.json"))
OUT = "ghcp-voice/out"
PART = 300_000
os.makedirs(OUT, exist_ok=True)
for f in os.listdir(OUT):
    if f.startswith("bundle.") or f == "manifest.json":
        os.remove(os.path.join(OUT, f))
cred = AzureCliCredential()
FMT = {"ogg": (speechsdk.SpeechSynthesisOutputFormat.Ogg24Khz16BitMonoOpus, "ogg"),
       "mp3": (speechsdk.SpeechSynthesisOutputFormat.Audio24Khz48KBitRateMonoMp3, "mp3")}
man = {"status": "running", "source_sha": os.environ.get("GITHUB_SHA"), "voice": None, "style": None, "format": None, "segments": [], "attempts": []}
audio = {}


def save():
    with open(f"{OUT}/manifest.json", "w") as fh:
        json.dump(man, fh, indent=1)


def ssml(voice, style, text):
    body = html.escape(text, quote=False)
    inner = f'<mstts:express-as style="{style}">{body}</mstts:express-as>' if style else body
    doc = ('<speak version="1.0" xmlns="http://www.w3.org/2001/10/synthesis" '
           'xmlns:mstts="http://www.w3.org/2001/mstts" xml:lang="en-US">'
           f'<voice name="{voice}">{inner}</voice></speak>')
    return doc, doc.index(body)


def synth(voice, style, fmt, text):
    cfg = speechsdk.SpeechConfig(token_credential=cred, endpoint=os.environ["SPEECH_ENDPOINT"])
    cfg.set_speech_synthesis_output_format(FMT[fmt][0])
    syn = speechsdk.SpeechSynthesizer(speech_config=cfg, audio_config=None)
    words = []
    syn.synthesis_word_boundary.connect(lambda e: words.append((e.audio_offset / 1e7, e.text_offset, e.word_length)))
    doc, base = ssml(voice, style, text)
    res = syn.speak_ssml_async(doc).get()
    if res.reason != speechsdk.ResultReason.SynthesizingAudioCompleted:
        det = res.cancellation_details
        return None, f"{res.reason}: {getattr(det, 'reason', '')} {getattr(det, 'error_details', '')}".strip()
    return {"audio": bytes(res.audio_data), "dur": res.audio_duration.total_seconds(),
            "words": [[round(t, 3), o - base, n] for t, o, n in words]}, None


combos = [(v, s, f) for v, s in CFG["candidates"] for f in ("ogg", "mp3")]
code = 1
try:
    for seg in CFG["segments"]:
        text = " ".join(seg["text"].split())
        tries = combos if man["voice"] is None else [(man["voice"], man["style"], man["format"])] * 3
        got = None
        for v, s, f in tries:
            r, err = synth(v, s, f, text)
            man["attempts"].append({"seg": seg["id"], "voice": v, "style": s, "format": f, "ok": r is not None, "error": err})
            if r:
                got = r
                if man["voice"] is None:
                    man.update(voice=v, style=s, format=f)
                break
            print(f"{seg['id']}: {v} [{s}] {f} failed: {err}", flush=True)
            time.sleep(2)
        if not got:
            raise SystemExit(f"Synthesis failed for {seg['id']}")
        name = f"{seg['id']}.{FMT[man['format']][1]}"
        audio[name] = got["audio"]
        man["segments"].append({"id": seg["id"], "file": name, "dur": round(got["dur"], 3), "bytes": len(got["audio"]),
                                "sha256": hashlib.sha256(got["audio"]).hexdigest(), "words": got["words"]})
        print(f"{seg['id']}: {got['dur']:5.1f}s {len(got['audio']) // 1024} KB, {man['voice']} [{man['style']}] "
              f"{man['format']}, {len(got['words'])} word marks", flush=True)
        save()
    buf = io.BytesIO()
    with tarfile.open(fileobj=buf, mode="w") as tar:
        for name, data in audio.items():
            ti = tarfile.TarInfo(name)
            ti.size, ti.mtime = len(data), 0
            tar.addfile(ti, io.BytesIO(data))
    raw = buf.getvalue()
    b64 = base64.encodebytes(raw).decode()
    lines, parts, cur = b64.splitlines(keepends=True), [], ""
    for ln in lines:
        if len(cur) + len(ln) > PART:
            parts.append(cur); cur = ""
        cur += ln
    if cur:
        parts.append(cur)
    for n, p in enumerate(parts):
        with open(f"{OUT}/bundle.b64.{n:02d}", "w") as fh:
            fh.write(p)
    man.update(status="done", total=round(sum(x["dur"] for x in man["segments"]), 2), bundle_bytes=len(raw),
               bundle_sha256=hashlib.sha256(raw).hexdigest(), parts=len(parts),
               part_sha256=[hashlib.sha256(p.encode()).hexdigest() for p in parts])
    print("total", man["total"], "s;", len(parts), "parts", flush=True)
    code = 0
finally:
    if man["status"] != "done":
        man["status"] = "failed"
    save()
sys.exit(code)
