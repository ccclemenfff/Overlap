"""python -m connection_discovery REQUEST.json"""
import argparse
from pathlib import Path
import sys

from pydantic import ValidationError

from . import DiscoveryRequest, discover


def main():
    parser = argparse.ArgumentParser(description="Evaluate trusted discovery snapshots")
    parser.add_argument("request", type=Path)
    args = parser.parse_args()
    try:
        request = DiscoveryRequest.model_validate_json(args.request.read_text(encoding="utf-8-sig"))
    except (OSError, ValueError, ValidationError):
        parser.exit(2, "Could not read a valid discovery request. See API.md.\n")
    result = discover(request)
    sys.stdout.buffer.write(result.model_dump_json(indent=2).encode("utf-8") + b"\n")


if __name__ == "__main__":
    main()
