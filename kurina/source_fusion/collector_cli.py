"""Experimental, manually invoked evidence collection only."""
import argparse
import json
from pathlib import Path
import subprocess
import sys

from . import collector


def _request(argv):
    parser = argparse.ArgumentParser(
        prog="python -m kurina.source_fusion.collector_cli", allow_abbrev=False,
        description="Inspect one ASS in memory. Only --output writes a private JSON bundle.")
    parser.add_argument("source", type=Path)
    parser.add_argument("--episode", required=True)
    parser.add_argument("--label", default="source", help="Unique logical track identifier")
    parser.add_argument("--language", default="und")
    parser.add_argument("--role", choices=("Full", "Forced"), default="Full")
    parser.add_argument("--peer", nargs=3, metavar=("ASS", "LABEL", "LANGUAGE"),
                        action="append", default=[])
    parser.add_argument("--focus", type=int, action="append", default=[], help="Dialogue line number")
    parser.add_argument("--container", type=Path, help="Optional original MKV for digest verification")
    parser.add_argument("--trusted-pack", type=Path, help="Trusted complete MKVToolNix archive")
    parser.add_argument("--track-id", type=int)
    parser.add_argument("--extracted", type=Path, help="Trusted extraction of this exact track ID")
    parser.add_argument("--related", action="store_true", help="Pack only, no exact track claim")
    parser.add_argument("--output", type=Path, help="New private .json destination")
    parser.add_argument("--json", action="store_true", help="Display summary as JSON")
    args = parser.parse_args(argv)
    pack = None
    if args.trusted_pack or args.extracted or args.track_id is not None or args.related:
        if not (args.trusted_pack and args.extracted and args.track_id is not None):
            parser.error("Supply --trusted-pack, --track-id and --extracted together")
        pack = collector.Pack(args.trusted_pack, args.track_id, args.extracted, args.related)
    return collector.Request(
        collector.Track(args.source, args.label, args.language), args.episode, args.role,
        tuple(collector.Track(Path(p), label, lang) for p, label, lang in args.peer),
        tuple(args.focus), pack, args.container, args.output), args.json


def summary(request, result):
    e = result.bundle.evidence
    return dict(schema=result.schema, source=request.source.path.name, source_sha256=e.scope.source,
                episode=e.scope.episode, container_sha256=e.scope.container or None,
                track=e.scope.track, language=request.source.language, role=request.role,
                semantics=dict(result.roles), candidate_sha256=result.bundle.receipt.candidate,
                attachments=len(e.assets), faces=sum(len(a.faces) for a in e.assets),
                renderer=e.host.renderer, provider=result.provider, host=e.host.state.value,
                controlled=e.controlled.verdict.value if e.controlled else None,
                evidence=result.completeness, readiness=result.verdict, reasons=result.reasons,
                bundle_schema=result.bundle.schema, sha256=result.pin,
                destination=str(result.destination) if result.destination else None)


def main(argv=None):
    request, machine = _request(argv)
    try:
        report = summary(request, collector.collect(request))
    except FileExistsError:
        print("Destination exists. Choose a new JSON path.", file=sys.stderr)
        return 6
    except (OSError, subprocess.SubprocessError):
        print("Collection I/O or tool failure. Check input access and inspect any output before retrying.",
              file=sys.stderr)
        return 7
    except (ValueError, KeyError, TypeError, IndexError, AttributeError, OverflowError, RecursionError):
        print("Invalid or incomplete evidence. Check ASS, track, extraction, fonts, renderer and JSON path.",
              file=sys.stderr)
        return 64
    if machine:
        print(json.dumps(report, sort_keys=True))
    else:
        print("Experimental Source Fusion collection")
        for key, value in report.items():
            if value is not None:
                print(key, json.dumps(value, ensure_ascii=True))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
