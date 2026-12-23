"""Read-only MKV inventories and extraction comparisons. Run from the RC folder."""
import argparse
import hashlib
import json
from pathlib import Path
import subprocess
import tempfile

from kurina import __version__


def run(*args):
    return subprocess.run(args, check=True, stdout=subprocess.PIPE).stdout


def payload(path, tid, mode):
    with tempfile.TemporaryDirectory(prefix="kurina-accept-") as tmp:
        target = Path(tmp) / "stream"
        flags = ["--fullraw"] if mode == "audio" else []
        run("mkvextract", str(path), "tracks", *flags, f"{tid}:{target}")
        if not target.stat().st_size:
            raise ValueError(f"Empty extraction for track {tid} in {path}")
        digest = hashlib.sha256()
        with target.open("rb") as stream:
            for chunk in iter(lambda: stream.read(1024 * 1024), b""):
                digest.update(chunk)
        return digest.hexdigest()


def inventory(root, mode):
    files = []
    for path in sorted(root.rglob("*")):
        if path.suffix.lower() != ".mkv" or not path.is_file() or path.is_symlink():
            continue
        data = json.loads(run("mkvmerge", "-J", str(path)))
        tracks = []
        for track in data["tracks"]:
            props = track["properties"]
            row = {k: props.get(k) for k in ("codec_id", "track_name", "language",
                                              "language_ietf", "audio_channels", "forced_track")}
            row.update(id=track["id"], type=track["type"])
            if ((mode == "ass" and row["codec_id"] in {"S_TEXT/ASS", "S_ASS"})
                    or (mode == "audio" and track["type"] == "audio")):
                row["sha256"] = payload(path, track["id"], mode)
            tracks.append(row)
        attachments = [{k: a.get(k) for k in ("file_name", "content_type", "size")}
                       for a in data.get("attachments", [])]
        files.append(dict(file=str(path.relative_to(root)), tracks=tracks, attachments=attachments))
    if not files:
        raise ValueError(f"No MKVs under {root}")
    return files


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("mode", choices=["ass", "audio", "inventory"])
    parser.add_argument("source", type=Path)
    parser.add_argument("output", type=Path)
    args = parser.parse_args()
    source, output = args.source.resolve(), args.output.resolve()
    if source == output or source in output.parents or output in source.parents:
        parser.error("Use separate, non-overlapping collection directories")
    original = inventory(source, args.mode)
    installed = inventory(output, args.mode)
    for item in original:
        for track in item["tracks"]:
            if "sha256" in track:
                track["matches"] = [
                    dict(file=other["file"], id=t["id"],
                         same_attachment_inventory=sorted(map(json.dumps, item["attachments"])) ==
                         sorted(map(json.dumps, other["attachments"])))
                    for other in installed for t in other["tracks"]
                    if t.get("sha256") == track["sha256"]]
    print(json.dumps(dict(version=__version__, mode=args.mode,
                          mkvmerge=run("mkvmerge", "--version").decode().strip(),
                          source_count=len(original), output_count=len(installed),
                          source=original, output=installed), indent=2, ensure_ascii=False))


if __name__ == "__main__":
    main()
