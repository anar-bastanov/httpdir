"""Validate the exact release tag before testing and again against built artifacts."""

import argparse
import re
import tarfile
import tomllib
from email.parser import BytesParser
from pathlib import Path
from zipfile import ZipFile

ROOT = Path(__file__).resolve().parents[1]


def version_for(tag):
    project = tomllib.loads((ROOT / "pyproject.toml").read_text("utf8"))["project"]
    version = project["version"]
    if tag != "v" + version or not re.fullmatch(
        r"v(?:0|[1-9][0-9]*)(?:\.(?:0|[1-9][0-9]*)){2}", tag
    ):
        raise ValueError(f"Expected v{version} from pyproject.toml, got {tag!r}")
    return project["name"], version


def check_artifacts(directory, name, version):
    stem = f"{name}-{version}"
    wheel = directory / f"{stem}-py3-none-any.whl"
    source = directory / f"{stem}.tar.gz"
    portable = directory / f"{name}.pyz"
    if set(directory.iterdir()) != {wheel, source, portable}:
        raise ValueError(
            "Expected only the matching wheel, source archive and zipapp in dist/"
        )
    with ZipFile(wheel) as z:
        wheel_meta = z.read(f"{stem}.dist-info/METADATA")
        assets = {
            f"{name}/web/{asset}" for asset in ("app.js", "app.css", "index.html")
        }
        if not assets.issubset(z.namelist()):
            raise ValueError("Missing web assets")
    with tarfile.open(source) as archive:
        source_meta = archive.extractfile(f"{stem}/PKG-INFO").read()
    for data in (wheel_meta, source_meta):
        meta = BytesParser().parsebytes(data, headersonly=True)
        if meta["Name"] != name or meta["Version"] != version:
            raise ValueError(f"Package metadata does not match {stem}")
    with ZipFile(portable) as z:
        if z.read("VERSION").decode().strip() != version or not assets.issubset(
            z.namelist()
        ):
            raise ValueError("Unexpected zipapp version or missing web assets")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("tag")
    parser.add_argument("--dist", type=Path)
    args = parser.parse_args()
    try:
        name, version = version_for(args.tag)
        if args.dist:
            check_artifacts(args.dist, name, version)
    except ValueError as e:
        parser.error(str(e))
