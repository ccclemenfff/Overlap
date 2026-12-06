import argparse
from pathlib import Path

import uvicorn

from .api import create_app
from .connections import generate
from .store import Store


def main():
    parser = argparse.ArgumentParser(description="Overlap Privacy & Consent")
    parser.add_argument("--db", type=Path, default=Path(__file__).with_name("privacy.sqlite3"))
    commands = parser.add_subparsers(dest="command", required=True)
    commands.add_parser("create-user", help="Provision a new identity and print its bearer token once")
    commands.add_parser("discover", help="Evaluate current consent and enqueue new opportunities")
    serve = commands.add_parser("serve")
    serve.add_argument("--port", type=int, default=8013)
    args = parser.parse_args()
    store = Store(args.db)
    if args.command == "create-user":
        uid, token = store.create_user()
        print(f"user_id={uid}\ntoken={token}")
    elif args.command == "discover":
        print(f"created={generate(store)}")
    else:
        uvicorn.run(create_app(store), host="127.0.0.1", port=args.port, access_log=False)


if __name__ == "__main__":
    main()
