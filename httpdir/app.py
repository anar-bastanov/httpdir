import io
import logging
import stat
import time
from functools import lru_cache
from importlib.resources import files
from secrets import compare_digest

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

from . import __version__
from .config import CHUNK, MIB
from .session import Device, Session, now, token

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
    prefix = f"/s/{state.share}/"
    cookie = "ps_" + state.share
    notes_enabled = not (cfg.upload_only or cfg.read_only)

    @app.errorhandler(HTTPException)
    def http_error(e):
        response = e.get_response()
        response.data = app.json.dumps({"error": e.description})
        response.content_type = "application/json"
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
        if not request.endpoint:
            if request.method in ("GET", "HEAD"):
                if request.path == prefix.rstrip("/"):
                    return redirect(prefix, code=308)
                if request.accept_mimetypes.best == "text/html":
                    return Response(
                        "httpdir received your request, but this link is "
                        "invalid or expired. Scan the current QR code or "
                        "open the complete Share link from the terminal.",
                        status=404,
                        mimetype="text/plain",
                    )
            abort(404)

        if request.method not in ("HEAD", "GET", "OPTIONS"):
            if request.headers.get("X-Httpdir") != "1":
                abort(403)
            if request.headers.get("Origin") not in (
                None,
                request.host_url.rstrip("/"),
            ):
                abort(403)

        if request.endpoint == "host":
            return

        with state.lock:
            g.device = state.devices.get(request.cookies.get(cookie))
            if request.remote_addr in state.blocked and not (
                g.device and g.device.host
            ):
                abort(403, "Access revoked by host.")

            if request.endpoint in ("index", "style", "script", "connect"):
                return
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

    @app.get("/host/" + state.admin)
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
            with state.lock:
                ip = request.remote_addr
                recent = [
                    t
                    for t in state.failures.get(ip, [])
                    if time.monotonic() - t < 60
                ]
                if len(recent) >= 5:
                    abort(429, "Too many attempts. Try again in a minute.")
                if (
                    not isinstance(pin, str)
                    or not pin.isascii()
                    or not compare_digest(cfg.pin, pin)
                ):
                    state.failures[ip] = recent + [time.monotonic()]
                    abort(401, "Incorrect PIN.")
                state.failures.pop(ip, None)

        return register(jsonify(ok=True))

    @app.get(prefix + "status")
    def status():
        user = g.device
        with state.lock:
            active = state.active_devices()
            devices = []
            incoming = []
            if user.host:
                devices = [
                    {"name": d.name, "ip": d.ip, "id": d.id, "host": d.host}
                    for d in active
                ]
                incoming = [
                    {"name": u.name, "size": u.size, "offset": u.offset}
                    for u in state.uploads.values()
                    if not u.saved and u.owner != user.id
                ]

            notes = None
            if request.args.get("notes") != state.notes_version:
                notes = state.notes if notes_enabled else []

            return jsonify(
                version=__version__,
                uploads=cfg.uploads,
                downloads=cfg.downloads,
                text=notes_enabled,
                persistent=bool(cfg.messages),
                chunk=CHUNK,
                limit=cfg.max_size,
                once=cfg.once,
                host=user.host,
                links=state.urls if user.host else [],
                networks=state.networks if user.host else {},
                incoming=incoming,
                id=user.id,
                name=user.name,
                online=len(active),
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

    @app.post(prefix + "notes")
    def notes():
        if not notes_enabled:
            abort(403)

        data = body()
        with state.lock:
            if "remove" in data:
                g.activity = "Remove message"
                state.update_notes(
                    [
                        n
                        for n in state.notes
                        if n["id"] != data["remove"]
                        or not (g.device.host or n["owner"] == g.device.id)
                    ]
                )
            else:
                state.check_transfer()
                text = data.get("text")
                if (
                    not isinstance(text, str)
                    or not text.strip()
                    or len(text) > 65536
                ):
                    abort(400, "Enter between 1 and 65,536 characters.")

                note = {
                    "id": token(),
                    "owner": g.device.id,
                    "name": g.device.name,
                    "time": now(),
                    "text": text,
                }
                state.update_notes([note, *state.notes[:99]])
                state.done(g.device, "Text", "Message", len(text))
                g.activity = f"Send text ({len(text)} characters)"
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
        if relative:
            action = "Preview" if preview else "Download"
            g.activity = f"{action} {label(relative)}"

        path, info = store.lookup(relative)
        if not stat.S_ISREG(info.st_mode):
            abort(404)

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
        if preview:
            return response
        return tracked(
            response,
            path.name,
            response.status_code != 206
            or response.content_range.stop == info.st_size,
        )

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

        paths = ticket[2]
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
