import argparse
import logging
import os
from pathlib import Path
import re
import secrets
import signal

from .http import Server
from .runners import RUNNERS
from .service import Service
from .store import Store


def access_token(data):
    configured = os.environ.get("RELAY_TOKEN")
    if configured is not None:
        if not re.fullmatch(r"[a-zA-Z0-9_-]{24,128}", configured):
            raise ValueError("RELAY_TOKEN needs 24–128 letters, digits, underscores or hyphens.")
        return configured, None
    filename = data / "access-token"
    try:
        fd = os.open(filename, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
    except FileExistsError:
        token = filename.read_text(encoding="ascii").strip()
        if not re.fullmatch(r"[a-zA-Z0-9_-]{24,128}", token):
            raise ValueError(f"Invalid access token file: {filename}")
        return token, filename
    with os.fdopen(fd, "w", encoding="ascii") as file:
        token = secrets.token_urlsafe(32)
        file.write(token + "\n")
    return token, filename


def main():
    parser = argparse.ArgumentParser(description="Relay personal agent harness")
    parser.add_argument("--host", default=os.environ.get("RELAY_HOST", "127.0.0.1"))
    parser.add_argument("--port", type=int, default=os.environ.get("RELAY_PORT", 8765))
    parser.add_argument("--data", type=Path, default=os.environ.get("RELAY_DATA", ".state"))
    parser.add_argument("--runner", choices=RUNNERS, default=os.environ.get("RELAY_RUNNER", "demo"))
    args = parser.parse_args()
    if args.runner not in RUNNERS:
        parser.error("RELAY_RUNNER must name a registered runner.")
    logging.basicConfig(level=logging.INFO, format="%(levelname)s %(message)s")
    args.data.mkdir(mode=0o700, parents=True, exist_ok=True)
    try:
        token, token_file = access_token(args.data)
        store = Store(args.data / "relay.sqlite3")
        service = Service(store, RUNNERS[args.runner]())
    except (ValueError, RuntimeError) as error:
        parser.error(str(error))
    with Server((args.host, args.port), store, service, token) as server:
        # Closing the request loop from the main thread would deadlock shutdown().
        def shutdown(signum, frame):
            raise KeyboardInterrupt

        signal.signal(signal.SIGTERM, shutdown)
        service.start()
        print(f"Relay listening on http://{args.host}:{server.server_port} ({args.runner} runner)", flush=True)
        if token_file:
            print(f"Read your access token from {token_file}.", flush=True)
        try:
            server.serve_forever()
        except KeyboardInterrupt:
            service.stop.set()


if __name__ == "__main__":
    main()
