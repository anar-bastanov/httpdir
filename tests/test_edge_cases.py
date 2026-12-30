import logging
import re
import socket
import ssl
import subprocess
import sys
from concurrent.futures import ThreadPoolExecutor
from threading import Barrier
from urllib.error import URLError
from urllib.parse import urlsplit
from urllib.request import urlopen

import ifaddr
import pytest

from httpdir import __version__
from httpdir.app import create_app
from httpdir.cli import (
    LogFormatter,
    _print_startup,
    addresses,
    message_lock,
    print_links,
    use_color,
)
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
        ["--pin-limit", "3"],
        ["--pin", "0123", "--pin-limit", "0"],
        ["--pin", "0123", "--pin-limit", "2/0s"],
        ["--pin", "0123", "--pin-limit", "-1/1m"],
        ["--pin", "0123", "--pin-limit", "1/"],
        ["--pin", "0123", "--pin-limit", "five/2m"],
        ["--pin", "0123", "--pin-limit", "5/1m/2m"],
        ["--log-level", "loud"],
        ["--quiet", "--log-level", "debug"],
        ["--no-qr"],
        ["-V"],
        ["--log-level", "quiet"],
        ["--cert", "cert.pem"],
        ["--collision", "destroy"],
        ["--read-only"],
        ["--download-only"],
        ["--upload-only"],
        ["--text-only"],
        ["--only-upload", "--only-upload"],
        ["--no-text", "--no-text"],
        ["--only-text", "--only-upload"],
        ["--only-text", "--no-text"],
        ["--no-download", "--only-upload"],
        ["--only-download", "--messages", "messages.json"],
        ["--no-download", "--no-upload", "--no-text"],
        ["--no-text", "--messages", "messages.json"],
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
        ["-d", str(f / "inbox")],
        [str(shared_dir / "missing")],
        ["--messages", str(shared_dir)],
        ["--messages", str(f / "notes")],
        [
            "--messages",
            str(shared_dir / "notes"),
            "-d",
            str(shared_dir / "notes/inbox"),
        ],
    ]:
        with pytest.raises(SystemExit):
            parse(args)


@pytest.mark.parametrize("flag", ["--version", "-v"])
def test_cli_version(flag, shared_dir, monkeypatch, capsys):
    monkeypatch.chdir(shared_dir)
    with pytest.raises(SystemExit) as exit_code:
        parse([flag])

    assert exit_code.value.code == 0
    assert capsys.readouterr().out.strip() == f"httpdir {__version__}"
    assert not list(shared_dir.iterdir())


def test_cli_options(shared_dir, capsys):
    cfg = parse([str(shared_dir), "--no-upload", "--qr", "none"])
    assert cfg.downloads and not cfg.uploads and cfg.text
    networks = addresses("127.0.0.1", cfg.qr)
    print_links(cfg, networks, ["http://127.0.0.1:8000/"])
    output = capsys.readouterr().out
    assert "Share" in output and "QR" not in output
    assert parse(["-q"]).log_level == parse(["--quiet"]).log_level == "quiet"
    assert parse(["--pin", "0123"]).pin_limit == (5, 60)
    assert parse(["--pin", "0123", "--pin-limit", "2"]).pin_limit == (2, 60)


def startup(shared_dir, capsys, *args):
    cfg = parse(
        [str(shared_dir), "--authless", "--pin", "0123", "--qr", "none", *args]
    )
    networks = {"10.0.0.1": "Wi-Fi", "10.0.0.2": "Ethernet"}
    urls = [f"http://{ip}:8000/s/key" for ip in networks]
    session = type("Session", (), {"networks": networks, "urls": urls})
    _print_startup(cfg, session, "http://127.0.0.1:8000/host")
    return capsys.readouterr().out


def test_startup_output_is_grouped(shared_dir, capsys, monkeypatch):
    monkeypatch.setenv("FORCE_COLOR", "1")
    output = startup(
        shared_dir, capsys, "--color", "never", "--collision", "overwrite"
    )
    assert "\x1b" not in output
    assert "\n\n\n" not in output and output.endswith("private.\n\n")
    groups = [group.split("\n") for group in output.strip("\n").split("\n\n")]
    assert [group[0].split()[0] for group in groups] == [
        "httpdir",
        "Sharing",
        "Use",
        "Host",
        "Share",
        "Share",
        "Ready.",
    ]
    assert [line.split()[0] for line in groups[4]] == ["Share", "Direct"]


def test_color_only_styles_the_plain_output(shared_dir, capsys, monkeypatch):
    monkeypatch.setenv("NO_COLOR", "1")
    monkeypatch.setattr("httpdir.cli.segno.make_qr", lambda *args, **kw: qr)
    qr = type("QR", (), {"terminal": lambda self, **kw: print("[qr]")})()
    args = ("--collision", "overwrite", "--qr", "all")
    plain = startup(shared_dir, capsys, *args)
    colored = startup(shared_dir, capsys, *args, "--color", "always")
    assert "\x1b" not in plain and "\x1b[1mShare\x1b[0m     " in colored
    assert re.sub("\x1b\\[[0-9;]*m", "", colored) == plain
    assert not set(re.findall("\x1b\\[([0-9;]*)m", colored)) - {
        "0",
        "1",
        "2",
        "36",
        "1;31",
        "1;32",
    }
    for link in (
        "http://127.0.0.1:8000/host",
        "http://10.0.0.1:8000/s/key",
        "http://10.0.0.2:8000/",
        "10.0.0.2",
    ):
        assert f"\x1b[36m{link}\x1b[0m" in colored


@pytest.mark.parametrize(
    "choice, env, tty, expected",
    [
        ("auto", {}, True, True),
        ("auto", {}, False, False),
        ("auto", {"NO_COLOR": "1"}, True, False),
        ("auto", {"NO_COLOR": ""}, True, True),
        ("auto", {"TERM": "dumb"}, True, False),
        ("auto", {"FORCE_COLOR": "1"}, False, True),
        ("auto", {"NO_COLOR": "1", "FORCE_COLOR": "1"}, True, False),
        ("never", {"FORCE_COLOR": "1"}, True, False),
        ("always", {"NO_COLOR": "1"}, False, True),
    ],
)
def test_color_choice(choice, env, tty, expected, monkeypatch):
    for name in ("NO_COLOR", "FORCE_COLOR", "TERM"):
        monkeypatch.delenv(name, raising=False)
    for name, value in env.items():
        monkeypatch.setenv(name, value)
    monkeypatch.setattr("httpdir.cli._enable_ansi", lambda stream: True)
    stream = type("Stream", (), {"isatty": lambda self: tty})()
    assert use_color(stream, choice) is expected


def test_log_colors_never_touch_messages():
    def line(color, level, message="1.2.3.4  404 GET  file"):
        record = logging.LogRecord(
            "httpdir", level, __file__, 1, "%s", (message,), None
        )
        record.created = 0
        return LogFormatter(color).format(record)

    time = line(False, 20)[:8]
    assert line(False, 40) == time + "  1.2.3.4  404 GET  file"
    assert line(True, 40) == (
        f"\x1b[2m{time}\x1b[0m  "
        "\x1b[36m1.2.3.4\x1b[0m\x1b[31m  404 GET  file\x1b[0m"
    )
    assert line(True, 20).endswith(
        "\x1b[0m  \x1b[36m1.2.3.4\x1b[0m  404 GET  file"
    )
    for message in ("Active browsers: 1", "1.2.3.4x  file", "Host 1.2.3.4"):
        plain = line(False, 20, message)
        assert re.sub("\x1b\\[[0-9;]*m", "", line(True, 20, message)) == plain
        assert "\x1b[36m" not in line(True, 20, message)


@pytest.mark.parametrize("kind", ["upload", "download", "text"])
def test_only_matches_disabling_the_other_two(kind):
    others = {"upload", "download", "text"} - {kind}
    assert parse([f"--only-{kind}"]) == parse([f"--no-{k}" for k in others])


def test_share_file_named_version(shared_dir, monkeypatch):
    monkeypatch.chdir(shared_dir)
    (shared_dir / "version").write_bytes(b"release notes")
    user = Browser(create_app(parse(["version"])))

    assert user.request("file?path=version").data == b"release notes"


def test_share_directory_named_version(shared_dir, monkeypatch):
    monkeypatch.chdir(shared_dir)
    folder = shared_dir / "version"
    folder.mkdir()
    assert parse(["version"]).source == folder


def test_missing_version_path(shared_dir, monkeypatch):
    monkeypatch.chdir(shared_dir)
    with pytest.raises(SystemExit) as error:
        parse(["version"])
    assert error.value.code == 2


def test_versions():
    import tomllib
    from pathlib import Path

    version = tomllib.loads(
        (Path(__file__).resolve().parents[1] / "pyproject.toml").read_text(
            "utf8"
        )
    )["project"]["version"]
    assert __version__ == version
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
            "uploads",
            "POST",
            json={},
            headers={"Origin": "https://wrong.example"},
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
    name = "ps_" + first.session.share
    value = first.client.get_cookie(name, path=first.url).value
    second.client.set_cookie(name, value, path=second.url)

    key = first.start("one.txt", 2)
    assert race(
        lambda: first.put(key, b"a"), lambda: second.put(key, b"a")
    ) == [
        200,
        409,
    ]
    assert second.request(key).json["offset"] == 1
    assert race(
        lambda: first.put(key, b"b", 1), lambda: second.put(key, b"b", 1)
    ) == [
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


@pytest.mark.parametrize("separate_servers", [False, True])
@pytest.mark.parametrize("policy", ["rename", "reject", "overwrite"])
def test_collision_on_last_chunk(shared_dir, policy, separate_servers):
    inbox = shared_dir / "Received"
    cfg = Config(shared_dir, inbox, collision=policy)
    app = create_app(cfg)
    first = Browser(app)
    second = Browser(create_app(cfg) if separate_servers else app)
    a = first.start("photos/same.txt", 6)
    b = second.start("photos/same.txt", 6)
    assert first.put(a, b"abc").status_code == 200
    assert second.put(b, b"123").status_code == 200

    results = race(
        lambda: first.put(a, b"def", 3), lambda: second.put(b, b"456", 3)
    )
    assert results == ([200, 409] if policy == "reject" else [200, 200])
    files = {p.name: p.read_bytes() for p in (inbox / "photos").iterdir()}
    if policy == "rename":
        assert set(files) == {"same.txt", "same (1).txt"}
        assert set(files.values()) == {b"abcdef", b"123456"}
    else:
        assert set(files) == {"same.txt"}
        assert files["same.txt"] in {b"abcdef", b"123456"}

    for user in (first, second):
        assert all(item.saved for item in user.session.uploads.values())
    assert not list(shared_dir.rglob(".httpdir-*"))


def test_long_duplicate_names(shared_dir):
    user = Browser(create_app(Config(shared_dir, shared_dir)))
    stem = "a" * 247
    name = stem + "🌐.txt"
    (shared_dir / name).write_bytes(b"first")
    for n in (1, 2):
        data = bytes([n])
        response = user.put(user.start(name, 1), data)
        saved = f"{stem} ({n}).txt"
        assert response.json["saved"] == saved
        assert (shared_dir / saved).read_bytes() == data
    assert (shared_dir / name).read_bytes() == b"first"


def test_file_replaces_inbox(shared_dir):
    inbox = shared_dir / "Received"
    user = Browser(create_app(Config(shared_dir, inbox)))
    key = user.start("hello", 2)
    inbox.write_bytes(b"original")
    assert user.put(key, b"hi").status_code == 409
    assert user.post("uploads", name="file", size=2).status_code == 409
    assert inbox.read_bytes() == b"original"
    assert not user.session.uploads
    assert not list(shared_dir.glob(".httpdir-*"))


def test_deleted_inbox_between_uploads(shared_dir):
    inbox = shared_dir / "Received"
    user = Browser(create_app(Config(shared_dir, inbox)))
    for data in (b"one", b"two"):
        key = user.start("file", len(data))
        assert user.put(key, data).status_code == 200
        assert (inbox / "file").read_bytes() == data
        (inbox / "file").unlink()
        inbox.rmdir()


@pytest.mark.parametrize("resume", [False, True])
def test_partial_file_lost(shared_dir, resume):
    inbox = shared_dir / "Received"
    inbox.mkdir()
    user = Browser(create_app(Config(shared_dir, inbox)))
    key = user.start("file", 6)
    assert user.put(key, b"abc").status_code == 200
    partial = next(inbox.glob(".httpdir-*"))
    partial.unlink()
    inbox.rmdir()

    response = user.request(key) if resume else user.put(key, b"def", 3)
    assert response.status_code == 410
    assert not user.session.uploads
    assert not inbox.exists()
    assert user.put(user.start("file", 6), b"abcdef").status_code == 200
    assert (inbox / "file").read_bytes() == b"abcdef"


def test_truncated_partial_cannot_publish(shared_dir):
    user = Browser(create_app(Config(shared_dir, shared_dir)))
    key = user.start("file", 6)
    assert user.put(key, b"abc").status_code == 200
    next(shared_dir.glob(".httpdir-*")).write_bytes(b"")
    assert user.put(key, b"def", 3).status_code == 410
    assert not list(shared_dir.iterdir())


def test_replaced_partial_is_left_alone(shared_dir):
    user = Browser(create_app(Config(shared_dir, shared_dir)))
    key = user.start("file", 6)
    assert user.put(key, b"abc").status_code == 200
    partial = next(shared_dir.glob(".httpdir-*"))
    replacement = shared_dir / "replacement"
    replacement.write_bytes(b"xyz")
    replacement.replace(partial)

    assert user.put(key, b"def", 3).status_code == 410
    user.session.sweep(shutdown=True)
    assert partial.read_bytes() == b"xyz"
    assert not (shared_dir / "file").exists()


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


def test_share_link_without_trailing_slash(shared_dir):
    app = create_app(Config(shared_dir, shared_dir))
    client = app.test_client()
    prefix = app.extensions["httpdir"].share_path
    response = client.get(prefix.rstrip("/"))
    assert response.status_code == 308
    assert response.location == prefix
    assert client.get(response.location).status_code == 200

    response = client.get(prefix + "report.pdf")
    assert response.status_code == 404
    assert "Appending a filename" in response.json["error"]
    assert prefix.encode() not in response.data
    assert not app.extensions["httpdir"].history

    for path in ("/", "/s:expired/"):
        page = client.get(path, headers={"Accept": "text/html"})
        assert page.status_code == 404
        assert b"Share link" in page.data
        assert prefix.encode() not in page.data
        assert client.get(path).is_json


def test_network_choices(monkeypatch, capsys):
    from unittest.mock import MagicMock

    probe = MagicMock()
    probe.__enter__.return_value.getsockname.return_value = ("10.1.2.3", 0)
    monkeypatch.setattr(socket, "socket", lambda *args: probe)
    adapters = [
        ifaddr.Adapter("lo", "lo", [ifaddr.IP("10.255.255.254", 32, "lo")]),
        ifaddr.Adapter(
            "offline", "VPN", [ifaddr.IP("192.168.0.20", 24, "VPN")]
        ),
        ifaddr.Adapter(
            "eth0",
            "Ethernet",
            [
                ifaddr.IP("169.254.1.2", 16, "eth0"),
                ifaddr.IP("192.168.1.2", 24, "eth0"),
                ifaddr.IP(("::1", 0, 0), 128, "eth0"),
            ],
        ),
        ifaddr.Adapter(
            "wlan0", "Wireless", [ifaddr.IP("10.1.2.3", 24, "Wi-Fi\n")]
        ),
    ]
    monkeypatch.setattr(ifaddr, "get_adapters", lambda: adapters)
    monkeypatch.setattr("httpdir.cli.disconnected", lambda _: {"offline"})
    networks = addresses("0.0.0.0")
    assert list(networks) == ["10.1.2.3", "192.168.1.2", "169.254.1.2"]
    assert networks["10.1.2.3"] == "Wi-Fi"
    assert list(addresses("127.0.0.1")) == ["127.0.0.1"]
    with pytest.raises(ValueError, match="--qr"):
        addresses("127.0.0.1", "10.1.2.3")
    qr = MagicMock()
    monkeypatch.setattr("httpdir.cli.segno.make_qr", qr)
    for choice, count in [("192.168.1.2", 1), ("all", 3)]:
        cfg = parse(["--qr", choice])
        networks = addresses(cfg.bind, cfg.qr)
        urls = [f"http://{ip}:8000/example" for ip in networks]
        print_links(cfg, networks, urls)
        if count == 1:
            assert urls[0] == "http://192.168.1.2:8000/example"
        assert [call.args[0] for call in qr.call_args_list] == urls[:count]
        assert capsys.readouterr().out.count("QR code for ") == count
        qr.reset_mock()

    probe.__enter__.return_value.getsockname.return_value = ("192.168.0.20", 0)
    assert "192.168.0.20" not in addresses("0.0.0.0")
    with pytest.raises(ValueError):
        addresses("0.0.0.0", "192.168.0.20")


def test_qr_host_only(shared_dir):
    app = create_app(Config(shared_dir, shared_dir))
    guest, host = Browser(app), Browser(app, True)
    host.session.networks = {"10.0.0.1": "Wi-Fi", "10.0.0.2": "Ethernet"}
    host.session.urls = ["http://" + ip for ip in host.session.networks]
    assert not guest.request("status").json["networks"]
    assert guest.request("qr").status_code == 403
    assert host.request("qr").data != host.request("qr?index=1").data
    for index in ("-1", "2", "bad"):
        assert host.request("qr?index=" + index).status_code == 400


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
        "--qr",
        "none",
        "--color",
        "never",
        "--timeout",
        "12",
    ]
    with subprocess.Popen(
        command,
        stdout=subprocess.PIPE,
        stderr=subprocess.STDOUT,
        encoding="utf8",
    ) as server:
        try:
            url = next(
                line.split()[-1]
                for line in server.stdout
                if "  Share " in line
            )
            address = urlsplit(url)
            with pytest.raises(URLError) as rejected:
                urlopen(
                    url,
                    context=ssl.SSLContext(ssl.PROTOCOL_TLS_CLIENT),
                    timeout=3,
                )
            assert isinstance(
                rejected.value.reason, ssl.SSLCertVerificationError
            )

            with socket.create_connection(
                (address.hostname, address.port), timeout=3
            ):
                cert = ssl.get_server_certificate(
                    (address.hostname, address.port), timeout=3
                )
                trusted = ssl.create_default_context(cadata=cert)

                def fetch(path):
                    with urlopen(
                        url + path, context=trusted, timeout=3
                    ) as response:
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


def test_second_server_same_directory(shared_dir, monkeypatch):
    monkeypatch.delenv("NO_COLOR", raising=False)
    monkeypatch.setenv("FORCE_COLOR", "1")
    command = [
        sys.executable,
        "-u",
        "-m",
        "httpdir",
        str(shared_dir),
        "-b",
        "127.0.0.1",
        "--qr",
        "none",
        "--color",
        "never",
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
            assert another.stdout.endswith("private.\n\n  httpdir stopped.\n")
            with urlopen(url, timeout=3) as page:
                assert b"httpdir" in page.read()
        finally:
            if server.poll() is None:
                server.terminate()
                server.wait(timeout=5)
