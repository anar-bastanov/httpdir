import os
import re
import stat
import sys
import tempfile
import time
from pathlib import Path
from zipfile import ZIP_DEFLATED, ZipFile, ZipInfo

from werkzeug.exceptions import BadRequest, NotFound, abort

from .config import existing_ancestor

BLOCK = 256 * 1024
TEMP = ".httpdir-"
RESERVED = re.compile(
    r"(?:con|prn|aux|nul|conin\$|conout\$|(?:com|lpt)[0-9¹²³])", re.IGNORECASE
)


def parts(value, *, writing=False):
    if not isinstance(value, str) or not value or len(value) > 4096:
        abort(400, "Invalid path.")

    result = value.split("/")
    if len(result) > 128:
        abort(400, "Path is too deep.")

    for name in result:
        if (
            not name
            or name in (".", "..")
            or "\\" in name
            or ":" in name
            or name.casefold().startswith((TEMP, ".servedrop-", ".pyshare-"))
            or any(ord(c) < 32 or 0xD800 <= ord(c) <= 0xDFFF for c in name)
        ):
            abort(400, "Invalid path or reserved file name.")

        if (writing or os.name == "nt") and (
            name.endswith((" ", "."))
            or RESERVED.fullmatch(name.partition(".")[0].rstrip())
            or any(c in '<>"|?*' for c in name)
        ):
            abort(400, "Choose a portable file name.")
    return result


def regular(info):
    return (stat.S_ISREG(info.st_mode) or stat.S_ISDIR(info.st_mode)) and not (
        getattr(info, "st_file_attributes", 0)
        & stat.FILE_ATTRIBUTE_REPARSE_POINT
    )


def candidate_paths(dest):
    """Leave room for the counter without splitting a Unicode character."""
    yield dest
    if os.name == "nt":
        encoding, limit = "utf-16-le", 255 * 2
    else:
        encoding = sys.getfilesystemencoding()
        limit = os.pathconf(dest.parent, "PC_NAME_MAX")
        if limit < 0:
            limit = sys.maxsize

    stem, suffix = dest.stem, dest.suffix
    for n in range(1, 10000):
        counter = f" ({n})"
        if len((stem[:1] + counter + suffix).encode(encoding)) > limit:
            stem, suffix = dest.name, ""
        while stem and len((stem + counter + suffix).encode(encoding)) > limit:
            stem = stem[:-1]
        yield dest.with_name(stem + counter + suffix)


class Storage:
    """Resolve client paths relative to the shared or receiving directory."""

    def __init__(self, cfg):
        self.cfg = cfg
        self.single = cfg.source.is_file()
        self.root = cfg.source.parent if self.single else cfg.source

    def check(self, path, *, writing=False):
        if path in self.cfg.protected:
            raise NotFound()

        try:
            info = path.lstat()
        except FileNotFoundError:
            if writing:
                return None
            raise NotFound() from None

        if not regular(info):
            raise NotFound()
        if os.name == "nt" and path.resolve() != path:
            raise NotFound()

        flags = getattr(info, "st_file_attributes", 0)
        if not self.cfg.hidden and (
            path.name.startswith(".")
            or flags
            & (stat.FILE_ATTRIBUTE_HIDDEN | stat.FILE_ATTRIBUTE_SYSTEM)
        ):
            raise NotFound("Hidden paths are disabled.")
        return info

    def lookup(self, rel):
        path = self.root
        try:
            if path.resolve(strict=True) != path:
                raise NotFound()
        except (OSError, RuntimeError):
            raise NotFound() from None

        if rel == "":
            info = path.stat()
            if not stat.S_ISDIR(info.st_mode):
                raise NotFound()
            return path, info

        names = parts(rel)
        if self.single and names != [self.cfg.source.name]:
            raise NotFound()

        for name in names:
            path /= name
            info = self.check(path)
        if self.single and not stat.S_ISREG(info.st_mode):
            raise NotFound()
        return path, info

    def children(self, folder):
        paths = [self.cfg.source] if self.single else folder.iterdir()
        for path in paths:
            try:
                parts(path.name)
                info = self.check(path)
                if self.single and not stat.S_ISREG(info.st_mode):
                    continue
            except (OSError, NotFound, BadRequest):
                continue
            yield path, info

    def listing(self, rel):
        folder, info = self.lookup(rel)
        if not stat.S_ISDIR(info.st_mode):
            raise NotFound()
        return self.directory_entries(folder)

    def directory_entries(self, folder):
        return [
            {
                "name": p.name,
                "folder": stat.S_ISDIR(s.st_mode),
                "size": s.st_size,
                "modified": int(s.st_mtime * 1000),
            }
            for p, s in self.children(folder)
        ]

    def selection(self, paths):
        """Exclude selections already covered by a parent directory."""
        if not self.cfg.downloads:
            abort(403)
        if not isinstance(paths, list) or not 1 <= len(paths) <= 10000:
            abort(400, "Select files or folders.")

        chosen = set()
        for rel in paths:
            if self.single and rel == "":
                rel = self.cfg.source.name
            path, _ = self.lookup(rel)
            chosen.add(path)

        roots = sorted(
            p
            for p in chosen
            if not any(parent in chosen for parent in p.parents)
        )
        base = Path(os.path.commonpath([p.parent for p in roots]))
        if self.root in roots:
            base = self.root
        return base, roots

    def entries(self, base, roots):
        pending = roots[::-1]
        while pending:
            path = pending.pop()
            rel = (
                path.relative_to(self.root).as_posix()
                if path != self.root
                else ""
            )
            _, info = self.lookup(rel)
            folder = stat.S_ISDIR(info.st_mode)
            if path != base:
                yield path, path.relative_to(base).as_posix(), folder
            if folder:
                pending.extend(p for p, _ in self.children(path))

    def archive(self, paths):
        base, roots = self.selection(paths)
        return stream_zip(self.entries(base, roots))

    def target(self, name, *, create=False):
        names = parts(name, writing=True)
        path = self.cfg.destination
        if path.resolve() != path or not existing_ancestor(path).is_dir():
            abort(409, "The upload directory has changed.")
        if create:
            path.mkdir(parents=True, exist_ok=True)

        for index, segment in enumerate(names):
            if not self.cfg.hidden and segment.startswith("."):
                abort(400, "Hidden uploads are disabled.")
            path /= segment
            info = self.check(path, writing=True)
            if index < len(names) - 1:
                if info is None and create:
                    path.mkdir(exist_ok=True)
                    info = self.check(path)
                if info and not stat.S_ISDIR(info.st_mode):
                    abort(409, "A file blocks this directory.")
        return path

    def temporary(self, target):
        """Stage on the target filesystem without creating empty folders."""
        folder = existing_ancestor(target.parent)
        with tempfile.NamedTemporaryFile(
            prefix=TEMP, dir=folder, delete=False
        ) as f:
            return Path(f.name), os.fstat(f.fileno())

    def publish(self, temp, name):
        """Claim the final name atomically, even across server processes."""
        dest = self.target(name, create=True)
        if self.cfg.collision == "overwrite":
            return self._replace(temp, dest)

        for candidate in candidate_paths(dest):
            if candidate in self.cfg.protected:
                continue

            try:
                if os.name == "nt":
                    temp.rename(candidate)
                else:
                    os.link(temp, candidate)
                    temp.unlink()
                return candidate
            except FileExistsError:
                if self.cfg.collision == "reject":
                    abort(409, "A file with this name already exists.")
        abort(409, "Too many duplicate names.")

    @staticmethod
    def _replace(temp, dest):
        """Retry transient Windows sharing errors from concurrent renames."""
        if dest.is_dir():
            abort(409, "A directory already has that name.")

        for delay in (0.005, 0.02, 0.05):
            try:
                return temp.replace(dest)
            except PermissionError as error:
                if getattr(error, "winerror", None) not in (5, 32, 33):
                    raise
                time.sleep(delay)

        return temp.replace(dest)


class Sink:
    """Buffer ZIP output until the next chunk can be sent to the client."""

    def __init__(self):
        self.data = bytearray()

    def write(self, chunk):
        self.data.extend(chunk)
        return len(chunk)

    def flush(self):
        pass

    def drain(self):
        if self.data:
            data = bytes(self.data)
            self.data.clear()
            yield data


def file_chunks(chunks, size):
    """Stop at the original file size and fail on premature EOF."""
    if not size:
        return
    for chunk in chunks:
        if len(chunk) >= size:
            yield chunk[:size]
            return
        yield chunk
        size -= len(chunk)
    raise OSError("File was truncated during download.")


def stream_zip(entries):
    sink = Sink()
    with ZipFile(
        sink,
        "w",
        compression=ZIP_DEFLATED,
        compresslevel=1,
        strict_timestamps=False,
    ) as archive:
        for path, name, folder in entries:
            if folder:
                archive.writestr(name + "/", b"")
                yield from sink.drain()
                continue

            info = ZipInfo.from_file(path, name, strict_timestamps=False)
            info.compress_type = ZIP_DEFLATED
            with (
                path.open("rb") as source,
                archive.open(info, "w") as dest,
            ):
                chunks = iter(lambda: source.read(BLOCK), b"")
                for chunk in file_chunks(chunks, info.file_size):
                    dest.write(chunk)
                    yield from sink.drain()
            yield from sink.drain()
    yield from sink.drain()
