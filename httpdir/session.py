import json
import os
import tempfile
import threading
import time
from collections import deque
from contextlib import contextmanager
from dataclasses import dataclass, field
from pathlib import Path
from secrets import compare_digest, token_urlsafe

from werkzeug.exceptions import Conflict, TooManyRequests, abort

from .config import CHUNK
from .storage import TEMP, Storage

ONLINE_WINDOW = 20


def token():
    return token_urlsafe(20)


def now():
    return int(time.time() * 1000)


@dataclass
class Device:
    ip: str
    name: str
    host: bool = False
    id: str = field(default_factory=token)
    seen: float = field(default_factory=time.monotonic)
    last_poll: float | None = None

    def online(self, cutoff):
        return self.last_poll is not None and self.last_poll > cutoff


@dataclass
class Upload:
    path: Path
    identity: os.stat_result
    name: str
    size: int
    owner: str
    offset: int = 0
    saved: str | None = None
    touched: float = field(default_factory=time.monotonic)
    lock: threading.Lock = field(default_factory=threading.Lock)

    def matches(self, size):
        """Allow an unacknowledged tail left by a failed final write."""
        try:
            info = self.path.lstat()
        except (FileNotFoundError, NotADirectoryError):
            return False

        return (
            os.path.samestat(info, self.identity)
            and size <= info.st_size <= self.size
        )

    def write(self, chunk):
        try:
            with self.path.open("r+b") as file:
                info = os.fstat(file.fileno())
                if (
                    not os.path.samestat(info, self.identity)
                    or info.st_size < self.offset
                ):
                    return False

                file.seek(self.offset)
                file.write(chunk)
                file.truncate()
        except (FileNotFoundError, NotADirectoryError):
            return False

        return True

    def discard(self):
        if self.saved is not None:
            return

        try:
            if os.path.samestat(self.path.lstat(), self.identity):
                self.path.unlink()
        except (FileNotFoundError, NotADirectoryError):
            pass


def valid_message(text):
    if (
        not isinstance(text, str)
        or not 1 <= len(text) <= 65536
        or not text.strip()
    ):
        return False
    try:
        text.encode("utf-8")
    except UnicodeEncodeError:
        return False
    return True


def message_revision(path):
    if not path:
        return None
    try:
        info = path.lstat()
    except FileNotFoundError:
        return None
    return info.st_dev, info.st_ino, info.st_mtime_ns, info.st_size


def read_notes(path):
    if not path or not path.exists():
        return []

    doc = json.loads(path.read_text(encoding="utf-8"))
    if (
        not isinstance(doc, dict)
        or doc.get("format") not in ("httpdir-1", "servedrop-1", "pyshare-1")
        or not isinstance(doc.get("notes"), list)
    ):
        raise ValueError(
            "Choose a new file or an existing httpdir message store."
        )

    for note in doc["notes"]:
        if (
            not isinstance(note, dict)
            or not isinstance(note.get("time"), int)
            or not valid_message(note.get("text"))
            or any(
                not isinstance(note.get(k), str)
                for k in ("id", "owner", "name")
            )
        ):
            raise ValueError("Invalid message in httpdir message store.")
    return doc["notes"][:100]


class Session:
    """Own the devices, transfers and messages for one running server."""

    def __init__(self, cfg):
        self.cfg = cfg
        self.share = token()
        self.admin = token()
        self.share_path = f"/s:{self.share}/"
        self.host_path = f"/h:{self.admin}"
        self.urls = []
        self.networks = {}
        self.storage = Storage(cfg)
        self.lock = threading.RLock()

        self.devices = {}
        self.blocked = set()
        self.failures = {}
        self.uploads = {}

        self.tickets = {}
        self.history = deque(maxlen=100)

        self.notes_revision = message_revision(cfg.messages)
        self.notes = read_notes(cfg.messages)
        self.notes_version = token()

        self.last_active = time.monotonic()
        self.stop_at = None
        self.busy = 0
        self.streaming = 0

    def verify_pin(self, ip, pin):
        """Count wrong PINs in a rolling window for each client address."""
        limit, window = self.cfg.pin_limit
        with self.lock:
            current = time.monotonic()
            recent = self.failures.setdefault(ip, deque())
            while recent and current - recent[0] >= window:
                recent.popleft()
            if len(recent) >= limit:
                wait = window - int(current - recent[0])
                unit = "second" if wait == 1 else "seconds"
                raise TooManyRequests(
                    f"Too many wrong PINs. Try again in {wait} {unit}.",
                    retry_after=wait,
                )
            if (
                not isinstance(pin, str)
                or not pin.isascii()
                or not compare_digest(self.cfg.pin, pin)
            ):
                recent.append(current)
                abort(401, "Incorrect PIN.")
            del self.failures[ip]

    def online_count(self):
        cutoff = time.monotonic() - ONLINE_WINDOW
        with self.lock:
            return sum(d.online(cutoff) for d in self.devices.values())

    def recent_devices(self):
        cutoff = time.monotonic() - ONLINE_WINDOW
        with self.lock:
            return [
                {
                    "name": d.name,
                    "ip": d.ip,
                    "id": d.id,
                    "host": d.host,
                    "online": d.online(cutoff),
                }
                for d in self.devices.values()
                if d.seen > cutoff
            ]

    def check_transfer(self):
        if self.cfg.once and (self.streaming or self.stop_at is not None):
            abort(409, "A transfer already claimed this one-transfer session.")

    def touch(self):
        self.last_active = time.monotonic()

    def record(self, device, kind, name, size, owner=None):
        with self.lock:
            self.touch()
            self.history.appendleft(
                {
                    "device": device.name,
                    "owner": owner if owner is not None else device.id,
                    "kind": kind,
                    "name": name,
                    "size": size,
                    "time": now(),
                }
            )

    def done(self, device, kind, name, size):
        with self.lock:
            self.record(device, kind, name, size)
            if self.cfg.once and self.stop_at is None:
                self.stop_at = time.monotonic() + 1.5

    def send_text(self, device, text):
        with self.lock:
            self.check_transfer()
            if not valid_message(text):
                abort(
                    400, "Enter between 1 and 65,536 valid UTF-8 characters."
                )

            note = {
                "id": token(),
                "owner": device.id,
                "name": device.name,
                "time": now(),
                "text": text,
            }
            self.update_notes([note, *self.notes[:99]])
            self.done(device, "Text", "Message", len(text))

    def update_notes(self, notes):
        path = self.cfg.messages
        if path:
            path.parent.mkdir(parents=True, exist_ok=True)
            tmp = None
            try:
                with tempfile.NamedTemporaryFile(
                    "w",
                    encoding="utf8",
                    dir=path.parent,
                    prefix=TEMP,
                    delete=False,
                ) as f:
                    tmp = Path(f.name)
                    json.dump({"format": "httpdir-1", "notes": notes}, f)
                revision = message_revision(tmp)
                if message_revision(path) != self.notes_revision:
                    abort(409, "Message file changed. Restart the server.")
                os.replace(tmp, path)
                self.notes_revision = revision
            finally:
                if tmp:
                    tmp.unlink(missing_ok=True)

        self.notes = notes
        self.notes_version = token()

    def begin(self, device, name, size):
        if not self.cfg.uploads:
            abort(403)
        if type(size) is not int or not 0 <= size < 2**53:
            abort(400)
        if self.cfg.max_size and size > self.cfg.max_size:
            abort(413, "File exceeds the upload limit.")

        with self.lock:
            self.check_transfer()
            if sum(u.saved is None for u in self.uploads.values()) >= 128:
                abort(429, "Too many incomplete uploads.")

            dest = self.storage.target(name)
            if self.cfg.collision == "reject" and dest.exists():
                abort(409, "A file with this name already exists.")

            key = token()
            path, identity = self.storage.temporary(dest)
            self.uploads[key] = Upload(path, identity, name, size, device.id)
            return key

    def receive(self, device, name, size, stream):
        """A single PUT has no resume token, so discard unfinished uploads."""
        with self.lock:
            key = self.begin(device, name, size)
            self.busy += 1
        try:
            if not size:
                return self.append(device, key, 0, b"")
            offset = 0
            while True:
                chunk = stream.read(min(CHUNK, size - offset))
                if not chunk and offset < size:
                    abort(400, "Incomplete upload.")
                result = self.append(device, key, offset, chunk)
                if result["saved"]:
                    return result
                offset = result["offset"]
        finally:
            with self.lock:
                self.busy -= 1
                self.touch()
                item = self.uploads.get(key)
                if item:
                    item.discard()
                    del self.uploads[key]

    @contextmanager
    def _upload(self, device, key):
        """Check for cancellation again after waiting for a chunk writer."""
        with self.lock:
            item = self.uploads.get(key)
            if not item or item.owner != device.id:
                abort(404, "Upload expired. Restart the transfer.")

        with item.lock:
            with self.lock:
                if self.uploads.get(key) is not item:
                    abort(404, "Upload expired. Restart the transfer.")
            yield item

    def _lost(self, key, item):
        with self.lock:
            item.discard()
            del self.uploads[key]
        abort(410, "The partial file was lost. Restart the upload.")

    def progress(self, device, key):
        with self._upload(device, key) as item:
            if item.saved is None and not item.matches(item.offset):
                self._lost(key, item)
            return {"offset": item.offset, "saved": item.saved}

    def append(self, device, key, offset, chunk):
        """Acknowledge the final chunk only after the file is published."""
        with self._upload(device, key) as item:
            if (
                item.saved
                or offset != item.offset
                or offset + len(chunk) > item.size
            ):
                abort(409, "Upload offset changed. Resume to retry.")
            if len(chunk) > CHUNK or (not chunk and item.size):
                abort(400)

            if not item.write(chunk):
                self._lost(key, item)

            item.touched = time.monotonic()
            if offset + len(chunk) == item.size:
                self._finish_upload(device, key, item)

            item.offset += len(chunk)
            return {"offset": item.offset, "saved": item.saved}

    def _finish_upload(self, device, key, item):
        with self.lock:
            self.check_transfer()
            if not device.host and device.ip in self.blocked:
                abort(403)
            if not item.matches(item.size):
                self._lost(key, item)

            try:
                dest = self.storage.publish(item.path, item.name)
            except Conflict:
                item.discard()
                del self.uploads[key]
                raise
            except (FileNotFoundError, NotADirectoryError):
                if not item.matches(item.size):
                    self._lost(key, item)
                raise

            item.saved = dest.relative_to(self.cfg.destination).as_posix()
            self.done(device, "Upload", item.saved, item.size)

    def cancel(self, device, key):
        with self._upload(device, key) as item, self.lock:
            if item.saved:
                abort(409, "Upload already completed.")
            item.discard()
            self.uploads.pop(key, None)
            return item.name

    def sweep(self, shutdown=False):
        """Expire idle transfers and report whether the server should stop."""
        with self.lock:
            current = time.monotonic()
            for key, item in list(self.uploads.items()):
                expired = current - item.touched > (
                    120 if item.saved else 3600
                )
                if (shutdown or expired) and item.lock.acquire(blocking=False):
                    try:
                        item.discard()
                        del self.uploads[key]
                    except OSError:
                        pass
                    finally:
                        item.lock.release()

            self.tickets = {
                k: v for k, v in self.tickets.items() if v[0] > current
            }
            for ip, failed in list(self.failures.items()):
                if current - failed[-1] >= self.cfg.pin_limit[1]:
                    del self.failures[ip]

            return (self.stop_at is not None and current >= self.stop_at) or (
                self.cfg.timeout
                and not self.busy
                and not self.streaming
                and current - self.last_active >= self.cfg.timeout
            )
