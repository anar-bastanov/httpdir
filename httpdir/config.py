import argparse
import re
from dataclasses import dataclass, field
from pathlib import Path

from . import __version__

MIB = 1024**2
CHUNK = 4 * MIB


@dataclass
class Config:
    source: Path
    destination: Path
    bind: str = "0.0.0.0"
    port: int = 8000
    pin: str | None = None
    read_only: bool = False
    upload_only: bool = False
    text_only: bool = False
    hidden: bool = False
    no_qr: bool = False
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
    protected: set[Path] = field(default_factory=set)

    @property
    def uploads(self):
        return not (self.read_only or self.text_only)

    @property
    def downloads(self):
        return not (self.upload_only or self.text_only)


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


def _parser():
    parser = argparse.ArgumentParser(
        prog="httpdir",
        description="Share with browsers on your LAN.",
        allow_abbrev=False,
    )
    parser.add_argument(
        "-V",
        "-v",
        "--version",
        action="version",
        version=f"%(prog)s {__version__}",
    )
    parser.add_argument(
        "path",
        nargs="?",
        type=Path,
        help="directory or single file (default: current directory)",
    )
    parser.add_argument(
        "-s", "--source", type=Path, help="alternative to the positional path"
    )
    parser.add_argument(
        "-d",
        "--destination",
        type=Path,
        help="upload directory (default: Received inside or beside source)",
    )
    parser.add_argument(
        "-p",
        "--port",
        type=int,
        default=8000,
        help="default 8000, 0 chooses a free port",
    )
    parser.add_argument(
        "-b",
        "--bind",
        default="0.0.0.0",
        help="IPv4 address or hostname (default: all IPv4 interfaces)",
    )

    modes = parser.add_mutually_exclusive_group()
    modes.add_argument(
        "--read-only", action="store_true", help="downloads only"
    )
    modes.add_argument(
        "--upload-only",
        action="store_true",
        help="receive files without sharing a listing",
    )
    modes.add_argument(
        "--text-only", action="store_true", help="disable file transfers"
    )
    parser.add_argument("--pin", help="require a 4 to 12 digit PIN")

    qr = parser.add_mutually_exclusive_group()
    qr.add_argument(
        "--no-qr", action="store_true", help="omit terminal QR code"
    )
    qr.add_argument(
        "--qr",
        metavar="IP|all",
        help="show the QR code for one local IPv4 address or all of them",
    )

    parser.add_argument(
        "--hidden",
        action="store_true",
        help="include hidden files and directories",
    )
    parser.add_argument(
        "--max-size",
        type=size,
        default=0,
        help="upload limit per file, e.g. 500M (default unlimited)",
    )
    parser.add_argument(
        "--collision",
        choices=["rename", "reject", "overwrite"],
        default="rename",
        help="duplicate uploads (default rename)",
    )
    parser.add_argument(
        "--timeout",
        type=duration,
        default=0,
        help="stop after inactivity, e.g. 15m",
    )
    parser.add_argument(
        "--once",
        action="store_true",
        help="stop after first successful transfer",
    )
    parser.add_argument(
        "--open", action="store_true", help="open the host dashboard"
    )

    logs = parser.add_mutually_exclusive_group()
    logs.add_argument(
        "--log-level",
        choices=["quiet", "error", "info", "debug"],
        default="info",
        help="console activity (default: info, debug logs every request)",
    )
    logs.add_argument(
        "-q",
        "--quiet",
        dest="log_level",
        action="store_const",
        const="quiet",
        help="hide activity logs",
    )

    parser.add_argument(
        "--messages",
        type=Path,
        help="persist last 100 text messages in a dedicated JSON file",
    )
    parser.add_argument(
        "--https",
        action="store_true",
        help="generate a temporary self-signed certificate",
    )
    parser.add_argument(
        "--cert", type=Path, help="PEM certificate chain (enables HTTPS)"
    )
    parser.add_argument("--key", type=Path, help="PEM private key for --cert")
    return parser


def parse(argv=None):
    """Validate command-line options and resolve the session paths."""
    parser = _parser()
    args = parser.parse_args(argv)

    if args.path and args.source:
        parser.error("choose a path or --source")
    if bool(args.cert) != bool(args.key):
        parser.error("supply both --cert and --key")
    if args.pin is not None and not re.fullmatch("[0-9]{4,12}", args.pin):
        parser.error("PIN must be 4 to 12 digits")
    if not 0 <= args.port <= 65535:
        parser.error("port must be between 0 and 65535")
    if not args.bind.strip() or args.bind != args.bind.strip():
        parser.error("provide an IPv4 address or hostname")
    if args.messages and (args.read_only or args.upload_only):
        parser.error("--messages requires text sharing")

    source = args.source or args.path or Path.cwd()
    args.source = source.expanduser().resolve()
    del args.path

    root = args.source.parent if args.source.is_file() else args.source
    if args.destination is not None:
        args.destination = args.destination.expanduser().resolve()
    else:
        args.destination = root / "Received"
        if not (args.read_only or args.text_only) and (
            args.destination.resolve() != args.destination
        ):
            parser.error("Received is a link. Set --destination explicitly.")

    cfg = Config(**vars(args))
    if cfg.downloads and not (cfg.source.is_dir() or cfg.source.is_file()):
        parser.error("source must be a file or directory")
    if (
        cfg.uploads
        and cfg.destination.exists()
        and not cfg.destination.is_dir()
    ):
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
        ):
            parser.error(f"conflicting path for --{name}")
        if name != "messages" and not path.is_file():
            parser.error(f"missing --{name} file")
        if name == "messages" and path.exists() and not path.is_file():
            parser.error("--messages requires a file path")
        setattr(cfg, name, path)
        cfg.protected.add(path)

    cfg.https = cfg.https or bool(cfg.cert)
    return cfg
