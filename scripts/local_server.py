"""The whole healthsync server on one local address, for development.

    python scripts/local_server.py            # http://localhost:8080

Runs `healthsync web` (the website and the API) and `healthsync mcp` (sign-in and Claude's tools) and
joins them on one port the way deploy/Caddyfile does in production, reading from that file which
paths go to the MCP server. The app can then sign in locally with nothing else set up.

For development only, and kept that way. This file is outside src/, so it is not in the package or
the production image. It listens on this machine only, and it refuses to start with the settings of
a real server.
"""

import argparse
import http.client
import os
import re
import shlex
import signal
import socket
import subprocess
import sys
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import urlparse

CADDYFILE = Path(__file__).resolve().parents[1] / "deploy" / "Caddyfile"
HOP_BY_HOP = {"connection", "keep-alive", "transfer-encoding", "te", "trailer", "upgrade"}


def mcp_paths() -> list[str]:
    """The paths Caddy sends to the MCP server."""
    line = re.search(r"^\s*@mcp path (.+)$", CADDYFILE.read_text(), re.M)
    if not line:
        raise SystemExit("deploy/Caddyfile no longer has an '@mcp path' line")
    return shlex.split(line[1])


def is_mcp(path: str, patterns: list[str]) -> bool:
    return any(path.startswith(p[:-1]) if p.endswith("*") else path == p for p in patterns)


def proxy(port: int, web_port: int, mcp_port: int) -> ThreadingHTTPServer:
    patterns = mcp_paths()

    class Handler(BaseHTTPRequestHandler):
        protocol_version = "HTTP/1.1"

        def forward(self) -> None:
            if "Transfer-Encoding" in self.headers:
                self.send_error(411, "Send a Content-Length")
                return
            to_mcp = is_mcp(self.path.split("?")[0], patterns)
            body = self.rfile.read(int(self.headers.get("Content-Length") or 0))
            headers = {k: v for k, v in self.headers.items() if k.lower() not in HOP_BY_HOP}
            headers |= {"X-Forwarded-For": self.client_address[0], "X-Forwarded-Proto": "http"}
            conn = http.client.HTTPConnection("127.0.0.1", mcp_port if to_mcp else web_port)
            try:
                try:
                    conn.request(self.command, self.path, body or None, headers)
                    res = conn.getresponse()
                except OSError as exc:
                    self.send_error(502, str(exc))
                    return
                self.send_response_only(res.status)
                for k, v in res.getheaders():
                    if k.lower() not in HOP_BY_HOP:
                        self.send_header(k, v)
                if res.length is None:  # a stream, as the MCP server sends
                    self.send_header("Connection", "close")
                self.end_headers()
                while chunk := res.read1(65536):
                    self.wfile.write(chunk)
            except ConnectionError:  # the browser went away
                self.close_connection = True
            finally:
                conn.close()

        do_GET = do_HEAD = do_POST = do_PUT = do_PATCH = do_DELETE = do_OPTIONS = forward

        def log_message(self, *args) -> None:
            """The two servers behind this one log every request already."""

    return ThreadingHTTPServer(("127.0.0.1", port), Handler)


def refuse_a_real_server() -> None:
    from healthsync.config import get_settings

    settings = get_settings()
    if urlparse(settings.public_url).hostname not in ("localhost", "127.0.0.1"):
        raise SystemExit("HEALTHSYNC_PUBLIC_URL names a real server. This is for development on your own machine only.")
    if settings.token_store != "file":
        raise SystemExit("HEALTHSYNC_TOKEN_STORE is not 'file'. This is for development on your own machine only.")


def free_port() -> int:
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        return s.getsockname()[1]


def wait_for(port: int, child: subprocess.Popen) -> None:
    for _ in range(240):
        if child.poll() is not None:
            raise SystemExit("A server stopped at start-up. Its message is above.")
        try:
            socket.create_connection(("127.0.0.1", port), timeout=5).close()
            return
        except OSError:
            time.sleep(0.25)
    raise SystemExit("A server did not start within a minute.")


def main() -> None:
    args = argparse.ArgumentParser(description="Run the website, the API and sign-in on one local address.")
    args.add_argument("--port", type=int, default=8080)
    port = args.parse_args().port
    refuse_a_real_server()

    url = f"http://localhost:{port}"
    web_port, mcp_port = free_port(), free_port()
    env = os.environ | {"HEALTHSYNC_PUBLIC_URL": url}
    signal.signal(signal.SIGTERM, lambda *_: sys.exit(0))
    server = None
    children: list[subprocess.Popen] = []
    try:
        server = proxy(port, web_port, mcp_port)  # first, so a port in use is found before anything starts
        for command, p in (("web", web_port), ("mcp", mcp_port)):
            children.append(subprocess.Popen([sys.executable, "-m", "healthsync.cli", command, "--port", str(p)], env=env))
        for child, p in zip(children, (web_port, mcp_port), strict=True):
            wait_for(p, child)
        print(f"Ready on {url}. Stop with Ctrl+C.", flush=True)
        server.serve_forever()
    except KeyboardInterrupt:
        pass
    finally:
        for child in children:
            child.terminate()
        for child in children:
            child.wait()
        if server:
            server.server_close()


if __name__ == "__main__":
    main()
