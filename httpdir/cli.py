import ipaddress
import logging
import os
import re
import socket
import sys
import tempfile
import threading
import time
import webbrowser
from contextlib import contextmanager, suppress
from datetime import UTC, datetime, timedelta
from pathlib import Path
from urllib.parse import urljoin

import segno
from cheroot.errors import FatalSSLAlert
from cheroot.server import HTTPConnection, HTTPRequest
from cheroot.ssl.builtin import BuiltinSSLAdapter
from cheroot.wsgi import Server

from . import __version__
from .app import create_app
from .config import CHUNK, parse
from .interfaces import disconnected

log = logging.getLogger("httpdir")

BOLD, DIM, RED, GREEN, CYAN = "1", "2", "31", "32", "36"
CLIENT = re.compile(r"(\d{1,3}(?:\.\d{1,3}){3})( .*)", re.DOTALL)


def _enable_ansi(stream):
    if sys.platform != "win32":
        return True
    try:
        import ctypes
        import msvcrt
        from ctypes import wintypes

        handle = msvcrt.get_osfhandle(stream.fileno())
        kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)
        mode = wintypes.DWORD()
        if not kernel32.GetConsoleMode(handle, ctypes.byref(mode)):
            return False
        return bool(
            mode.value & 4 or kernel32.SetConsoleMode(handle, mode.value | 4)
        )
    except (AttributeError, OSError, ValueError):
        return False


def use_color(stream, choice="auto"):
    if choice == "never":
        return False
    if choice == "always":
        _enable_ansi(stream)
        return True
    if os.environ.get("NO_COLOR"):
        return False
    if os.environ.get("FORCE_COLOR"):
        _enable_ansi(stream)
        return True
    if os.environ.get("TERM") == "dumb":
        return False
    try:
        tty = stream.isatty()
    except (AttributeError, ValueError):
        return False
    return tty and _enable_ansi(stream)


def painter(color):
    if not color:
        return lambda text, *codes: str(text)
    return lambda text, *codes: f"\x1b[{';'.join(codes)}m{text}\x1b[0m"


class LogFormatter(logging.Formatter):
    def __init__(self, color=False):
        super().__init__("%(asctime)s  %(message)s", "%H:%M:%S")
        self.paint = painter(color)
        self.has_output = False

    def formatMessage(self, record):
        self.has_output = True
        client, message = "", record.message
        if match := CLIENT.fullmatch(message):
            client, message = self.paint(match[1], CYAN), match[2]
        if record.levelno >= logging.ERROR:
            message = self.paint(message, RED)
        return f"{self.paint(record.asctime, DIM)}  {client}{message}"


def _configure_logging(cfg):
    formatter = LogFormatter(use_color(sys.stderr, cfg.color))
    handler = logging.StreamHandler()
    handler.setFormatter(formatter)
    logging.basicConfig(
        level=logging.CRITICAL + 1
        if cfg.log_level == "quiet"
        else cfg.log_level.upper(),
        handlers=[handler],
    )
    return formatter


class Request(HTTPRequest):
    def read_request_headers(self):
        if not super().read_request_headers():
            return False
        if self.server.max_request_body_size <= CHUNK:
            return True
        length = self.inheaders.get(b"Content-Length", b"0")
        if self.chunked_read or not length.isdigit():
            self.simple_response("400 Bad Request", "Use Content-Length.")
            return False
        if int(length) > CHUNK and self.method != b"PUT":
            self.simple_response("413 Request Entity Too Large")
            return False
        return True

    def send_headers(self):
        """Avoid Cheroot draining a rejected body into a single buffer."""
        remaining = getattr(self.rfile, "remaining", 0)
        if remaining > CHUNK or (remaining and int(self.status[:3]) >= 400):
            self.close_connection = True
        super().send_headers()

    def respond(self):
        super().respond()
        if self.close_connection:
            self._drain(getattr(self.rfile, "remaining", 0))

    def simple_response(self, status, msg=""):
        """Cheroot can reject a large request before respond() runs."""
        super().simple_response(status, msg)
        if status.startswith("413"):
            with suppress(ValueError):
                self._drain(int(self.inheaders.get(b"Content-Length", 0)))

    def _drain(self, remaining):
        if remaining <= 0:
            return

        # Unread data can reset the socket before the client sees the error.
        deadline = time.monotonic() + 1
        with suppress(OSError):
            while remaining and (timeout := deadline - time.monotonic()) > 0:
                self.conn.socket.settimeout(timeout)
                data = self.conn.rfile.read1(min(remaining, 65536))
                if not data:
                    break
                remaining -= len(data)


class Connection(HTTPConnection):
    RequestHandlerClass = Request

    def communicate(self):
        if self.server.ssl_adapter and self.ssl_env is None:
            try:
                self.socket.settimeout(8)
                self.socket.do_handshake()
                self.socket.settimeout(self.server.timeout)
                self.ssl_env = self.server.ssl_adapter.get_environ(self.socket)
            except OSError as error:
                log.debug(
                    "%s TLS handshake ended: %s", self.remote_addr, error
                )
                return False
        return super().communicate()


class HTTPServer(Server):
    ConnectionClass = Connection

    def error_log(self, msg="", level=logging.INFO, traceback=False):
        log.log(
            level,
            "%s",
            msg,
            exc_info=traceback and log.isEnabledFor(logging.DEBUG),
        )


def addresses(bind, qr=None):
    if bind != "0.0.0.0":
        networks = {bind: ""}
    else:
        networks = interfaces()

    if qr not in (None, "all", "none"):
        if qr not in networks:
            raise ValueError(
                "Choose --qr all, none or one of " + ", ".join(networks)
            )
        networks = {qr: networks[qr], **networks}
    return networks


def interfaces():
    """List local IPv4 addresses, preferring the default route."""
    networks = {}
    preferred = None
    try:
        with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as probe:
            probe.connect(("192.0.2.1", 80))
            preferred = probe.getsockname()[0]
    except OSError:
        pass

    try:
        import ifaddr

        adapters = list(ifaddr.get_adapters())
        down = disconnected(adapters)
        for adapter in adapters:
            if adapter.name in down:
                continue
            if adapter.name.partition(":")[0] in {"lo", "lo0"}:
                continue

            for address in adapter.ips:
                if address.is_IPv4:
                    name = address.nice_name or adapter.nice_name or ""
                    networks[address.ip] = "".join(
                        c for c in name if c.isprintable()
                    )
    except (ImportError, OSError, ValueError, AssertionError) as error:
        log.debug("Cannot list network adapters: %s", error)
        if preferred:
            networks[preferred] = ""
        try:
            for ip in socket.gethostbyname_ex(socket.gethostname())[2]:
                networks.setdefault(ip, "")
        except OSError:
            pass

    usable = {
        ip: name
        for ip, name in networks.items()
        if not ip.startswith("127.") and ip != "0.0.0.0"
    }
    ordered = sorted(
        usable, key=lambda ip: (ip.startswith("169.254."), ip != preferred)
    )
    return {ip: usable[ip] for ip in ordered} or {"127.0.0.1": "Loopback"}


def label(paint, name):
    return f"  {paint(name, BOLD)}{' ' * (10 - len(name))}"


def print_links(cfg, networks, urls):
    paint = painter(use_color(sys.stdout, cfg.color))
    for index, (name, url) in enumerate(zip(networks.values(), urls)):
        if index and cfg.authless:
            print()
        link = paint(url, CYAN)
        print(label(paint, "Share"), f"{name}  {link}" if name else link)
        if cfg.authless:
            print(label(paint, "Direct"), paint(urljoin(url, "/"), CYAN))

    if len(urls) > 1 and cfg.qr not in ("none", "all"):
        print(
            "\n  Switch networks in Connect on the host page, "
            "or start with --qr IP or --qr all."
        )

    if cfg.qr == "none":
        return

    for ip, url in zip(networks, urls):
        name = networks[ip]
        print(
            f"\n  QR code for {paint(ip, CYAN)}"
            + (f" ({name})" if name else "")
        )
        qr = segno.make_qr(url, error="m")
        try:
            qr.terminal(compact=True)
        except UnicodeEncodeError:
            qr.terminal()
        if cfg.qr != "all":
            break


class TLSAdapter(BuiltinSSLAdapter):
    """Defer TLS handshakes so idle sockets cannot stall the accept loop."""

    def wrap(self, sock):
        try:
            return self.context.wrap_socket(
                sock, server_side=True, do_handshake_on_connect=False
            ), None
        except OSError as error:
            raise FatalSSLAlert(*error.args) from error


def tls_adapter(cfg, ips):
    if cfg.cert:
        return TLSAdapter(str(cfg.cert), str(cfg.key))

    try:
        from cryptography import x509
    except ImportError as e:
        raise RuntimeError(
            "Install cryptography for --https or use --cert and --key."
        ) from e
    from cryptography.hazmat.primitives import hashes, serialization
    from cryptography.hazmat.primitives.asymmetric import ec

    key = ec.generate_private_key(ec.SECP256R1())
    name = x509.Name([x509.NameAttribute(x509.NameOID.COMMON_NAME, "httpdir")])
    now = datetime.now(UTC)
    names = [
        x509.DNSName("localhost"),
        *(x509.IPAddress(ipaddress.ip_address(ip)) for ip in set(ips)),
    ]
    cert = (
        x509.CertificateBuilder()
        .subject_name(name)
        .issuer_name(name)
        .public_key(key.public_key())
        .serial_number(x509.random_serial_number())
        .not_valid_before(now - timedelta(minutes=5))
        .not_valid_after(now + timedelta(days=2))
        .add_extension(x509.SubjectAlternativeName(names), critical=False)
        .sign(key, hashes.SHA256())
    )
    print(
        "Self-signed certificate. Verify this SHA-256 fingerprint "
        "on the other device."
    )
    print(cert.fingerprint(hashes.SHA256()).hex(":"))
    with tempfile.TemporaryDirectory() as folder:
        pub = Path(folder) / "cert.pem"
        private = Path(folder) / "key.pem"
        pub.write_bytes(cert.public_bytes(serialization.Encoding.PEM))
        private.write_bytes(
            key.private_bytes(
                serialization.Encoding.PEM,
                serialization.PrivateFormat.PKCS8,
                serialization.NoEncryption(),
            )
        )
        return TLSAdapter(str(pub), str(private))


@contextmanager
def message_lock(path):
    """Lock a sidecar because saving messages replaces the JSON file."""
    if path is None:
        yield
        return

    path.parent.mkdir(parents=True, exist_ok=True)
    sidecar = path.with_name(".httpdir-" + path.name + ".lock")
    with sidecar.open("a+b") as lock:
        try:
            if sys.platform == "win32":
                import msvcrt

                lock.seek(0)
                msvcrt.locking(lock.fileno(), msvcrt.LK_NBLCK, 1)
            else:
                import fcntl

                fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except OSError as error:
            raise RuntimeError(
                f"Cannot lock {path}. "
                "Choose a separate --messages file for each server."
            ) from error
        yield


def _print_startup(cfg, session, admin):
    paint = painter(use_color(sys.stdout, cfg.color))
    print(
        f"\n  {paint('httpdir', BOLD)} {__version__}  "
        + paint("/  Press Ctrl+C to stop", DIM)
    )

    if cfg.downloads or cfg.uploads:
        print()
    if cfg.downloads:
        print(label(paint, "Sharing"), cfg.source)
    if cfg.uploads:
        print(label(paint, "Receiving"), cfg.destination)

    notices = []
    if cfg.authless and cfg.pin:
        notices.append(
            "  Use the PIN as the HTTP Basic password for direct access."
        )
    if not cfg.https:
        notices.append("  HTTP is unencrypted. Use only on a trusted network.")
    if cfg.collision == "overwrite" and cfg.uploads:
        notices.append(
            f"  {paint('Warning:', BOLD, RED)} uploads can replace "
            "existing files in the destination."
        )
    if notices:
        print()
        print(*notices, sep="\n")

    print("\n" + label(paint, "Host only"), paint(admin, CYAN))
    print()
    print_links(cfg, session.networks, session.urls)
    print(
        f"\n  {paint('Ready.', BOLD, GREEN)} Keep the host link private.\n",
        flush=True,
    )


def run(cfg):
    """Serve until interrupted, idle or finished with a single transfer."""
    formatter = _configure_logging(cfg)
    cfg.bind = socket.gethostbyname(cfg.bind)
    networks = addresses(cfg.bind, cfg.qr)
    local = "127.0.0.1" if cfg.bind == "0.0.0.0" else cfg.bind

    app = create_app(cfg)
    session = app.extensions["httpdir"]
    server = HTTPServer(
        (cfg.bind, cfg.port),
        app,
        numthreads=16,
        timeout=60,
        accepted_queue_size=64,
    )
    server.max_request_header_size = 32768
    server.max_request_body_size = CHUNK
    if cfg.authless and cfg.uploads:
        server.max_request_body_size = max(CHUNK, cfg.max_size or 2**53 - 1)

    if cfg.https:
        server.ssl_adapter = tls_adapter(cfg, [*networks, local])

    try:
        server.prepare()
    except OSError as error:
        if server.socket:
            server.socket.close()
        raise RuntimeError(
            f"Cannot listen on {cfg.bind}:{cfg.port}. "
            f"Check --bind or use --port 0 for a free port. ({error})"
        ) from error

    worker = threading.Thread(target=server.serve, daemon=True)
    worker.start()
    try:
        port = server.bind_addr[1]
        scheme = "https" if cfg.https else "http"
        session.urls = [
            f"{scheme}://{ip}:{port}{session.share_path}" for ip in networks
        ]
        session.networks = networks
        admin = f"{scheme}://{local}:{port}{session.host_path}"

        _print_startup(cfg, session, admin)
        formatter.has_output = False
        if cfg.open:
            webbrowser.open(admin)

        count = 0
        while worker.is_alive():
            worker.join(0.4)
            if session.sweep():
                break

            active = session.online_count()
            if count != active:
                count = active
                log.info("Active browsers: %d", active)
    except KeyboardInterrupt:
        pass
    finally:
        server.stop()
        worker.join(3)
        session.sweep(shutdown=True)
        if formatter.has_output:
            print()
        print("  httpdir stopped.")


def main(argv=None):
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8", errors="backslashreplace")

    try:
        cfg = parse(argv)
        with message_lock(cfg.messages):
            run(cfg)
    except (OSError, ValueError, RuntimeError) as e:
        raise SystemExit(f"httpdir: {e}") from None
