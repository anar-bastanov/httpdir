import io
import ssl
import subprocess
import sys
import zipfile
from base64 import b64encode
from concurrent.futures import ThreadPoolExecutor
from urllib.error import HTTPError
from urllib.parse import urlsplit
from urllib.request import Request, urlopen

import pytest

from httpdir.app import create_app
from httpdir.config import CHUNK, Config, parse
from httpdir.storage import BLOCK

from .test_server import Browser


def test_direct_access_requires_opt_in(shared_dir):
    (shared_dir / "report.txt").write_bytes(b"example")
    app = create_app(parse([str(shared_dir)]))
    client = app.test_client()
    assert client.get("/").status_code == 404
    assert client.get("/report.txt").status_code == 404
    assert client.put("/report.txt", data=b"x").status_code == 404
    assert client.post("/", data=b"hi").status_code == 404
    assert not app.extensions["httpdir"].history


def test_browser_routes_do_not_shadow_files(shared_dir):
    app = create_app(Config(shared_dir, shared_dir, authless=True))
    session = app.extensions["httpdir"]
    client = app.test_client()
    for name in ("s", "h", "host", "status", "app.js", "text", "zip"):
        assert client.put("/" + name, data=b"file").status_code == 201
        assert client.get("/" + name).data == b"file"
        (shared_dir / name).unlink()

    for name in (
        "s/" + session.share + "/status",
        "h/" + session.admin,
        "host/" + session.admin,
    ):
        assert client.put("/" + name, data=b"nested").status_code == 201
        response = client.get("/" + name)
        assert response.data == b"nested"
        assert "Set-Cookie" not in response.headers
    assert not session.devices
    assert client.get(session.share_path).mimetype == "text/html"
    assert client.get(session.host_path).status_code == 302
    for path in (session.share_path, session.host_path):
        for separator in (":", "%3A"):
            url = path.replace(":", separator)
            assert client.put(url, data=b"x").status_code == 404


def test_browser_and_direct_clients_share_data(shared_dir):
    app = create_app(parse([str(shared_dir), "--authless"]))
    client = app.test_client()
    host = Browser(app, host=True)
    html = {"Accept": "text/html"}
    assert client.get(host.url, headers=html).mimetype == "text/html"
    assert client.get("/", headers=html).json == []
    assert client.get(host.url + "status").status_code == 401
    assert client.put(host.url + "status", data=b"bad").status_code == 404

    assert client.put("/work/report.txt", data=b"report").status_code == 201
    path = "Received/work/report.txt"
    assert host.request("file?path=" + path).data == b"report"
    assert client.get("/" + path, headers=html).data == b"report"
    assert client.post("/", data=b"line 1\nline 2").status_code == 201
    status = host.request("status").json
    assert status["notes"][0]["text"] == "line 1\nline 2"
    assert status["online"] == 1 and len(status["devices"]) == 1
    assert host.post("notes", text="reply").status_code == 200
    assert host.post("notes", text="\ud800").status_code == 400
    response = client.get("/?text", headers=html)
    assert response.mimetype == "text/plain" and response.data == b"reply"
    assert "Set-Cookie" not in response.headers


def test_ambiguous_direct_requests_have_no_side_effects(shared_dir):
    cfg = Config(shared_dir, shared_dir, authless=True, collision="overwrite")
    app = create_app(cfg)
    client = app.test_client()
    report = shared_dir / "report"
    report.write_bytes(b"original")
    assert client.get("/?text&zip").status_code == 400
    assert client.get("/report?text").status_code == 400
    assert client.put("/report?zip", data=b"other").status_code == 400
    assert client.post("/?zip", data=b"other").status_code == 400
    assert report.read_bytes() == b"original"
    assert not app.extensions["httpdir"].history


def test_direct_pin(shared_dir):
    cfg = parse(
        [str(shared_dir), "--authless", "--pin", "0123", "--pin-limit", "2/2m"]
    )
    app = create_app(cfg)
    client = app.test_client()
    response = client.get("/")
    assert response.status_code == 401
    assert response.headers["WWW-Authenticate"].startswith("Basic ")
    assert client.put("/a", data=b"a").status_code == 401
    assert client.post("/", data=b"a").status_code == 401
    assert not cfg.destination.exists()
    auth = ("httpdir", "0123")
    assert client.get("/", auth=auth).json == []
    assert client.put("/a", data=b"a", auth=auth).status_code == 201
    assert client.get("/").status_code == 401
    session = app.extensions["httpdir"]
    assert not session.devices
    for _ in range(2):
        assert client.get("/", auth=("", "9999")).status_code == 401
    response = client.post(
        session.share_path + "connect",
        json={"pin": "0123"},
        headers={"X-Httpdir": "1"},
    )
    assert response.status_code == 429
    assert 0 < int(response.headers["Retry-After"]) <= 120


def test_direct_permissions(shared_dir, transfer_flags):
    (shared_dir / "report.txt").write_bytes(b"example")
    cfg = parse([str(shared_dir), "--authless", *transfer_flags])
    client = create_app(cfg).test_client()
    downloads = "--no-download" not in transfer_flags
    uploads = "--no-upload" not in transfer_flags
    text = "--no-text" not in transfer_flags

    expected = 200 if downloads else 403
    for path in ("/report.txt", "/?zip", "/?zip=report.txt"):
        response = client.get(path)
        assert response.status_code == expected
        response.close()

    response = client.put("/new.txt", data=b"example")
    assert response.status_code == (201 if uploads else 403)
    assert (cfg.destination / "new.txt").exists() == uploads
    response = client.post("/", data=b"hello")
    assert response.status_code == (201 if text else 403)
    response = client.get("/?text")
    assert response.status_code == (200 if text else 403)
    if text:
        assert response.data == b"hello"
    if not downloads and not uploads:
        assert client.get("/").data == b"hello"
    else:
        assert client.get("/").status_code == expected


def test_direct_text_only(shared_dir):
    cfg = parse([str(shared_dir), "--authless", "--only-text"])
    client = create_app(cfg).test_client()
    assert client.get("/").status_code == 204
    assert client.put("/x", data=b"x").status_code == 403
    assert client.get("/x").status_code == 403
    assert client.get("/?zip").status_code == 403
    for bad in (b" ", b"\xff", b"a" * 65537):
        assert client.post("/", data=bad).status_code == 400
    text = "café\nb\n".encode()
    assert client.post("/", data=text).status_code == 201
    assert client.get("/").data == text


def test_direct_zip(shared_dir):
    (shared_dir / "a").write_bytes(b"1")
    (shared_dir / "b").write_bytes(b"2")
    (shared_dir / "c").write_bytes(b"3")
    (shared_dir / "docs").mkdir()
    (shared_dir / "docs/note").write_bytes(b"4")
    cfg = parse([str(shared_dir), "--authless", "--only-download"])
    client = create_app(cfg).test_client()
    for url, names in (
        ("/?zip=a&zip=b", {"a", "b"}),
        ("/docs/?zip", {"docs/", "docs/note"}),
        ("/?zip", {"a", "b", "c", "docs/", "docs/note"}),
    ):
        response = client.get(url)
        assert response.mimetype == "application/zip"
        with zipfile.ZipFile(io.BytesIO(response.data)) as archive:
            assert set(archive.namelist()) == names
    assert client.get("/?zip=../x").status_code == 400
    assert client.get("/?zip=a&zip=").status_code == 400


def test_direct_upload(shared_dir):
    cfg = parse([str(shared_dir), "--authless", "--only-upload"])
    app = create_app(cfg)
    client = app.test_client()
    state = app.extensions["httpdir"]
    assert client.get("/").status_code == 403
    assert client.get("/a.txt").status_code == 403
    assert client.post("/", data=b"text").status_code == 403
    assert client.put("/.private", data=b"x").status_code == 400
    assert client.put("/x/../y", data=b"x").status_code == 400
    assert client.put("/bad%5cname", data=b"x").status_code == 400
    url = "/report.txt"
    for headers in (
        {"Origin": "http://other"},
        {"Content-Range": "bytes 0-1/2"},
    ):
        assert client.put(url, data=b"hi", headers=headers).status_code >= 400
    assert client.put(url).status_code == 411
    assert not cfg.destination.exists()
    data = b"a" * CHUNK + b"end"
    response = client.put(url, data=data)
    assert response.status_code == 201
    assert response.json == {"saved": "report.txt", "offset": len(data)}
    assert (cfg.destination / "report.txt").read_bytes() == data
    assert "Set-Cookie" not in response.headers
    assert not state.devices and not state.busy and not state.uploads
    assert state.history[0]["device"] == "Direct"
    assert state.history[0]["kind"] == "Upload"
    duplicate = client.put(url, data=b"more")
    assert duplicate.json["saved"] == "report (1).txt"
    assert client.put("/x/y", data=b"nested").status_code == 201
    assert (cfg.destination / "x/y").read_bytes() == b"nested"
    state.blocked.add("127.0.0.1")
    assert client.put(url, data=b"no").status_code == 403


@pytest.mark.parametrize("collision", ["rename", "reject", "overwrite"])
def test_simultaneous_direct_uploads(shared_dir, collision):
    cfg = parse(
        [
            str(shared_dir),
            "-d",
            str(shared_dir),
            "--authless",
            "--collision",
            collision,
        ]
    )
    app = create_app(cfg)

    def send(i):
        return app.test_client().put("/same.txt", data=bytes([i]))

    with ThreadPoolExecutor(4) as pool:
        responses = list(pool.map(send, range(4)))
    saved = [r for r in responses if r.status_code == 201]
    expected = 1 if collision == "reject" else 4
    assert len(saved) == len(app.extensions["httpdir"].history) == expected
    assert len(list(shared_dir.iterdir())) == (
        4 if collision == "rename" else 1
    )
    if collision == "overwrite":
        assert (shared_dir / "same.txt").read_bytes() in [
            bytes([i]) for i in range(4)
        ]
        return
    for i, response in enumerate(responses):
        if response.status_code == 201:
            path = shared_dir / response.json["saved"]
            assert path.read_bytes() == bytes([i])
        else:
            assert response.status_code == 409


def test_direct_upload_limits(shared_dir):
    cfg = Config(shared_dir, shared_dir, authless=True, max_size=5, once=True)
    url = "/report.txt"
    app = create_app(cfg)
    client = app.test_client()
    assert client.put(url, data=b"123456").status_code == 413
    response = client.put(
        url, data=b"123", environ_overrides={"CONTENT_LENGTH": "5"}
    )
    assert response.status_code == 400
    assert not list(shared_dir.iterdir())
    zero = client.put(url, environ_overrides={"CONTENT_LENGTH": "0"})
    assert zero.status_code == 201
    assert (shared_dir / "report.txt").read_bytes() == b""
    assert client.put(url, data=b"x").status_code == 410


def test_direct_files(shared_dir):
    folder = shared_dir / "Photos"
    folder.mkdir()
    (folder / "été #1.txt").write_bytes(b"hello")
    (folder / ".private").touch()
    (folder / "private.json").touch()
    config = Config(
        shared_dir, shared_dir, authless=True, uploads=False, text=False
    )
    config.protected.add(folder / "private.json")
    app = create_app(config)
    client = app.test_client()
    session = app.extensions["httpdir"]
    root = client.get("/")
    assert root.json[0]["url"] == "/Photos/"
    assert "Set-Cookie" not in root.headers
    entries = client.get(root.json[0]["url"]).json
    assert len(entries) == 1
    url = entries[0]["url"]
    assert url.endswith("%C3%A9t%C3%A9%20%231.txt")
    assert client.head(url).content_length == 5
    assert client.get(url, headers={"Range": "bytes=0-1"}).data == b"he"
    assert not session.history
    result = client.get(url + "?preview=1")
    assert result.data == b"hello"
    assert result.headers["Content-Disposition"].startswith("attachment")
    assert not session.devices
    assert len(session.history) == 1
    assert session.history[0]["device"] == "Direct"
    assert session.history[0]["size"] == 5

    for name in [".private", "private.json", "%2e%2e/test", "bad%5cpath"]:
        assert client.get("/Photos/" + name).status_code in (400, 404)
    assert client.put(url, data=b"x").status_code == 403
    assert client.post("/", data=b"hi").status_code == 403
    assert client.get(session.share_path + "status").status_code == 401
    session.blocked.add("127.0.0.1")
    assert client.get(url).status_code == 403
    assert client.get("/").status_code == 403


def test_once_requires_a_complete_download(shared_dir):
    (shared_dir / "a").write_bytes(b"abc")
    app = create_app(Config(shared_dir, shared_dir, authless=True, once=True))
    client = app.test_client()
    session = app.extensions["httpdir"]
    etag = client.head("/a").headers["ETag"]
    assert client.get("/a", headers={"If-None-Match": etag}).status_code == 304
    for selection, data in (("0-0", b"a"), ("-1", b"c"), ("1-", b"bc")):
        response = client.get("/a", headers={"Range": "bytes=" + selection})
        assert response.status_code == 206 and response.data == data
    assert (
        not session.history and not session.stop_at and not session.streaming
    )
    assert client.get("/a", headers={"Range": "bytes=0-"}).data == b"abc"
    assert session.stop_at and len(session.history) == 1


@pytest.mark.parametrize("archive", [False, True])
def test_file_changes_during_download(shared_dir, archive):
    path = shared_dir / "report"
    original = b"a" * (3 * BLOCK)
    path.write_bytes(original)
    app = create_app(Config(shared_dir, shared_dir, authless=True, once=True))
    client = app.test_client()
    state = app.extensions["httpdir"]
    url = "/?zip=report" if archive else "/report"

    with client.get(url, buffered=False) as response:
        with path.open("r+b") as f:
            f.truncate(BLOCK)
        with pytest.raises(OSError, match="truncated"):
            response.get_data()
    assert not state.history and not state.streaming and not state.stop_at

    path.write_bytes(original)
    with client.get(url, buffered=False) as response:
        with path.open("ab") as f:
            f.write(b"later")
        data = response.data
    if archive:
        with zipfile.ZipFile(io.BytesIO(data)) as z:
            data = z.read("report")
    assert data == original
    assert state.stop_at and len(state.history) == 1


def test_missing_single_file_does_not_produce_empty_zip(shared_dir):
    file = shared_dir / "report"
    file.touch()
    app = create_app(Config(file, shared_dir, authless=True, once=True))
    file.unlink()
    assert app.test_client().get("/?zip").status_code == 404
    assert not app.extensions["httpdir"].stop_at


def test_interrupted_overwrite_does_not_claim_once(shared_dir):
    cfg = Config(
        shared_dir, shared_dir, authless=True, once=True, collision="overwrite"
    )
    app = create_app(cfg)
    client = app.test_client()
    report = shared_dir / "report"
    report.write_bytes(b"original")
    result = client.put(
        "/report",
        data=b"x" * CHUNK,
        environ_overrides={"CONTENT_LENGTH": str(CHUNK + 1)},
    )
    assert result.status_code == 400
    assert report.read_bytes() == b"original"
    assert list(shared_dir.iterdir()) == [report]
    state = app.extensions["httpdir"]
    assert not state.busy and not state.uploads and not state.history
    browser = Browser(app)
    assert browser.put(browser.start("report", 2), b"ok").status_code == 200
    assert report.read_bytes() == b"ok"
    assert client.put("/report", data=b"later").status_code == 410


def test_direct_single_file(shared_dir):
    source = shared_dir / "report.txt"
    source.write_bytes(b"report")
    (shared_dir / "other").touch()
    cfg = parse([str(source), "--authless", "--only-download", "--once"])
    app = create_app(cfg)
    host = Browser(app, host=True)
    client = app.test_client()
    assert client.get("/other").status_code == 404
    assert client.head("/report.txt").status_code == 200
    assert client.get("/").data == b"report"
    assert client.get("/report.txt").status_code == 410
    status = host.request("status").json
    assert status["online"] == 1 and status["authless"]
    assert status["history"][0]["name"] == "report.txt"


@pytest.mark.parametrize("tls", [False, True])
@pytest.mark.parametrize(
    "pin,empty", [(None, False), ("0123", False), (None, True)]
)
def test_direct_upload_server(shared_dir, tls, pin, empty):
    command = [
        sys.executable,
        "-u",
        "-m",
        "httpdir",
        "--bind",
        "127.0.0.1",
        "--port",
        "0",
        "--authless",
        "--only-upload",
        "--qr",
        "none",
        "--color",
        "never",
        "--once",
        "-d",
        str(shared_dir),
        "--timeout",
        "15",
    ]
    if tls:
        command.append("--https")
    if pin:
        command.extend(["--pin", pin])
    if empty:
        command.extend(["--max-size", "1"])
    with subprocess.Popen(
        command,
        stdout=subprocess.PIPE,
        stderr=subprocess.STDOUT,
        encoding="utf8",
    ) as server:
        try:
            for line in server.stdout:
                if line.strip().startswith("Direct ") and "://" in line:
                    url = line.split()[-1]
                    break
            else:
                pytest.fail("Missing upload address")
            assert urlsplit(url).path == "/"
            context = None
            if tls:
                address = urlsplit(url)
                cert = ssl.get_server_certificate(
                    (address.hostname, address.port), timeout=3
                )
                context = ssl.create_default_context(cadata=cert)

            def put(data, password):
                req = Request(url + "sample.txt", data=data, method="PUT")
                if password:
                    credentials = b64encode(f"httpdir:{password}".encode())
                    req.add_header(
                        "Authorization", "Basic " + credentials.decode()
                    )
                return urlopen(req, timeout=5, context=context)

            payload = b"x" * (5 * 1024**2) + b"end"
            if pin:
                for attempt, body in [(None, b"x"), ("9999", payload)]:
                    with pytest.raises(HTTPError) as error:
                        put(body, attempt)
                    with error.value as response:
                        assert response.code == 401
                        challenge = response.headers["WWW-Authenticate"]
                        assert challenge.startswith("Basic ")
                        assert b"PIN" in response.read()
                    assert not list(shared_dir.iterdir())

            if empty:
                with pytest.raises(HTTPError) as error:
                    put(payload, pin)
                with error.value as response:
                    assert response.status == 413
                assert not list(shared_dir.iterdir())
                payload = b""

            with put(payload, pin) as response:
                assert response.status == 201
            assert (shared_dir / "sample.txt").read_bytes() == payload
            assert server.wait(timeout=6) == 0
            output = server.stdout.read()
            assert "  201 PUT  Direct upload " in output
            assert output.endswith("\n\n  httpdir stopped.\n")
            assert "\n\n\n" not in output
        finally:
            if server.poll() is None:
                server.terminate()
                server.wait(timeout=5)
