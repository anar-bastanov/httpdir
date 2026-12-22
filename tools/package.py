import shutil
import subprocess
import sys
import tempfile
import tomllib
from importlib import metadata
from pathlib import Path
from zipfile import ZIP_DEFLATED, ZipFile

ROOT = Path(__file__).resolve().parents[1]
DIST = ROOT / "dist"
SOURCE_EXTENSIONS = {".py", ".html", ".css", ".js"}
PURE_DEPENDENCIES = (
    "Flask",
    "Werkzeug",
    "MarkupSafe",
    "Jinja2",
    "click",
    "blinker",
    "itsdangerous",
    "cheroot",
    "ifaddr",
    "more-itertools",
    "jaraco.functools",
    "segno",
    "colorama",
)


def add_dependencies(bundle):
    """Include directory entries so zipimport finds namespace packages."""
    directories = set()
    for name in PURE_DEPENDENCIES:
        dist = metadata.distribution(name)
        for file in dist.files or []:
            if ".." in file.parts or "tests" in file.parts:
                continue
            if file.suffix != ".py" and ".dist-info" not in file.as_posix():
                continue

            bundle.write(dist.locate_file(file), file.as_posix())
            directories.update(
                p.as_posix() + "/" for p in file.parents if p.parts
            )

    for entry in sorted(directories):
        bundle.writestr(entry, b"")


def portable():
    with (ROOT / "pyproject.toml").open("rb") as manifest:
        version = tomllib.load(manifest)["project"]["version"]

    path = DIST / "httpdir.pyz"
    with ZipFile(path, "w", compression=ZIP_DEFLATED) as bundle:
        bundle.write(ROOT / "main.py", "__main__.py")
        bundle.write(ROOT / "LICENSE", "LICENSE")
        bundle.writestr("VERSION", version)

        for source in (ROOT / "httpdir").rglob("*"):
            if source.suffix in SOURCE_EXTENSIONS and source.is_file():
                bundle.write(source, source.relative_to(ROOT))

        add_dependencies(bundle)


def run(*args):
    subprocess.run([sys.executable, "-m", *args], cwd=ROOT, check=True)


def main():
    DIST.mkdir(exist_ok=True)
    portable()

    with tempfile.TemporaryDirectory() as staging:
        run("build", "--no-isolation", "--outdir", staging)

        for artifact in Path(staging).iterdir():
            if not artifact.is_file():
                continue

            output = DIST / artifact.name
            tmp = output.with_suffix(output.suffix + ".tmp")
            shutil.copyfile(artifact, tmp)
            tmp.replace(output)


if __name__ == "__main__":
    main()
