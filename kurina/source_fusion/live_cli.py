"""Experimental, manual live Source Fusion entry point."""
import argparse
import json
from pathlib import Path
import sys

from . import collector, live_run
from .live_run import Mode, Status


EXIT = {
    Status.READY_DRY_RUN: 0, Status.PUBLISHED: 0, Status.REVIEW_REQUIRED: 2,
    Status.BLOCKED: 3, Status.STALE_EVIDENCE: 4, Status.UNSUPPORTED: 5,
    Status.REFUSED: 6, Status.FAILED: 7, Status.RECOVERY_REQUIRED: 8,
}


class Usage(ValueError):
    pass


class Parser(argparse.ArgumentParser):
    def error(self, message):
        raise Usage(message)


def parse(argv):
    parser = Parser(allow_abbrev=False, description=(
        "Experimental Source Fusion live runner. Does not modify MKV files. Dry-run by default."))
    parser.add_argument("container", type=Path)
    parser.add_argument("--track-id", required=True, type=int)
    parser.add_argument("--track-uid", type=int)
    parser.add_argument("--container-sha256")
    parser.add_argument("--episode", required=True)
    parser.add_argument("--label", default="source")
    parser.add_argument("--language")
    parser.add_argument("--role", choices=("Full", "Forced"))
    parser.add_argument("--external", type=Path, help="Compare an external ASS with the selected track")
    parser.add_argument("--related", action="store_true", help="Withhold exact external track authority")
    parser.add_argument("--peer", nargs=3, metavar=("ASS", "LABEL", "LANGUAGE"), action="append", default=[])
    parser.add_argument("--focus", type=int, action="append", default=[])
    parser.add_argument("--publish", action="store_true", help="Publish only a READY candidate")
    parser.add_argument("--destination", type=Path, help="New ASS path in an owner-managed directory")
    parser.add_argument("--evidence-output", type=Path, help="Retain private pinned JSON for audit")
    parser.add_argument("--json", action="store_true")
    keys = [v.partition("=")[0] for v in argv if v.startswith("--")
            and v.partition("=")[0] not in ("--focus", "--peer")]
    if len(set(keys)) != len(keys):
        parser.error("Provide each selection only once")
    args = parser.parse_args(argv)
    if args.publish != bool(args.destination):
        parser.error("Supply --publish and --destination together")
    if args.related and not args.external:
        parser.error("--related requires --external")
    live = collector.LiveRequest(
        args.container, args.track_id, args.episode, label=args.label, language=args.language,
        role=args.role, expected_digest=args.container_sha256, expected_uid=args.track_uid,
        external=args.external, related=args.related, focus=tuple(args.focus),
        peers=tuple(collector.Track(Path(p), label, lang) for p, label, lang in args.peer))
    mode = Mode.PUBLISH if args.publish else Mode.DRY_RUN
    return live_run.Request(live, mode, args.destination, args.evidence_output), args.json


def summary(result):
    t, c, r = result.track, result.collection, result.report
    writer = r.execution if r else None
    data = dict(schema=result.schema, mode=result.mode.value, status=result.status.value,
                reason=result.reason, exported=result.exported, attempted=bool(r and r.attempted))
    if t:
        data.update(container_sha256=result.container_digest, track=t.id, uid=t.uid,
                    codec=t.codec_id, language=t.language_ietf or t.language, title=t.title,
                    extraction_sha256=result.extraction_digest, attachments=result.attachment_count)
    if c:
        data.update(collection=c.completeness, pin=c.pin, provider=c.provider,
                    source_sha256=c.bundle.scope.source, exact_track=c.bundle.scope.track is not None,
                    candidate_sha256=c.bundle.receipt.candidate, fonts=len(c.bundle.evidence.assets),
                    collection_reasons=c.reasons)
    if r:
        data.update(readiness=r.verdict.value if r.verdict else None, aliases=r.aliases,
                    checks=[x.code for x in r.checks if x.state.value != "READY"])
    if writer:
        data["writer"] = dict(schema=writer.schema, status=writer.status.value,
                              installed=writer.installed, verified=writer.verified,
                              recovery_required=writer.recovery_required, output_sha256=writer.output_digest)
    return data


def main(argv=None):
    try:
        request, machine = parse(sys.argv[1:] if argv is None else argv)
    except Usage as exc:
        print(f"Usage error: {exc}. See --help.", file=sys.stderr)
        return 64
    result = live_run.run(request)
    data = summary(result)
    if machine:
        print(json.dumps(data, sort_keys=True))
    else:
        print("SOURCE FUSION — EXPERIMENTAL LIVE RUN")
        for key, value in data.items():
            if value is not None:
                print(key.replace("_", " ").capitalize(), json.dumps(value, ensure_ascii=True))
        if result.status is Status.RECOVERY_REQUIRED:
            print("Inspect the destination and temporary files before retrying.")
        elif not data["attempted"]:
            print("No candidate ASS published.")
    return EXIT[result.status]


if __name__ == "__main__":
    raise SystemExit(main())
