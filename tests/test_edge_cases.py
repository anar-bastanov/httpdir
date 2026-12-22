import logging
import socket
import ssl
import subprocess
import sys
from concurrent.futures import ThreadPoolExecutor
from threading import Barrier
from urllib.error import URLError
from urllib.parse import urlsplit
from urllib.request import urlopen

import pytest

from httpdir.app import create_app
from httpdir.cli import message_lock
from httpdir.config import Config, parse
from tools.check_release import version_for

from .test_server import Browser


@pytest.mark.parametrize(
    "args",
    [
        ["--port", "-1"],
        ["--port", "65536"],
        ["--port", "0.5"],
        ["-p", "abc"],
        ["--bind", ""],
        ["--timeout", "-2h"],
        ["--timeout", "5minutes"],
        ["--max-size", "1ib"],
        ["--max-size", "9XB"],
        ["--max-size", "-1"],
        ["--pin", "x123"],
        ["--pin", "123"],
        ["--log-level", "loud"],
        ["--quiet", "--log-level", "debug"],
        ["--cert", "cert.pem"],
        ["--collision", "destroy"],
        ["--upload-only", "--read-only"],
        ["--upload-only", "--messages", "messages.json"],
        ["--over"],
        [".", "-s", "."],
    ],
)
def test_bad_flags(args):
    with pytest.raises(SystemExit) as error:
        parse(args)
    assert error.value.code == 2


def test_invalid_paths(shared_dir):
    f = shared_dir / "file"
    f.touch()
    for args in [
        ["-d", str(f)],
        [str(shared_dir / "missing")],
        ["--messages", str(shared_dir)],
    ]:
        with pytest.raises(SystemExit):
            parse(args)


def test_versions():
    import tomllib
    from pathlib import Path

    version = tomllib.loads(
        (Path(__file__).resolve().parents[1] / "pyproject.toml").read_text("utf8")
    )["project"]["version"]
    assert version_for("v" + version) == ("httpdir", version)
    for tag in (
        version,
        "v" + version + "rc1",
        "v0" + version,
        "v" + version + ".0",
        "v" + version + "-local",
        "v1.0",
        "v" + version + "\n",
    ):
        with pytest.raises(ValueError):
            version_for(tag)


def test_message_store_exclusive(shared_dir):
    path = shared_dir / "notes.json"
    with message_lock(path):
        with pytest.raises(RuntimeError), message_lock(path):
            pytest.fail("A second writer claimed the message store")
        with message_lock(shared_dir / "second.json"):
            pass
    with message_lock(path):
        pass


def test_malformed_requests(shared_dir):
    user = Browser(create_app(Config(shared_dir, shared_dir)))
    for bad in (True, False, None, -1, "5", {}, [], 1.5, 2**53):
        assert user.post("uploads", name="file", size=bad).status_code == 400
    for bad in (None, [], [{}], [[1]], "file"):
        assert user.post("archives", paths=bad).status_code == 400
    for bad in (None, {}, 1, "", "   ", "A" * 65537):
        assert user.post("notes", text=bad).status_code == 400
    assert user.request("notes", "POST", json=["text"]).status_code == 400
    assert (
        user.request(
            "connect", "POST", data=b"{", content_type="application/json"
        ).status_code
        == 400
    )
    assert (
        user.request(
            "uploads", "POST", json={}, headers={"Origin": "https://wrong.example"}
        ).status_code
        == 403
    )
    assert not list(shared_dir.iterdir())


def race(*calls):
    start = Barrier(len(calls))

    def go(call):
        start.wait(timeout=5)
        response = call()
        return response.status_code

    with ThreadPoolExecutor(len(calls)) as pool:
        return sorted(pool.map(go, calls))


def test_two_tabs_replay_and_cancel(shared_dir):
    app = create_app(Config(shared_dir, shared_dir))
    first, second = Browser(app), Browser(app)
    # Both tabs share a session cookie but have independent HTTP clients.
    name = "ps_" + first.session.share
    value = first.client.get_cookie(name, path=first.url).value
    second.client.set_cookie(name, value, path=second.url)
    key = first.start("one.txt", 2)
    assert race(lambda: first.put(key, b"a"), lambda: second.put(key, b"a")) == [
        200,
        409,
    ]
    assert second.request(key).json["offset"] == 1
    assert race(lambda: first.put(key, b"b", 1), lambda: second.put(key, b"b", 1)) == [
        200,
        409,
    ]
    assert (shared_dir / "one.txt").read_bytes() == b"ab"
    assert second.request(key, "DELETE").status_code == 409
    other = second.start("two.txt", 1)
    codes = race(
        lambda: first.put(other, b"c"), lambda: second.request(other, "DELETE")
    )
    assert codes in ([200, 404], [200, 409])
    if (shared_dir / "two.txt").exists():
        assert (shared_dir / "two.txt").read_bytes() == b"c"
    assert not list(shared_dir.glob(".httpdir-*"))


def test_race_separate_servers(shared_dir):
    a, b = (Browser(create_app(Config(shared_dir, shared_dir))) for _ in range(2))
    x, y = a.start("same.txt", 1), b.start("same.txt", 1)
    assert race(lambda: a.put(x, b"a"), lambda: b.put(y, b"b")) == [200, 200]
    assert {p.read_bytes() for p in shared_dir.iterdir()} == {b"a", b"b"}


def test_once_only_one_commit(shared_dir):
    app = create_app(Config(shared_dir, shared_dir, once=True))
    a, b = Browser(app), Browser(app)
    x, y = a.start("a", 1), b.start("b", 1)
    assert race(lambda: a.put(x, b"a"), lambda: b.put(y, b"b")) in (
        [200, 409],
        [200, 410],
    )
    a.session.sweep(True)
    assert len(list(shared_dir.iterdir())) == 1
    assert len(a.session.history) == 1


def test_interrupted_download_releases_once(shared_dir):
    (shared_dir / "big").write_bytes(b"a" * 102400)
    app = create_app(Config(shared_dir, shared_dir, once=True))
    a, b = Browser(app), Browser(app)
    response = a.request("file?path=big", buffered=False)
    assert b.request("file?path=big").status_code == 409
    assert b.post("notes", text="too early").status_code == 409
    response.close()
    assert a.session.stop_at is None
    with b.request("file?path=big") as retry:
        assert retry.data == b"a" * 102400
    assert a.session.stop_at and not a.session.streaming


def test_activity_logs(shared_dir, caplog):
    app = create_app(Config(shared_dir, shared_dir, pin="729104"))
    caplog.set_level(logging.INFO, logger="httpdir")
    user = Browser(app)
    user.request("status")
    user.request("list")
    assert len(caplog.records) == 1
    assert "127.0.0.1  200 POST  Connected" in caplog.text
    key = user.start("file.txt", 1)
    user.put(key, b"x")
    assert user.request("file?path=file.txt").data == b"x"
    user.zip(["file.txt"])
    user.post("notes", text="private text")
    assert "Saved 'file.txt'" in caplog.text
    assert "Download 'file.txt'" in caplog.text
    assert "Download ZIP 'file.txt'" in caplog.text
    assert "Send text" in caplog.text
    caplog.set_level(logging.DEBUG, logger="httpdir")
    user.request("status?notes=private_query")
    user.request("file?path=%1B%5B2J%0A")
    user.request("nonexistent/secret")
    assert "GET  status" in caplog.text
    assert "404 GET" in caplog.text
    for secret in (
        user.session.share,
        key,
        "private text",
        "729104",
        "private_query",
        "secret",
        "\x1b",
    ):
        assert secret not in caplog.text
    assert all("\n" not in record.getMessage() for record in caplog.records)


def test_https_with_idle_connection_and_rejected_certificate(shared_dir):
    command = [
        sys.executable,
        "-u",
        "-m",
        "httpdir",
        str(shared_dir),
        "--https",
        "--bind",
        "127.0.0.1",
        "--port",
        "0",
        "--no-qr",
        "--timeout",
        "12",
    ]
    with subprocess.Popen(
        command, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, encoding="utf8"
    ) as server:
        try:
            url = next(line.split()[-1] for line in server.stdout if "  Share " in line)
            address = urlsplit(url)
            with pytest.raises(URLError) as rejected:
                urlopen(url, context=ssl.SSLContext(ssl.PROTOCOL_TLS_CLIENT), timeout=3)
            assert isinstance(rejected.value.reason, ssl.SSLCertVerificationError)

            # Leave an extra TCP connection idle, as a browser preconnect can do.
            with socket.create_connection((address.hostname, address.port), timeout=3):
                cert = ssl.get_server_certificate(
                    (address.hostname, address.port), timeout=3
                )
                trusted = ssl.create_default_context(cadata=cert)

                def fetch(path):
                    with urlopen(url + path, context=trusted, timeout=3) as response:
                        return response.read()

                with ThreadPoolExecutor(3) as pool:
                    html, js, css = pool.map(fetch, ["", "app.js", "app.css"])
                assert (
                    b"httpdir" in html
                    and b"connect();" in js
                    and b"color-scheme" in css
                )
        finally:
            if server.poll() is None:
                server.terminate()
                server.wait(timeout=5)


def test_second_server_same_directory(shared_dir):
    command = [
        sys.executable,
        "-u",
        "-m",
        "httpdir",
        str(shared_dir),
        "-b",
        "127.0.0.1",
        "--no-qr",
        "--timeout",
        "10",
        "--once",
    ]
    with subprocess.Popen(
        [*command, "-p", "0"],
        stdout=subprocess.PIPE,
        stderr=subprocess.STDOUT,
        encoding="utf8",
    ) as server:
        try:
            for line in server.stdout:
                if line.strip().startswith("Share "):
                    url = line.split()[-1]
                    break
            else:
                pytest.fail("First server failed to start")
            port = url.split(":")[2].split("/")[0]
            conflict = subprocess.run(
                [*command, "-p", port],
                capture_output=True,
                text=True,
                timeout=7,
                check=False,
            )
            assert conflict.returncode != 0 and "--port 0" in conflict.stderr
            another = subprocess.run(
                [*command, "-p", "0", "--timeout", "1"],
                check=True,
                capture_output=True,
                text=True,
                timeout=7,
            )
            assert another.returncode == 0 and url not in another.stdout
            with urlopen(url, timeout=3) as page:
                assert b"httpdir" in page.read()
        finally:
            if server.poll() is None:
                server.terminate()
                server.wait(timeout=5)
