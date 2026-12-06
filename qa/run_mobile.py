"""Run the real mobile report screen logic against an isolated loopback service."""
from os import environ
from pathlib import Path
import socket
import subprocess
from tempfile import TemporaryDirectory
from threading import Thread

import uvicorn
from personal_agent.api import app, get_store
from personal_agent.storage import Store


def main():
    root = Path(__file__).resolve().parent
    with TemporaryDirectory() as directory, socket.socket() as sock:
        repo = Store(Path(directory) / "phone.db")
        app.dependency_overrides[get_store] = lambda: repo
        sock.bind(("127.0.0.1", 0))
        port = sock.getsockname()[1]
        server = uvicorn.Server(uvicorn.Config(app, log_level="error"))
        thread = Thread(target=server.run, kwargs={"sockets": [sock]}, daemon=True)
        thread.start()
        try:
            result = subprocess.run(
                ["node", "--test", str(root / "mobile_report.test.cjs")], cwd=root.parent,
                env={**environ, "EXPO_PUBLIC_AGENT_URL": f"http://127.0.0.1:{port}"},
                timeout=120, check=False)
            return result.returncode
        finally:
            server.should_exit = True
            thread.join(timeout=10)
            app.dependency_overrides.pop(get_store, None)


if __name__ == "__main__":
    raise SystemExit(main())
