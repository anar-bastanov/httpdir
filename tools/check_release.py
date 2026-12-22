import argparse
import re
import tarfile
import tomllib
from email.parser import BytesParser
from pathlib import Path
from zipfile import ZipFile

ROOT = Path(__file__).resolve().parents[1]


def version_for(tag):
    """Require a new tag to match the project version exactly."""
    with (ROOT / "pyproject.toml").open("rb") as manifest:
        project = tomllib.load(manifest)["project"]

    version = project["version"]
    if tag != "v" + version or not re.fullmatch(
        r"v(?:0|[1-9][0-9]*)(?:\.(?:0|[1-9][0-9]*)){2}", tag
    ):
        raise ValueError(
            f"Expected v{version} from pyproject.toml, got {tag!r}"
        )
    return project["name"], version


def check_artifacts(directory, name, version):
    stem = f"{name}-{version}"
    wheel = directory / f"{stem}-py3-none-any.whl"
    source = directory / f"{stem}.tar.gz"
    portable = directory / f"{name}.pyz"

    if set(directory.iterdir()) != {wheel, source, portable}:
        raise ValueError(
            "Expected only the wheel, source archive and zipapp in dist/"
        )

    assets = {
        f"{name}/web/{asset}" for asset in ("app.js", "app.css", "index.html")
    }
    with ZipFile(wheel) as archive:
        wheel_meta = archive.read(f"{stem}.dist-info/METADATA")
        if not assets.issubset(archive.namelist()):
            raise ValueError("Missing web assets")

    with tarfile.open(source) as archive:
        source_meta = archive.extractfile(f"{stem}/PKG-INFO").read()

    for data in (wheel_meta, source_meta):
        meta = BytesParser().parsebytes(data, headersonly=True)
        if meta["Name"] != name or meta["Version"] != version:
            raise ValueError(f"Package metadata does not match {stem}")

    with ZipFile(portable) as archive:
        if archive.read("VERSION").decode().strip() != version:
            raise ValueError("Unexpected zipapp version")
        if not assets.issubset(archive.namelist()):
            raise ValueError("Missing zipapp web assets")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(
        description="Check the release tag and distribution files."
    )
    parser.add_argument("tag")
    parser.add_argument("--dist", type=Path)
    args = parser.parse_args()
    try:
        name, version = version_for(args.tag)
        if args.dist:
            check_artifacts(args.dist, name, version)
    except ValueError as e:
        parser.error(str(e))
