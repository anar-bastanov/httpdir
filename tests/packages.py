"""Exercise the packaged servers on the loopback interface."""

import http.cookiejar
import json
import ssl
import subprocess
import sys
from pathlib import Path
from tempfile import TemporaryDirectory
from urllib.request import HTTPCookieProcessor, HTTPSHandler, Request, build_opener

ROOT = Path(__file__).resolve().parents[1]


def smoke(command, tls=False):
    print("Testing", command, flush=True)
    with TemporaryDirectory() as folder:
        Path(folder, "sample.txt").write_bytes(b"sample")
        server = subprocess.Popen(
            [
                *command,
                folder,
                "--read-only",
                "--port",
                "0",
                "--bind",
                "127.0.0.1",
                "--timeout",
                "15",
                "--once",
                *(["--https"] if tls else []),
            ],
            stdout=subprocess.PIPE,
            text=True,
            encoding="utf8",
            cwd=ROOT / "dist",
        )
        try:
            links = {}
            for line in server.stdout:
                if "Host only" in line:
                    links["host"] = line.split()[-1]
                if "  Share " in line:
                    links["guest"] = line.split()[-1]
                if "Ready." in line:
                    break
            # Isolated local test with a fresh ephemeral certificate.
            client = build_opener(
                HTTPCookieProcessor(http.cookiejar.CookieJar()),
                HTTPSHandler(context=ssl._create_unverified_context()),
            )

            def read(url):
                with client.open(url, timeout=5) as response:
                    return response.read()

            root = links["guest"]
            assert root.startswith("https" if tls else "http:")
            assert b"httpdir" in read(links["host"])
            assert b"connect();" in read(root + "app.js")
            assert b"color-scheme" in read(root + "app.css")
            assert read(root + "qr").startswith(b"\x89PNG")
            assert json.loads(
                read(
                    Request(
                        root + "connect",
                        b"{}",
                        headers={
                            "Origin": root.split("/s/")[0],
                            "X-Httpdir": "1",
                            "Content-Type": "application/json",
                        },
                    )
                )
            ) == {"ok": True}
            assert json.loads(read(root + "status"))["host"]
            assert read(root + "file?path=sample.txt") == b"sample"
            assert server.wait(timeout=9) == 0
        finally:
            if server.poll() is None:
                server.terminate()
                server.wait(timeout=12)
            server.stdout.close()


if __name__ == "__main__":
    smoke([sys.executable, "-I", "-S", str(ROOT / "dist" / "httpdir.pyz")])
    smoke([sys.executable, "-I", "-m", "httpdir"], tls=True)
    print("Packaged server checks passed.")
