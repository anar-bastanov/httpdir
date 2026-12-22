"""Build one portable zipapp and the distributions for PyPI."""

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
PURE = (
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


def portable():
    # Native modules cannot be imported from inside a .pyz. MarkupSafe falls
    # back to Python, and automatic TLS generation loads cryptography externally.
    with ZipFile(DIST / "httpdir.pyz", "w", compression=ZIP_DEFLATED) as bundle:
        bundle.write(ROOT / "main.py", "__main__.py")
        bundle.write(ROOT / "LICENSE", "LICENSE")
        project = tomllib.loads((ROOT / "pyproject.toml").read_text("utf8"))["project"]
        bundle.writestr("VERSION", project["version"])
        for path in (ROOT / "httpdir").rglob("*"):
            if path.is_file() and path.suffix in {".py", ".html", ".css", ".js"}:
                bundle.write(path, path.relative_to(ROOT))
        # zipimport needs explicit directory entries for namespace packages.
        namespace_dirs = set()
        for name in PURE:
            dist = metadata.distribution(name)
            for file in dist.files or []:
                if ".." in file.parts or "tests" in file.parts:
                    continue
                if file.suffix == ".py" or ".dist-info" in file.as_posix():
                    bundle.write(dist.locate_file(file), file.as_posix())
                    namespace_dirs.update(
                        p.as_posix() + "/" for p in file.parents if p.parts
                    )
        for entry in sorted(namespace_dirs):
            bundle.writestr(entry, b"")


def run(*args):
    subprocess.run([sys.executable, "-m", *args], cwd=ROOT, check=True)


def main():
    DIST.mkdir(exist_ok=True)
    portable()
    # Copy from the backend's staging area to inherit the output directory's
    # permissions, including when the build temp directory is private.
    with tempfile.TemporaryDirectory() as staging:
        run("build", "--no-isolation", "--outdir", staging)
        for artifact in Path(staging).iterdir():
            output = DIST / artifact.name
            if artifact.is_file():
                tmp = output.with_suffix(output.suffix + ".tmp")
                shutil.copyfile(artifact, tmp)
                tmp.replace(output)


if __name__ == "__main__":
    main()
