import io
import logging
import stat
import time
from functools import lru_cache
from importlib.resources import files
from urllib.parse import quote

import segno
from flask import (
    Flask,
    Response,
    abort,
    g,
    jsonify,
    redirect,
    request,
    send_file,
)
from werkzeug.exceptions import HTTPException
from werkzeug.wsgi import ClosingIterator

from . import __version__
from .config import CHUNK, MIB
from .session import Device, Session, token
from .storage import file_chunks

log = logging.getLogger("httpdir")


def label(path):
    return repr(path if len(path) <= 200 else path[:99] + "…" + path[-99:])


class ShareApp(Flask):
    def log_exception(self, exc_info):
        """Keep the session token in the request URL out of Flask's log."""
        log.error("Unhandled %s in %s", exc_info[0].__name__, request.endpoint)


@lru_cache
def asset(name):
    return files("httpdir").joinpath("web", name).read_bytes()


PREVIEWS = {
    "jpg": "image/jpeg",
    "jpeg": "image/jpeg",
    "png": "image/png",
    "gif": "image/gif",
    "webp": "image/webp",
    "avif": "image/avif",
    "bmp": "image/bmp",
    "mp4": "video/mp4",
    "webm": "video/webm",
    "mov": "video/quicktime",
    "mp3": "audio/mpeg",
    "wav": "audio/wav",
    "ogg": "audio/ogg",
    "m4a": "audio/mp4",
    "flac": "audio/flac",
    "pdf": "application/pdf",
}
for ext in [
    "txt",
    "log",
    "md",
    "csv",
    "tsv",
    "json",
    "py",
    "js",
    "css",
    "html",
    "xml",
    "yaml",
    "yml",
    "toml",
    "ini",
    "sh",
    "rs",
    "go",
    "c",
    "h",
    "cpp",
    "java",
    "ts",
]:
    PREVIEWS[ext] = "text/plain"


def body():
    data = request.get_json()
    if not isinstance(data, dict):
        abort(400)
    return data


def device_name():
    agent = request.user_agent.string.lower()
    return next(
        (
            name
            for name in (
                "iPhone",
                "iPad",
                "Android",
                "Windows",
                "Macintosh",
                "Linux",
            )
            if name.lower() in agent
        ),
        "Browser",
    )


def create_app(cfg):
    """Create a browser session with separate host and guest URLs."""
    app = ShareApp(__name__, static_folder=None)
    app.config["MAX_CONTENT_LENGTH"] = CHUNK
    state = Session(cfg)
    app.extensions["httpdir"] = state

    store = state.storage
    prefix = state.share_path
    cookie = "ps_" + state.share

    @app.errorhandler(HTTPException)
    def http_error(e):
        response = e.get_response()
        response.data = app.json.dumps({"error": e.description})
        response.content_type = "application/json"
        if e.code == 401 and request.endpoint == "direct":
            response.headers["WWW-Authenticate"] = 'Basic realm="httpdir"'
        return response

    @app.errorhandler(OSError)
    def io_error(e):
        if isinstance(e, (FileNotFoundError, NotADirectoryError)):
            return jsonify(error="Path no longer exists."), 404
        if isinstance(e, PermissionError):
            return jsonify(error="Permission denied or file in use."), 403
        return jsonify(
            error="File operation failed. Check disk space and file names."
        ), 507

    @app.before_request
    def authorize():
        is_direct = request.endpoint == "direct"
        if request.method in ("GET", "HEAD") and request.path == prefix[:-1]:
            return redirect(prefix, code=308)
        if not request.endpoint or (is_direct and ":" in request.path):
            if request.method in ("GET", "HEAD"):
                if request.path.startswith(prefix):
                    message = (
                        "Open the Share link in a browser. Appending a "
                        "filename to it does not create a download link."
                    )
                    g.activity = "Unknown path under Share link"
                else:
                    message = (
                        "This link is invalid or expired. Scan the current "
                        "QR code or open the Share link from the terminal."
                    )
                if request.accept_mimetypes.best == "text/html":
                    return Response(message, status=404, mimetype="text/plain")
                abort(404, message)
            abort(404)

        if request.method not in ("HEAD", "GET", "OPTIONS"):
            if not is_direct and request.headers.get("X-Httpdir") != "1":
                abort(403)
            if request.headers.get("Origin") not in (
                None,
                request.host_url.rstrip("/"),
            ):
                abort(403)

        if request.endpoint == "host":
            return

        with state.lock:
            if is_direct:
                g.device = Device(request.remote_addr, "Direct")
            else:
                g.device = state.devices.get(request.cookies.get(cookie))
            if request.remote_addr in state.blocked and not (
                g.device and g.device.host
            ):
                abort(403, "Access revoked by host.")

            if request.endpoint in ("index", "style", "script", "connect"):
                return
            if is_direct and cfg.pin:
                auth = request.authorization
                if not auth or auth.type != "basic":
                    abort(401, "Supply the PIN as the HTTP Basic password.")
                state.verify_pin(request.remote_addr, auth.password)
            if not g.device:
                abort(401, "Connect first.")
            if state.stop_at and request.endpoint not in ("status", "listing"):
                abort(410, "This one-transfer session is finished.")

            g.device.seen = time.monotonic()
            if request.endpoint not in ("status", "listing"):
                state.touch()

    @app.after_request
    def secure(response):
        response.headers.update(
            {
                "Cache-Control": "private, no-store",
                "Referrer-Policy": "no-referrer",
                "X-Content-Type-Options": "nosniff",
                "Cross-Origin-Resource-Policy": "same-origin",
                "Content-Security-Policy": (
                    "default-src 'self'; img-src 'self' data:; "
                    "object-src 'none'; base-uri 'none'; "
                    "frame-ancestors 'self'; form-action 'self'"
                ),
            }
        )
        return response

    @app.after_request
    def log_request(response):
        action = g.get("activity")
        level = logging.INFO if action else logging.DEBUG
        if response.status_code >= 400:
            level = logging.ERROR
        log.log(
            level,
            "%s  %d %s  %s",
            request.remote_addr,
            response.status_code,
            request.method,
            action or request.endpoint or "unknown route",
        )
        return response

    def register(response, host=False):
        key = token()
        name = "Host" if host else device_name()
        g.activity = f"Connected ({name})"
        with state.lock:
            state.devices[key] = Device(request.remote_addr, name, host)
            state.touch()

        response.set_cookie(
            cookie,
            key,
            path=prefix,
            httponly=True,
            secure=cfg.https,
            samesite="Strict",
        )
        return response

    @app.get(state.host_path)
    def host():
        return register(redirect(prefix), True)

    @app.get(prefix)
    def index():
        return Response(asset("index.html"), mimetype="text/html")

    @app.get(prefix + "app.css")
    def style():
        return Response(asset("app.css"), mimetype="text/css")

    @app.get(prefix + "app.js")
    def script():
        return Response(asset("app.js"), mimetype="text/javascript")

    @app.get(prefix + "qr")
    def qr():
        if not g.device.host:
            abort(403)

        try:
            index = int(request.args.get("index", "0"))
        except ValueError:
            abort(400)
        if not 0 <= index < len(state.urls):
            abort(400)

        buffer = io.BytesIO()
        segno.make_qr(state.urls[index], error="m").save(
            buffer, kind="png", scale=8
        )
        return Response(buffer.getvalue(), mimetype="image/png")

    @app.post(prefix + "connect")
    def connect():
        pin = body().get("pin")
        if g.device:
            return {"ok": True}

        if cfg.pin:
            if pin is None:
                return {"pin": True}
            state.verify_pin(request.remote_addr, pin)

        return register(jsonify(ok=True))

    @app.get(prefix + "status")
    def status():
        user = g.device
        with state.lock:
            user.last_poll = user.seen
            devices = []
            incoming = []
            if user.host:
                devices = state.recent_devices()
                incoming = [
                    {"name": u.name, "size": u.size, "offset": u.offset}
                    for u in state.uploads.values()
                    if not u.saved and u.owner != user.id
                ]

            notes = None
            if request.args.get("notes") != state.notes_version:
                notes = state.notes if cfg.text else []

            return jsonify(
                version=__version__,
                uploads=cfg.uploads,
                downloads=cfg.downloads,
                text=cfg.text,
                persistent=bool(cfg.messages),
                chunk=CHUNK,
                limit=cfg.max_size,
                once=cfg.once,
                authless=cfg.authless,
                host=user.host,
                links=state.urls if user.host else [],
                networks=state.networks if user.host else {},
                incoming=incoming,
                id=user.id,
                name=user.name,
                online=(
                    sum(d["online"] for d in devices)
                    if user.host
                    else state.online_count()
                ),
                previews=PREVIEWS,
                devices=devices,
                blocked=sorted(state.blocked) if user.host else [],
                history=[
                    x
                    for x in state.history
                    if user.host or x["owner"] == user.id
                ],
                notesVersion=state.notes_version,
                notes=notes,
            )

    @app.post(prefix + "devices")
    def devices():
        if not g.device.host:
            abort(403)

        data = body()
        with state.lock:
            if isinstance(data.get("unblock"), str):
                state.blocked.discard(data["unblock"])
                g.activity = "Unblock " + label(data["unblock"])
            else:
                target = next(
                    (
                        d
                        for d in state.devices.values()
                        if d.id == data.get("id")
                    ),
                    None,
                )
                if not target or target.host:
                    abort(400)

                state.blocked.add(target.ip)
                g.activity = "Block " + target.ip
                state.devices = {
                    k: d
                    for k, d in state.devices.items()
                    if d.host or d.ip != target.ip
                }
        return {"ok": True}

    def send_text(text):
        state.send_text(g.device, text)
        g.activity = f"Send text ({len(text)} characters)"

    @app.post(prefix + "notes")
    def notes():
        if not cfg.text:
            abort(403)

        data = body()
        with state.lock:
            if "remove" in data:
                for index, note in enumerate(state.notes):
                    if note["id"] != data["remove"]:
                        continue
                    if not g.device.host and note["owner"] != g.device.id:
                        abort(403)
                    remaining = state.notes.copy()
                    remaining.pop(index)
                    state.update_notes(remaining)
                    state.record(
                        g.device,
                        "Removed",
                        "Message",
                        len(note["text"]),
                        owner=note["owner"],
                    )
                    g.activity = "Remove message"
                    break
            else:
                send_text(data.get("text"))
        return {"ok": True}

    @app.get(prefix + "list")
    def listing():
        if not cfg.downloads:
            abort(403)
        if request.args.get("user"):
            state.touch()
            g.activity = "List " + label(request.args.get("path") or "/")
        return jsonify(store.listing(request.args.get("path", "")))

    def tracked(response, name, complete=True):
        if request.method == "HEAD" or response.status_code not in (200, 206):
            return response

        device = g.device
        source = response.response
        with state.lock:
            try:
                state.check_transfer()
            except HTTPException:
                response.close()
                raise
            state.streaming += 1

        released = False

        @response.call_on_close
        def release():
            nonlocal released
            if released:
                return
            released = True
            with state.lock:
                state.streaming -= 1
                state.touch()
            if hasattr(source, "close"):
                source.close()

        def generate():
            size = 0
            try:
                for chunk in source:
                    size += len(chunk)
                    yield chunk
                if complete and response.content_length in (None, size):
                    state.done(device, "Download", name, size)
            finally:
                release()

        response.direct_passthrough = False
        response.response = generate()
        return response

    @app.get(prefix + "file")
    def download():
        if not cfg.downloads:
            abort(403)

        relative = request.args.get("path")
        preview = request.args.get("preview")
        path, info = store.lookup(relative)
        return serve_file(path, info, preview)

    def serve_file(path, info, preview=False):
        if not stat.S_ISREG(info.st_mode):
            abort(404)

        action = "Preview" if preview else "Download"
        if request.endpoint == "direct":
            action = "Direct download"
        name = path.relative_to(store.root).as_posix()
        g.activity = f"{action} {label(name)}"

        mime = (
            PREVIEWS.get(path.suffix.lower()[1:])
            if preview
            else "application/octet-stream"
        )
        if not mime:
            abort(415)

        if mime == "text/plain" and info.st_size > MIB:
            with path.open("rb") as f:
                return Response(
                    f.read(MIB) + b"\n[Preview truncated]", mimetype=mime
                )

        response = send_file(
            path, mimetype=mime, as_attachment=not preview, conditional=True
        )
        if response.status_code in (200, 206):
            source = response.response
            response.response = ClosingIterator(
                file_chunks(source, response.content_length),
                getattr(source, "close", None),
            )
        if preview:
            return response
        complete = (
            response.status_code != 206
            or response.content_length == response.content_range.length
        )
        return tracked(response, path.name, complete)

    @app.post(prefix + "archives")
    def archives():
        paths = body().get("paths")
        store.selection(paths)

        key = token()
        with state.lock:
            if len(state.tickets) >= 100:
                abort(429)
            state.tickets[key] = (time.monotonic() + 120, g.device.id, paths)
        return {"url": "archives/" + key}

    @app.get(prefix + "archives/<key>")
    def archive(key):
        with state.lock:
            state.check_transfer()
            ticket = state.tickets.get(key)
            if (
                not ticket
                or ticket[1] != g.device.id
                or ticket[0] < time.monotonic()
            ):
                abort(404)
            if request.method == "GET":
                del state.tickets[key]

        return serve_zip(ticket[2])

    def serve_zip(paths):
        g.activity = "Download ZIP " + ", ".join(
            label(p or "/") for p in paths[:3]
        )
        if len(paths) > 3:
            g.activity += f" and {len(paths) - 3} more"

        response = Response(store.archive(paths), mimetype="application/zip")
        response.headers["Content-Disposition"] = (
            'attachment; filename="httpdir.zip"'
        )
        return tracked(response, "httpdir.zip")

    def direct_upload(name):
        if request.content_length is None:
            abort(411, "Send a file with a known length.")
        if request.headers.get("Content-Range"):
            abort(400, "Send the complete file in one request.")
        g.activity = "Direct upload " + label(name)
        request.max_content_length = request.content_length
        result = state.receive(
            g.device, name, request.content_length, request.stream
        )
        saved = label(result["saved"])
        g.activity = f"Direct upload {saved} ({result['offset']} bytes)"
        return result, 201

    def direct_text():
        if not cfg.text:
            abort(403)
        if request.method == "POST":
            try:
                text = request.get_data(cache=False).decode("utf-8")
            except UnicodeDecodeError:
                abort(400, "Send UTF-8 text.")
            send_text(text)
            return "", 201

        g.activity = "Read text"
        with state.lock:
            if not state.notes:
                return "", 204
            return Response(state.notes[0]["text"], mimetype="text/plain")

    def direct(relative=""):
        text = "text" in request.args
        archive = "zip" in request.args
        if text and (relative or archive):
            abort(400, "Use ?text at the share root.")
        if archive and request.method not in ("GET", "HEAD"):
            abort(400, "ZIP requests are downloads only.")

        if request.method == "PUT":
            if not cfg.uploads:
                abort(403)
            return direct_upload(relative)

        if (
            request.method == "POST"
            or text
            or (cfg.text_only and not relative and not request.args)
        ):
            return direct_text()

        if not cfg.downloads:
            abort(403)
        name = relative.removesuffix("/")
        if archive:
            paths = request.args.getlist("zip")
            if paths == [""]:
                return serve_zip([name])
            if name or "" in paths:
                abort(400, "List ZIP selections relative to the share root.")
            return serve_zip(paths)

        if not relative and store.single:
            name = cfg.source.name
        path, info = store.lookup(name)
        if stat.S_ISDIR(info.st_mode):
            g.activity = "Direct listing " + label(name or "/")
            entries = store.directory_entries(path)
            base = "/" + (quote(name) + "/" if name else "")
            for entry in entries:
                suffix = "/" if entry["folder"] else ""
                entry["url"] = base + quote(entry["name"]) + suffix
            return jsonify(entries)
        if relative.endswith("/"):
            abort(404)
        return serve_file(path, info)

    if cfg.authless:
        app.add_url_rule("/", view_func=direct, methods=["GET", "POST"])
        app.add_url_rule(
            "/<path:relative>", view_func=direct, methods=["GET", "PUT"]
        )

    @app.post(prefix + "uploads")
    def begin():
        data = body()
        if isinstance(data.get("name"), str):
            g.activity = "Start upload " + label(data["name"])
        return {
            "id": state.begin(g.device, data.get("name"), data.get("size"))
        }

    @app.route(prefix + "uploads/<key>", methods=["PUT", "GET", "DELETE"])
    def upload(key):
        if not cfg.uploads:
            abort(403)

        if request.method == "DELETE":
            g.activity = "Cancel upload " + label(state.cancel(g.device, key))
            return {"ok": True}

        if request.method == "PUT":
            offset = request.args.get("offset", type=int)
            if offset is None:
                abort(400)
            with state.lock:
                state.busy += 1
            try:
                result = state.append(
                    g.device, key, offset, request.get_data(cache=False)
                )
                if result["saved"]:
                    name = label(result["saved"])
                    g.activity = f"Saved {name} ({result['offset']} bytes)"
                return result
            finally:
                with state.lock:
                    state.busy -= 1
                    state.touch()

        return state.progress(g.device, key)

    return app
