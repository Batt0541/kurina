"""Experimental single-ASS adapter. No registration with Kurina's normal UI."""
import argparse
import json
from pathlib import Path
import re
import sys

from . import cli_evidence, orchestrator as flow
from .orchestrator import Status
from .publication import Verdict


EXIT = {
    Status.DRY_RUN_COMPLETE: 0, Status.PUBLISHED: 0, Status.REVIEW_REQUIRED: 2,
    Status.BLOCKED: 3, Status.STALE: 4, Status.UNSUPPORTED: 5, Status.REFUSED: 6,
    Status.FAILED: 7, Status.RECOVERY_REQUIRED: 8,
}


class Usage(ValueError):
    pass


class Parser(argparse.ArgumentParser):
    def error(self, message):
        # argparse errors can echo arbitrary input.
        raise Usage("Check arguments. Supply one ASS, --evidence and --trusted-sha256. See --help.")


def _arguments(argv):
    parser = Parser(prog="python -m kurina.source_fusion.cli", allow_abbrev=False,
                    description="Experimental single ASS dry run. Requires prior trusted validation.")
    parser.add_argument("source", metavar="SOURCE.ass")
    parser.add_argument("--evidence", required=True, help="Private source-fusion-input-v1 JSON")
    parser.add_argument("--trusted-sha256", required=True,
                        help="Independent bundle digest from the trusted validator")
    parser.add_argument("--publish", action="store_true", help="Explicitly request READY publication")
    parser.add_argument("--destination", metavar="OUTPUT.ass")
    parser.add_argument("--json", action="store_true", help="Print only the structured report")
    tokens = list(sys.argv[1:] if argv is None else argv)
    options = [token.partition("=")[0] for token in tokens if token.startswith("--")]
    if len(set(options)) != len(options):
        raise Usage("Specify each option only once.")
    args = parser.parse_args(tokens)
    if not re.fullmatch("[0-9a-f]{64}", args.trusted_sha256):
        raise Usage("Expected a trusted lowercase SHA-256 digest.")
    if args.publish != (args.destination is not None):
        raise Usage("Specify --publish and --destination together or omit both for dry-run.")
    if any(Path(p).suffix.lower() != ".ass" for p in (args.source, args.destination) if p is not None):
        raise Usage("Source and destination must be ASS paths.")
    return args


def _path(raw):
    path = Path(raw)
    if ".." in path.parts or raw.endswith(("/", "/.")) or raw.startswith("//"):
        raise Usage("Use a direct path without parent traversal or trailing directory components.")
    return path.absolute()


def _report(source, result):
    execution = result.execution
    # Gate details can include private diagnostics. Only expose reason codes.
    reasons = sorted({c.code for c in result.checks if c.state is not Verdict.READY})
    return {
        "schema": "source-fusion-cli-v1", "source": source.name,
        "mode": result.mode.value, "status": result.status.value, "reason": result.reason,
        "source_sha256": result.source_digest, "candidate_sha256": result.candidate_digest,
        "candidate_bytes": result.candidate_length, "roles": dict(result.roles),
        "plan": dict(result.plan_counts), "aliases": result.aliases,
        "readiness": result.verdict.value if result.verdict else None,
        "reasons": reasons, "eligible": result.eligible, "attempted": result.attempted,
        "destination": str(result.destination) if result.destination else None,
        "publication": execution.status.value if execution else None,
        "recovery_required": result.status is Status.RECOVERY_REQUIRED,
    }


def _emit(data, machine):
    if machine:
        print(json.dumps(data, sort_keys=True))
    else:
        print("Experimental Source Fusion")
        for key, value in data.items():
            if value is not None and key != "schema":
                print(f"{key.replace('_', ' ').capitalize()}  {json.dumps(value, ensure_ascii=True)}")
        if data.get("status") == "REVIEW_REQUIRED":
            print("Publication withheld. Resolve the listed evidence concerns and revalidate.")
        if data.get("status") == "UNSUPPORTED" and "provider" in data.get("reasons", ()):
            print("Controlled font isolation requires a supported provider such as fontconfig.")
        if data.get("recovery_required"):
            print("WARNING: Inspect the destination before retrying. Recovery required.")


def main(argv=None):
    try:
        args = _arguments(argv)
        source = cli_evidence.SourcePath(_path(args.source))
        destination = _path(args.destination) if args.publish else None
        evidence = _path(args.evidence)
    except Usage as error:
        print(error, file=sys.stderr)
        return 64
    mode = flow.Mode.PUBLISH if args.publish else flow.Mode.DRY_RUN
    try:
        bundle = cli_evidence.load(evidence, args.trusted_sha256)
        if not cli_evidence.source_matches(source, bundle):
            raise cli_evidence.Stale("Source digest mismatch")
    except cli_evidence.Stale as error:
        _emit({"schema": "source-fusion-cli-v1", "mode": mode.value, "status": "STALE",
               "reason": str(error), "attempted": False, "eligible": False}, args.json)
        return EXIT[Status.STALE]
    except (ValueError, TypeError, RecursionError, OverflowError):
        print("Invalid evidence or input file. Check JSON format, types and size.", file=sys.stderr)
        return 64
    except OSError:
        print("Cannot safely open source or evidence. Check permissions and symlinks.", file=sys.stderr)
        return EXIT[Status.FAILED]

    request = flow.Request(source, bundle.scope, bundle.evidence, bundle.receipt, mode, destination)
    result = flow.run_source_fusion(request)
    _emit(_report(source, result), args.json)
    return EXIT[result.status]


if __name__ == "__main__":
    raise SystemExit(main())
