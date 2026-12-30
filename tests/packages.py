import http.cookiejar
import json
import ssl
import subprocess
import sys
import tomllib
from pathlib import Path
from tempfile import TemporaryDirectory
from urllib.parse import urljoin
from urllib.request import (
    HTTPCookieProcessor,
    HTTPSHandler,
    Request,
    build_opener,
)

ROOT = Path(__file__).resolve().parents[1]


def smoke(command, tls=False, authless=False):
    print("Testing", command, flush=True)
    with (ROOT / "pyproject.toml").open("rb") as manifest:
        project = tomllib.load(manifest)["project"]

    version = subprocess.check_output(
        [*command, "--version"], text=True, cwd=ROOT / "dist", timeout=10
    ).strip()
    assert version == f"httpdir {project['version']}"

    with TemporaryDirectory() as folder:
        Path(folder, "sample.txt").write_bytes(b"sample")
        server = subprocess.Popen(
            [
                *command,
                folder,
                "--only-download",
                "--port",
                "0",
                "--bind",
                "127.0.0.1",
                "--color",
                "never",
                "--timeout",
                "15",
                "--once",
                *(["--authless"] if authless else []),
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
                if "  Direct " in line:
                    links["direct"] = line.split()[-1]
                if "Ready." in line:
                    break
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
                            "Origin": urljoin(root, "/").rstrip("/"),
                            "X-Httpdir": "1",
                            "Content-Type": "application/json",
                        },
                    )
                )
            ) == {"ok": True}
            status = json.loads(read(root + "status"))
            assert status["host"] and status["version"] == project["version"]
            assert status["authless"] == authless
            if authless:
                direct = links["direct"]
                assert direct == urljoin(root, "/")
                guest = build_opener(
                    HTTPSHandler(context=ssl._create_unverified_context())
                )
                with guest.open(direct, timeout=5) as response:
                    entry = json.load(response)[0]
                assert entry["url"] == "/sample.txt"
                with guest.open(direct + "sample.txt", timeout=5) as response:
                    assert response.read() == b"sample"
                    assert "Set-Cookie" not in response.headers
            else:
                assert "direct" not in links
                assert read(root + "file?path=sample.txt") == b"sample"
            assert server.wait(timeout=9) == 0
        finally:
            if server.poll() is None:
                server.terminate()
                server.wait(timeout=12)
            server.stdout.close()


if __name__ == "__main__":
    smoke([sys.executable, "-I", "-S", str(ROOT / "dist" / "httpdir.pyz")])
    smoke([sys.executable, "-I", "-m", "httpdir"], tls=True, authless=True)
    print("Packaged server checks passed.")
