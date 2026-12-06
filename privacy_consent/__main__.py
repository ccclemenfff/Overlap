import argparse
from ipaddress import ip_address
import json
from pathlib import Path
import sqlite3

import uvicorn
from fastapi import HTTPException

from .api import create_app
from .connections import generate
from .participant_feedback import summary
from . import reviewed
from .store import Store


def main():
    parser = argparse.ArgumentParser(description="Overlap Privacy & Consent")
    parser.add_argument("--db", type=Path, default=Path(__file__).with_name("privacy.sqlite3"))
    commands = parser.add_subparsers(dest="command", required=True)
    commands.add_parser("create-user", help="Provision a new identity and print its bearer token once")
    commands.add_parser("discover", help="Evaluate current consent and enqueue new opportunities")
    shortlist = commands.add_parser("shortlist-reviewed", help="Locally rank eligible accounts for one trigger")
    shortlist.add_argument("--trigger", required=True)
    shortlist.add_argument("--model-dir", type=Path, required=True, help="Existing pinned local BGE weights")
    nomination = commands.add_parser("prepare-reviewed", help="Request scoped approval for a shortlisted case")
    nomination.add_argument("ranked", type=Path, help="Trusted shortlist from network_review")
    nomination.add_argument("--case-id", required=True)
    nomination.add_argument("--endpoint", required=True)
    nomination.add_argument("--model", required=True)
    evaluate = commands.add_parser("judge-reviewed", help="Evaluate one mutually authorized review once")
    evaluate.add_argument("review_id")
    publish = commands.add_parser("publish-reviewed", help="Publish a reviewed proposal using current grants")
    publish.add_argument("review_id")
    publish.add_argument("--reviewed-receipt", required=True, help="Confirm both roles and costs against the originals")
    commands.add_parser("feedback-summary", help="Read whole-database participant feedback counts")
    serve = commands.add_parser("serve")
    serve.add_argument("--port", type=int, default=8013)
    serve.add_argument("--host", default="127.0.0.1")
    serve.add_argument("--tls-cert", type=Path)
    serve.add_argument("--tls-key", type=Path)
    serve.add_argument("--fictional-lan", action="store_true",
                       help="Serve an isolated fictional-data rehearsal on a private LAN address")
    args = parser.parse_args()
    if args.command == "serve":
        if bool(args.tls_cert) != bool(args.tls_key):
            parser.error("supply both --tls-cert and --tls-key")
        try:
            address = ip_address(args.host)
        except ValueError:
            parser.error("--host must be a local IP address")
        if args.fictional_lan:
            if not address.is_private or address.is_unspecified or address.is_loopback:
                parser.error("--fictional-lan needs a specific private LAN address")
            if args.db.resolve() == Path(__file__).with_name("privacy.sqlite3").resolve():
                parser.error("select a separate --db for the fictional rehearsal")
        elif not address.is_loopback and not args.tls_cert:
            parser.error("use TLS for participant accounts away from loopback")
    if args.command == "feedback-summary":
        try:
            counts = summary(args.db)
        except sqlite3.Error:
            parser.exit(2, "Cannot read the specified Overlap database. Check --db.\n")
        print(json.dumps(counts, indent=2))
        return
    store = Store(args.db)
    if args.command == "create-user":
        uid, token = store.create_user()
        print(f"user_id={uid}\ntoken={token}")
    elif args.command in ("shortlist-reviewed", "prepare-reviewed", "judge-reviewed", "publish-reviewed"):
        try:
            if args.command == "shortlist-reviewed":
                from connection_discovery.semantic_shadow import Encoder
                result = reviewed.shortlist(store, args.trigger, Encoder(args.model_dir))
            elif args.command == "prepare-reviewed":
                with args.ranked.open("rb") as stream:
                    raw = stream.read(1_048_577)
                if len(raw) > 1_048_576:
                    parser.error("Shortlist file is too large")
                ranked = json.loads(raw)
                candidate, = [c for c in ranked["candidates"] if c["case_id"] == args.case_id]
                result = {"review_id": reviewed.prepare_review(store, ranked["trigger"], candidate,
                          {"endpoint": args.endpoint, "model": args.model})}
            elif args.command == "judge-reviewed":
                result = reviewed.evaluate_review(store, args.review_id)
            else:
                result = {"opportunity_id": reviewed.publish_review(store, args.review_id, args.reviewed_receipt)}
            print(json.dumps(result, ensure_ascii=False, indent=2))
        except (KeyError, ValueError, TypeError, OSError, ImportError, HTTPException) as exc:
            parser.exit(2, f"Review failed: {exc}\n")
    elif args.command == "discover":
        print(f"created={generate(store)}")
    else:
        uvicorn.run(create_app(store, fictional_lan=args.fictional_lan), host=args.host, port=args.port,
                    ssl_certfile=str(args.tls_cert) if args.tls_cert else None,
                    ssl_keyfile=str(args.tls_key) if args.tls_key else None, access_log=False)


if __name__ == "__main__":
    main()
