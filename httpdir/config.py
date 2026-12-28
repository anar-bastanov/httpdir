import argparse
import re
from dataclasses import dataclass, field
from functools import partial
from pathlib import Path

from . import __version__

MIB = 1024**2
CHUNK = 4 * MIB
DEFAULT_PIN_LIMIT = (5, 60)
TRANSFERS = {
    "download": "listings, previews, downloads and ZIPs",
    "upload": "file uploads",
    "text": "text sharing",
}


@dataclass
class Config:
    source: Path
    destination: Path
    bind: str = "0.0.0.0"
    port: int = 8000
    pin: str | None = None
    pin_limit: tuple[int, int] = DEFAULT_PIN_LIMIT
    downloads: bool = True
    uploads: bool = True
    text: bool = True
    hidden: bool = False
    qr: str | None = None
    once: bool = False
    timeout: int = 0
    collision: str = "rename"
    max_size: int = 0
    https: bool = False
    cert: Path | None = None
    key: Path | None = None
    messages: Path | None = None
    open: bool = False
    log_level: str = "info"
    color: str = "auto"
    protected: set[Path] = field(default_factory=set)
    authless: bool = False

    @property
    def text_only(self):
        return self.text and not (self.downloads or self.uploads)


def size(value):
    match = re.fullmatch(r"([0-9]+)\s*(?:([kmgt])(?:i?b)?|b)?", value.lower())
    if not match:
        raise argparse.ArgumentTypeError("use bytes or a size like 500M, 2GB")
    result = int(match[1]) * 1024 ** " kmgt".index(match[2] or " ")
    if result > 2**53 - 1:
        raise argparse.ArgumentTypeError(
            "size exceeds browser file size limits"
        )
    return result


def duration(value):
    match = re.fullmatch(r"(\d+)([smhd]?)", value.lower())
    if not match:
        raise argparse.ArgumentTypeError(
            "use seconds or a duration like 15m, 1h"
        )
    return (
        int(match[1])
        * {"": 1, "s": 1, "m": 60, "h": 3600, "d": 86400}[match[2]]
    )


def pin_limit(value):
    count, separator, window = value.partition("/")
    if not re.fullmatch("[0-9]+", count) or not int(count):
        raise argparse.ArgumentTypeError(
            "use a positive count, e.g. 5 or 3/2m"
        )
    seconds = duration(window) if separator else DEFAULT_PIN_LIMIT[1]
    if not seconds:
        raise argparse.ArgumentTypeError("the PIN window must be positive")
    return int(count), seconds


def _parser():
    parser = argparse.ArgumentParser(
        prog="httpdir",
        usage="%(prog)s [path] [options]",
        description="Share files and text on your LAN.",
        formatter_class=partial(argparse.HelpFormatter, max_help_position=30),
        allow_abbrev=False,
    )
    version = f"%(prog)s {__version__}"
    parser.add_argument("-v", "--version", action="version", version=version)

    files = parser.add_argument_group("files")
    files.add_argument(
        "path",
        nargs="?",
        type=Path,
        help="file or directory (default: current directory)",
    )
    files.add_argument(
        "-s",
        "--source",
        metavar="PATH",
        type=Path,
        help="same as the positional path",
    )
    files.add_argument(
        "-d",
        "--destination",
        metavar="DIR",
        type=Path,
        help="upload directory (default: Received)",
    )
    files.add_argument(
        "--hidden",
        action="store_true",
        help="include hidden files and directories",
    )
    files.add_argument(
        "--max-size",
        metavar="SIZE",
        type=size,
        default=0,
        help="per-file upload limit, e.g. 500M (default: none)",
    )
    files.add_argument(
        "--collision",
        metavar="MODE",
        choices=["rename", "reject", "overwrite"],
        default="rename",
        help="rename (default), reject or overwrite duplicates",
    )
    files.add_argument(
        "--messages",
        metavar="FILE",
        type=Path,
        help="save the last 100 messages to a JSON file",
    )

    modes = parser.add_argument_group(
        "transfers",
        "Use one --only-* flag or up to two different --no-* flags.",
    )
    for kind, description in TRANSFERS.items():
        modes.add_argument(
            f"--only-{kind}",
            dest="only",
            action="append_const",
            const=kind,
            default=[],
            help=f"allow only {description}",
        )
        modes.add_argument(
            f"--no-{kind}",
            dest="disabled",
            action="append_const",
            const=kind,
            default=[],
            help=f"disable {description}",
        )

    network = parser.add_argument_group("network and access")
    network.add_argument(
        "-p",
        "--port",
        type=int,
        default=8000,
        help="use 0 for a free port (default: 8000)",
    )
    network.add_argument(
        "-b",
        "--bind",
        metavar="ADDR",
        default="0.0.0.0",
        help="IPv4 address or hostname (default: 0.0.0.0)",
    )
    network.add_argument(
        "--authless",
        action="store_true",
        help="allow direct transfers without a browser session",
    )
    network.add_argument("--pin", help="require a PIN of 4 to 12 digits")
    network.add_argument(
        "--pin-limit",
        type=pin_limit,
        metavar="COUNT[/TIME]",
        default=argparse.SUPPRESS,
        help="wrong PINs per IP, e.g. 3/2m (default: 5/1m)",
    )
    network.add_argument(
        "--https",
        action="store_true",
        help="generate a temporary self-signed certificate",
    )
    network.add_argument(
        "--cert",
        metavar="FILE",
        type=Path,
        help="PEM certificate chain (enables HTTPS)",
    )
    network.add_argument(
        "--key", metavar="FILE", type=Path, help="PEM private key for --cert"
    )

    session = parser.add_argument_group("session and logging")
    session.add_argument(
        "--open", action="store_true", help="open the host dashboard"
    )
    session.add_argument(
        "--qr",
        metavar="IP|all|none",
        help="choose which terminal QR codes to show",
    )
    session.add_argument(
        "--once",
        action="store_true",
        help="stop after the first successful transfer",
    )
    session.add_argument(
        "--timeout",
        metavar="TIME",
        type=duration,
        default=0,
        help="stop after inactivity, e.g. 15m",
    )

    logs = session.add_mutually_exclusive_group()
    logs.add_argument(
        "--log-level",
        metavar="LEVEL",
        choices=["error", "info", "debug"],
        default="info",
        help="error, info (default) or debug for every request",
    )
    logs.add_argument(
        "-q",
        "--quiet",
        dest="log_level",
        action="store_const",
        const="quiet",
        help="hide activity logs",
    )
    session.add_argument(
        "--color",
        metavar="WHEN",
        choices=["auto", "always", "never"],
        default="auto",
        help="color output: auto (default), always or never",
    )

    return parser


def _transfers(parser, args):
    if len(args.only) > 1:
        parser.error("choose just one --only-* flag")
    if args.only and args.disabled:
        parser.error("cannot combine --only-* and --no-* flags")
    if len(set(args.disabled)) != len(args.disabled):
        parser.error("use each --no-* flag only once")

    enabled = set(args.only or TRANSFERS).difference(args.disabled)
    if not enabled:
        parser.error("enable at least one of downloads, uploads or text")
    if args.messages and "text" not in enabled:
        parser.error("--messages requires text sharing")

    args.downloads = "download" in enabled
    args.uploads = "upload" in enabled
    args.text = "text" in enabled
    del args.only, args.disabled


def existing_ancestor(path):
    while path != path.parent and not path.exists():
        path = path.parent
    return path


def parse(argv=None):
    """Validate command-line options and resolve the session paths."""
    parser = _parser()
    args = parser.parse_args(argv)
    _transfers(parser, args)

    if args.path and args.source:
        parser.error("choose a path or --source")
    if bool(args.cert) != bool(args.key):
        parser.error("supply both --cert and --key")
    if args.pin is not None and not re.fullmatch("[0-9]{4,12}", args.pin):
        parser.error("PIN must be 4 to 12 digits")
    if hasattr(args, "pin_limit") and not args.pin:
        parser.error("--pin-limit requires --pin")
    if not 0 <= args.port <= 65535:
        parser.error("port must be between 0 and 65535")
    if not args.bind.strip() or args.bind != args.bind.strip():
        parser.error("provide an IPv4 address or hostname")

    source = args.source or args.path or Path.cwd()
    args.source = source.expanduser().resolve()
    del args.path

    root = args.source.parent if args.source.is_file() else args.source
    if args.destination is not None:
        args.destination = args.destination.expanduser().resolve()
    else:
        args.destination = root / "Received"
        if args.uploads and args.destination.resolve() != args.destination:
            parser.error("Received is a link. Set --destination explicitly.")

    cfg = Config(**vars(args))
    if cfg.downloads and not (cfg.source.is_dir() or cfg.source.is_file()):
        parser.error("source must be a file or directory")
    if cfg.uploads and not existing_ancestor(cfg.destination).is_dir():
        parser.error("destination must be a directory")

    for name in ("cert", "key", "messages"):
        path = getattr(cfg, name)
        if not path:
            continue

        path = path.expanduser().resolve()
        if (
            path in cfg.protected
            or path == cfg.source
            or path == cfg.destination
            or (cfg.uploads and path in cfg.destination.parents)
        ):
            parser.error(f"conflicting path for --{name}")
        if name != "messages" and not path.is_file():
            parser.error(f"missing --{name} file")
        if name == "messages" and (
            (path.exists() and not path.is_file())
            or not existing_ancestor(path.parent).is_dir()
        ):
            parser.error("--messages requires a file path")
        setattr(cfg, name, path)
        cfg.protected.add(path)

    cfg.https = cfg.https or bool(cfg.cert)
    return cfg
