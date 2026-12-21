"""Experimental, manually invoked evidence collection only."""
import argparse
import json
from pathlib import Path
import subprocess
import sys

from . import collector
from .container_inspect import ContainerError, Stale


def _request(argv):
    parser = argparse.ArgumentParser(
        prog="python -m kurina.source_fusion.collector_cli", allow_abbrev=False,
        description="Inspect one ASS in memory. Only --output writes a private JSON bundle.")
    parser.add_argument("source", type=Path, nargs="?")
    parser.add_argument("--episode", required=True)
    parser.add_argument("--label", default="source", help="Unique logical track identifier")
    parser.add_argument("--language")
    parser.add_argument("--role", choices=("Full", "Forced"))
    parser.add_argument("--peer", nargs=3, metavar=("ASS", "LABEL", "LANGUAGE"),
                        action="append", default=[])
    parser.add_argument("--focus", type=int, action="append", default=[], help="Dialogue line number")
    parser.add_argument("--container", type=Path, help="Original MKV. Select a live subtitle with --track-id")
    parser.add_argument("--track-uid", type=int, help="Expected live track UID")
    parser.add_argument("--container-sha256", help="Expected live MKV SHA-256")
    parser.add_argument("--trusted-pack", type=Path, help="Trusted complete MKVToolNix archive")
    parser.add_argument("--track-id", type=int)
    parser.add_argument("--extracted", type=Path, help="Trusted extraction of this exact track ID")
    parser.add_argument("--related", action="store_true", help="External related revision, no exact track claim")
    parser.add_argument("--output", type=Path, help="New private .json destination")
    parser.add_argument("--json", action="store_true", help="Display summary as JSON")
    tokens = list(sys.argv[1:] if argv is None else argv)
    keys = [v.partition("=")[0] for v in tokens if v.startswith("--")
            and v.partition("=")[0] not in ("--focus", "--peer")]
    if len(set(keys)) != len(keys):
        parser.error("Provide each selection only once")
    args = parser.parse_args(tokens)
    peers = tuple(collector.Track(Path(p), label, lang) for p, label, lang in args.peer)
    if args.container and args.track_id is not None and not args.trusted_pack:
        if args.extracted or (args.related and not args.source):
            parser.error("Live extraction requires an explicit ID and no archived extraction")
        return collector.LiveRequest(
            args.container, args.track_id, args.episode, label=args.label, language=args.language,
            role=args.role, external=args.source, related=args.related,
            expected_digest=args.container_sha256, expected_uid=args.track_uid,
            peers=peers, focus=tuple(args.focus), output=args.output), args.json
    if not args.source or args.track_uid is not None or args.container_sha256 is not None:
        parser.error("Supply SOURCE.ass or a live --container with --track-id")

    pack = None
    if args.trusted_pack or args.extracted or args.track_id is not None or args.related:
        if not (args.trusted_pack and args.extracted and args.track_id is not None):
            parser.error("Supply --trusted-pack, --track-id and --extracted together")
        pack = collector.Pack(args.trusted_pack, args.track_id, args.extracted, args.related)
    return collector.Request(
        collector.Track(args.source, args.label, args.language or "und"), args.episode, args.role or "Full",
        peers,
        tuple(args.focus), pack, args.container, args.output), args.json


def summary(request, result):
    e = result.bundle.evidence
    live = isinstance(request, collector.LiveRequest)
    source = (request.external or request.container) if live else request.source.path
    return dict(schema=result.schema, source=source.name, source_sha256=e.scope.source,
                episode=e.scope.episode, container_sha256=e.scope.container or None,
                track=e.scope.track, language=e.analysis.track.language, role=request.role,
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
    except (ContainerError, Stale) as error:
        print(str(error), file=sys.stderr)
        return 4 if isinstance(error, Stale) else 7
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
