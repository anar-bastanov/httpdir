import io
import time
import unicodedata
import zipfile
from concurrent.futures import ThreadPoolExecutor

import pytest

from httpdir.app import create_app
from httpdir.config import CHUNK, Config, parse


class Browser:
    def __init__(self, app, host=False):
        self.client = app.test_client()
        self.session = app.extensions["httpdir"]
        self.url = self.session.share_path
        if host:
            assert self.client.get(self.session.host_path).status_code == 302
        else:
            assert self.post("connect", pin=self.session.cfg.pin).json == {
                "ok": True
            }

    def request(self, path, method="GET", **kwargs):
        headers = {"X-Httpdir": "1", **kwargs.pop("headers", {})}
        return self.client.open(
            self.url + path, method=method, headers=headers, **kwargs
        )

    def post(self, path, **data):
        return self.request(path, "POST", json=data)

    def start(self, name, size):
        return (
            "uploads/" + self.post("uploads", name=name, size=size).json["id"]
        )

    def put(self, key, data, offset=0):
        return self.request(key + "?offset=" + str(offset), "PUT", data=data)

    def zip(self, paths):
        result = self.post("archives", paths=paths)
        assert result.status_code == 200, result.data
        response = self.request(result.json["url"])
        assert response.status_code == 200
        with zipfile.ZipFile(io.BytesIO(response.data)) as z:
            assert len(z.namelist()) == len(set(z.namelist()))
            return {
                unicodedata.normalize("NFC", name): z.read(name)
                for name in z.namelist()
            }


@pytest.fixture()
def user(shared_dir):
    app = create_app(Config(shared_dir, shared_dir))
    app.testing = True
    yield Browser(app)
    app.extensions["httpdir"].sweep(True)


def test_root_zip_filtered_zip_and_range(user, shared_dir):
    (shared_dir / "x").mkdir()
    (shared_dir / "x/empty").mkdir()
    (shared_dir / "x/tést.txt").write_bytes(b"123456")
    (shared_dir / "note").write_bytes(b"ok")
    (shared_dir / ".hidden").write_bytes(b"private")
    (shared_dir / "noise").touch()
    tree = {"x/": b"", "x/empty/": b"", "x/tést.txt": b"123456", "note": b"ok"}
    assert user.zip(["x/tést.txt", "x", "note", "note"]) == tree
    assert user.zip(["x/empty", "x/tést.txt"]) == {
        "empty/": b"",
        "tést.txt": b"123456",
    }

    assert user.zip([""]) == {**tree, "noise": b""}

    url = "file?path=x/t%C3%A9st.txt"
    assert user.request(url, "HEAD").data == b""
    response = user.request(url, headers={"Range": "bytes=2-"})
    assert response.status_code == 206 and response.data == b"3456"
    assert user.request(url, headers={"Range": "bytes=50-"}).status_code == 416
    assert user.request(url + "&preview=1").data == b"123456"
    assert user.request("file?path=.hidden").status_code == 404
    assert user.request("status").json["history"][0]["name"] == "httpdir.zip"
    assert user.request(url).data == b"123456"
    assert user.request("status").json["history"][0]["name"] == "tést.txt"


def test_upload(user, shared_dir):
    key = user.start("new/big file", CHUNK + 1)
    assert user.put(key, b"a" * CHUNK).json["offset"] == CHUNK
    assert user.put(key, b"b", 1).status_code == 409
    assert user.request(key).json["offset"] == CHUNK

    assert user.zip([""]) == {}
    assert user.put(key, b"b", CHUNK).json["saved"] == "new/big file"
    assert (shared_dir / "new/big file").read_bytes() == b"a" * CHUNK + b"b"
    assert user.put(user.start("zero", 0), b"").status_code == 200

    key = user.start("cancel", 2)
    user.put(key, b"1")
    user.request(key, "DELETE")
    assert user.request(key).status_code == 404
    assert not list(shared_dir.glob(".httpdir-*"))


@pytest.mark.parametrize("existing", [False, True])
def test_unused_destination(shared_dir, existing):
    inbox = shared_dir / "Received"
    if existing:
        inbox.mkdir()
    user = Browser(create_app(parse([str(shared_dir)])))
    assert inbox.exists() == existing
    key = user.start("nested/file.txt", 2)
    assert user.put(key, b"x").status_code == 200
    assert inbox.exists() == existing
    assert user.request(key, "DELETE").status_code == 200
    assert inbox.exists() == existing
    user.start("another/file.txt", 2)
    user.session.sweep(shutdown=True)
    assert inbox.exists() == existing
    assert not list(shared_dir.rglob(".httpdir-*"))
    assert not (inbox / "another").exists()


def test_servers_share_new_destination(shared_dir):
    inbox = shared_dir / "new" / "inbox"
    a, b = (Browser(create_app(Config(shared_dir, inbox))) for _ in range(2))
    pending = a.start("partial/file", 1)
    key = b.start("saved/file", 1)
    assert not inbox.parent.exists()
    assert b.put(key, b"x").status_code == 200
    assert a.request(pending, "DELETE").status_code == 200
    a.session.sweep(shutdown=True)
    assert (inbox / "saved/file").read_bytes() == b"x"
    assert not (inbox / "partial").exists()


@pytest.mark.parametrize(
    "rel",
    [
        "../file",
        "/x",
        "a/../x",
        "a\\x",
        "C:abc",
        "file:stream",
        "nul",
        ".. ",
        "a//b",
        ".httpdir-part",
        "x\0x",
    ],
)
def test_invalid(user, rel):
    assert user.post("uploads", name=rel, size=1).status_code in (400, 404)
    assert user.post("archives", paths=[rel]).status_code in (400, 404)


def link_directory(link, target):
    try:
        link.symlink_to(target, target_is_directory=True)
    except OSError:
        if __import__("os").name != "nt":
            raise
        import _winapi

        _winapi.CreateJunction(str(target), str(link))


def test_links(user, shared_dir):
    (shared_dir / "real").mkdir()
    link_directory(shared_dir / "link", shared_dir / "real")
    assert user.post("uploads", name="link/x", size=1).status_code == 404
    assert user.request("list?path=link").status_code == 404

    assert user.zip([""]) == {"real/": b""}


def test_explicit_links_and_nested_links(shared_dir):
    source = shared_dir / "photos"
    inbox = shared_dir / "inbox"
    source.mkdir()
    inbox.mkdir()
    (source / "photo").write_bytes(b"ok")
    (inbox / "private").write_bytes(b"secret")
    link_directory(shared_dir / "alias", source)
    link_directory(source / "Received", inbox)

    alias = str(shared_dir / "alias")
    with pytest.raises(SystemExit):
        parse([alias])
    cfg = parse([alias, "-d", str(source / "Received"), "--hidden"])
    assert cfg.source == source and cfg.destination == inbox
    user = Browser(create_app(cfg))
    assert user.zip([""]) == {"photo": b"ok"}
    assert user.request("file?path=Received/private").status_code == 404
    assert user.post("archives", paths=["Received"]).status_code == 404
    assert user.put(user.start("incoming", 1), b"x").status_code == 200
    assert (inbox / "incoming").read_bytes() == b"x"


def test_replaced_share_root(shared_dir):
    source = shared_dir / "share"
    source.mkdir()
    user = Browser(create_app(parse([str(source)])))
    source.rmdir()
    link_directory(source, shared_dir)
    (shared_dir / "private").write_bytes(b"secret")

    assert user.request("list").status_code == 404
    assert user.request("file?path=private").status_code == 404
    assert user.post("archives", paths=[""]).status_code == 404
    assert user.post("uploads", name="file", size=1).status_code == 409


def test_file_symlink(shared_dir):
    source = shared_dir / "share"
    source.mkdir()
    original = shared_dir / "original.txt"
    original.write_bytes(b"original")
    link = source / "link.txt"
    try:
        link.symlink_to(original)
    except OSError as error:
        if getattr(error, "winerror", None) != 1314:
            raise
        pytest.skip("Creating file symlinks requires Windows privileges")

    flags = [str(source), "-d", str(source), "--collision", "overwrite"]
    user = Browser(create_app(parse(flags)))
    assert user.request("list").json == []
    assert user.request("file?path=link.txt&preview=1").status_code == 404
    assert user.zip([""]) == {}
    assert user.post("uploads", name="link.txt", size=1).status_code == 404

    explicit = Browser(create_app(parse([str(link), "--only-download"])))
    assert explicit.zip([""]) == {"original.txt": b"original"}


def test_single_file(shared_dir):
    file = shared_dir / "test"
    file.write_bytes(b"test")
    (shared_dir / "other").touch()
    user = Browser(create_app(parse([str(file), "--only-download"])))

    assert user.zip([""]) == {"test": b"test"}
    assert user.request("file?path=other").status_code == 404
    assert user.post("uploads", name="x", size=10).status_code == 403
    assert user.post("notes", text="x").status_code == 403


def test_browser_permissions(shared_dir, transfer_flags):
    (shared_dir / "sample.txt").write_text("hello")
    flags = [str(shared_dir), *transfer_flags]
    downloads = "--no-download" not in flags
    uploads = "--no-upload" not in flags
    text = "--no-text" not in flags
    if text:
        flags.extend(["--messages", str(shared_dir / "messages.json")])

    user = Browser(create_app(parse(flags)))
    status = user.request("status").json
    assert status["downloads"] == downloads
    assert status["uploads"] == uploads
    assert status["text"] == text

    expected = 200 if downloads else 403
    for url in (
        "list",
        "file?path=sample.txt",
        "file?path=sample.txt&preview=1",
    ):
        response = user.request(url)
        assert response.status_code == expected
        response.close()
    assert user.post("archives", paths=[""]).status_code == expected

    if uploads:
        assert user.put(user.start("new.txt", 1), b"x").status_code == 200
        assert (shared_dir / "Received/new.txt").read_bytes() == b"x"
    else:
        assert user.post("uploads", name="x", size=1).status_code == 403

    response = user.post("notes", text="message")
    assert response.status_code == (200 if text else 403)
    assert bool(user.request("status").json["notes"]) == text
    assert (shared_dir / "messages.json").exists() == text


def test_concurrent_collisions(shared_dir):
    app = create_app(Config(shared_dir, shared_dir))

    def upload(i):
        user = Browser(app)
        return user.put(user.start("name.txt", 1), bytes([i])).json["saved"]

    with ThreadPoolExecutor(5) as workers:
        files = list(workers.map(upload, range(10)))
    assert len(set(files)) == 10
    assert {p.read_bytes() for p in shared_dir.iterdir()} == {
        bytes([i]) for i in range(10)
    }

    for policy in ["reject", "overwrite"]:
        user = Browser(
            create_app(Config(shared_dir, shared_dir, collision=policy))
        )
        if policy == "reject":
            assert (
                user.post("uploads", name="name.txt", size=1).status_code
                == 409
            )
        else:
            assert (
                user.put(user.start("name.txt", 1), b"x").json["saved"]
                == "name.txt"
            )
            assert (shared_dir / "name.txt").read_bytes() == b"x"


def test_pin_window(shared_dir, monkeypatch):
    cfg = parse([str(shared_dir), "--pin", "0123", "--pin-limit", "2/2m"])
    app = create_app(cfg)
    host = Browser(app, host=True)
    clock = 1000
    monkeypatch.setattr(time, "monotonic", lambda: clock)

    def login(pin, ip="127.0.0.1"):
        return app.test_client().post(
            host.url + "connect",
            json={"pin": pin},
            headers={"X-Httpdir": "1"},
            environ_base={"REMOTE_ADDR": ip},
        )

    assert login("0000").status_code == 401
    clock += 20
    assert login("0000").status_code == 401
    assert login(None).json == {"pin": True}
    assert login("0123", "127.0.0.2").status_code == 200
    blocked = login("0123")
    assert blocked.status_code == 429
    assert blocked.headers["Retry-After"] == "100"
    clock += 99.5
    assert login("0123").headers["Retry-After"] == "1"
    clock += 0.5
    assert login("0123").status_code == 200
    assert not host.session.failures
    assert login("0000").status_code == 401
    clock += 120
    host.session.sweep()
    assert not host.session.failures


def test_only_status_polls_count_as_online(shared_dir):
    app = create_app(Config(shared_dir, shared_dir))
    host = Browser(app, host=True)
    guest = Browser(app)
    assert guest.post("notes", text="hi").status_code == 200
    status = host.request("status").json
    assert status["online"] == 1
    assert len(status["history"]) == 1
    recent = next(d for d in status["devices"] if not d["online"])
    assert guest.request("status").json["online"] == 2
    assert host.post("devices", id=recent["id"]).status_code == 200
    assert host.request("status").json["online"] == 1


def test_pin_devices_and_ownership(shared_dir):
    app = create_app(Config(shared_dir, shared_dir, pin="1234"))
    guest = Browser(app)
    other = Browser(app)
    host = Browser(app, host=True)
    assert other.request(guest.start("private", 1)).status_code == 404
    assert guest.post("devices", id="no").status_code == 403
    assert guest.request("status").json["devices"] == []

    fresh = app.test_client()
    assert fresh.get(guest.url + "list").status_code == 401
    assert fresh.post(guest.url + "connect", json={}).status_code == 403
    for i in range(6):
        assert fresh.post(
            guest.url + "connect",
            json={"pin": "0000"},
            headers={"X-Httpdir": "1"},
        ).status_code == (401 if i < 5 else 429)
    assert (
        host.post("devices", id=guest.request("status").json["id"]).status_code
        == 200
    )
    assert guest.request("status").status_code == 403
    assert host.post("devices", unblock="127.0.0.1").status_code == 200
    assert guest.request("status").status_code == 401
    guest.session.sweep(True)


def test_message_history(shared_dir):
    app = create_app(Config(shared_dir, shared_dir))
    author, other, host = Browser(app), Browser(app), Browser(app, host=True)
    author.post("notes", text="🌐")
    note = author.request("status").json["notes"][0]
    assert other.post("notes", remove=note["id"]).status_code == 403
    assert len(host.session.history) == 1

    for _ in range(2):
        assert host.post("notes", remove=note["id"]).status_code == 200
    history = author.request("status").json["history"]
    assert history == host.request("status").json["history"]
    assert other.request("status").json["history"] == []
    assert [entry["kind"] for entry in history] == ["Removed", "Text"]
    assert history[0]["device"] == "Host"
    assert all(entry["size"] == 1 for entry in history)
    assert "🌐" not in str(history)


def test_notes_persistence_and_exclusion(shared_dir):
    args = [
        str(shared_dir),
        "-d",
        str(shared_dir),
        "--messages",
        str(shared_dir / "state.json"),
        "--hidden",
    ]
    user = Browser(create_app(parse(args)))
    assert user.post("notes", text="<safe>🌐").status_code == 200
    host = Browser(create_app(parse(args)), True)
    note = host.request("status").json["notes"][0]
    assert note["text"] == "<safe>🌐"
    assert host.zip([""]) == {}
    assert host.post("uploads", name="state.json", size=1).status_code == 404
    assert host.post("notes", remove=note["id"]).status_code == 200
    assert host.request("status").json["notes"] == []


@pytest.mark.parametrize("change", ["create", "edit", "replace", "delete"])
def test_external_message_file_changes(shared_dir, change):
    path = shared_dir / "notes.json"
    app = create_app(Config(shared_dir, shared_dir, messages=path))
    user = Browser(app)
    if change != "create":
        assert user.post("notes", text="one").status_code == 200
        assert user.post("notes", text="two").status_code == 200
    before = user.request("status").json

    if change == "delete":
        path.unlink()
    elif change == "replace":
        replacement = shared_dir / "other"
        replacement.write_bytes(b"unrelated")
        replacement.replace(path)
    else:
        path.write_bytes(b"unrelated")

    assert user.post("notes", text="new").status_code == 409
    if before["notes"]:
        note = before["notes"][0]
        assert user.post("notes", remove=note["id"]).status_code == 409
    after = user.request("status").json
    assert after["notes"] == before["notes"]
    assert after["history"] == before["history"]
    if change == "delete":
        assert not path.exists()
    else:
        assert path.read_bytes() == b"unrelated"
    assert not list(shared_dir.glob(".httpdir-*"))


@pytest.mark.parametrize("old_name", ["servedrop", "pyshare"])
def test_previous_session_files(shared_dir, old_name):
    state = shared_dir / "messages.json"
    state.write_text(
        '{"format":"' + old_name + '-1","notes":[]}', encoding="utf8"
    )
    (shared_dir / f".{old_name}-partial").touch()
    user = Browser(
        create_app(
            parse(
                [
                    str(shared_dir),
                    "-d",
                    str(shared_dir),
                    "--messages",
                    str(state),
                    "--hidden",
                ]
            )
        )
    )
    assert user.post("notes", text="new message").status_code == 200
    assert "httpdir-1" in state.read_text(encoding="utf8")

    assert user.zip([""]) == {}


def test_limits_and_idle(shared_dir):
    cfg = parse(
        [str(shared_dir), "--max-size", "2KiB", "--timeout", "2m", "--once"]
    )
    assert cfg.max_size == 2048 and cfg.timeout == 120
    user = Browser(create_app(cfg))
    assert user.post("uploads", name="x", size=2049).status_code == 413
    user.session.last_active = time.monotonic() - 121
    user.request("status")
    user.request("list")
    assert user.session.sweep()
    user.put(user.start("x", 1), b"x")
    assert user.session.stop_at is not None


@pytest.mark.parametrize(
    ("relative_destination", "name", "visible"),
    [
        ("shared", "bundle/file.txt", "bundle/file.txt"),
        ("shared/Inbox", "bundle/file.txt", "Inbox/bundle/file.txt"),
        (".", "shared/bundle/file.txt", "bundle/file.txt"),
        ("elsewhere", "bundle/file.txt", None),
    ],
)
def test_destination_layouts(shared_dir, relative_destination, name, visible):
    source = shared_dir / "shared"
    source.mkdir()
    dest = shared_dir / relative_destination
    app = create_app(parse([str(source), "-d", str(dest), "--hidden"]))
    browser = Browser(app)
    key = browser.start(name, 6)
    browser.put(key, b"abc")
    partial = browser.zip([""])
    assert not any(".httpdir-" in p or p.endswith(".txt") for p in partial)
    assert browser.put(key, b"def", 3).json["saved"] == name
    assert (dest / name).read_bytes() == b"abcdef"
    files = {k: v for k, v in browser.zip([""]).items() if not k.endswith("/")}
    assert files == ({visible: b"abcdef"} if visible else {})


def test_cross_folder_selection_and_private_files(shared_dir):
    for sub in ("alpha", "beta", "gamma"):
        (shared_dir / sub).mkdir()
        (shared_dir / sub / "same.txt").write_bytes(sub.encode())
    key, cert = shared_dir / "key.pem", shared_dir / "cert.pem"
    for path in (key, cert):
        path.write_bytes(b"test fixture")
    user = Browser(
        create_app(
            parse(
                [
                    str(shared_dir),
                    "--key",
                    str(key),
                    "--cert",
                    str(cert),
                    "--hidden",
                ]
            )
        )
    )
    assert user.zip(["beta/same.txt", "alpha/same.txt"]) == {
        "alpha/same.txt": b"alpha",
        "beta/same.txt": b"beta",
    }
    assert user.request("file?path=key.pem").status_code == 404
    assert not any(p.endswith(".pem") for p in user.zip([""]))


def test_archive_tickets_are_private_and_single_use(shared_dir):
    app = create_app(Config(shared_dir, shared_dir))
    first, second = Browser(app), Browser(app)
    url = first.post("archives", paths=[""]).json["url"]
    assert second.request(url).status_code == 404
    assert first.request(url, "HEAD").status_code == 200
    assert first.request(url).data.startswith(b"PK")
    assert first.request(url).status_code == 404
