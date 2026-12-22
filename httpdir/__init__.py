import tomllib
from importlib.metadata import version
from importlib.resources import files
from zipfile import Path as ZipPath


def _version():
    root = files(__name__).parent
    if isinstance(root, ZipPath):
        return (root / "VERSION").read_text(encoding="utf-8").strip()

    manifest = root / "pyproject.toml"
    if manifest.is_file():
        project = tomllib.loads(manifest.read_text(encoding="utf-8")).get("project", {})
        if project.get("name") == "httpdir":
            return project["version"]

    return version("httpdir")


__version__ = _version()
