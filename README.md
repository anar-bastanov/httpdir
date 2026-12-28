# httpdir

Like `python -m http.server`, but you can send files back, download selected files and folders as a ZIP, and share text.

Share a file or directory on your local network. All you need on the other end is a browser.

## Requirements

* Python 3.11 or newer on the host
* Both devices on the same network

## Installation

Install from [PyPI](https://pypi.org/project/httpdir/) with `pip`.

```bash
python -m pip install httpdir
```

For an isolated installation, use `pipx install httpdir` instead.

To skip installation, download `httpdir.pyz` from [Releases](https://github.com/anar-bastanov/httpdir/releases/latest).

## Usage

From the directory you want to share, run

```bash
python -m httpdir
```

If you installed with `pipx`, use `httpdir` instead of `python -m httpdir`. For the portable version, use `python httpdir.pyz`.

On the other device, scan the QR code or open the **Share** link. Press `Ctrl+C` on the host to stop the server.

* **Files** — Preview files, upload several at once or download a selection as a ZIP.
* **Text** — Send links, commands and code snippets in either direction.
* **Transfers** — Pause, resume or cancel uploads while the tab stays open.

Uploads go to `Received` inside the shared directory by default. Use `-d` to save them elsewhere.

Use `--open` to manage connected devices and switch QR codes on the host page. Keep the **Host only** link private.

> Anyone on your network with the **Share** link can read shared text and download files in the shared directory, including uploads saved there. Use a trusted network, as HTTP is unencrypted by default.

## Examples

```bash
# Share one file and stop after it is downloaded
python -m httpdir report.pdf --only-download --once

# Share one directory and receive files in another
python -m httpdir ./shared -d ./inbox

# Accept uploads and text without sharing files
python -m httpdir --no-download -d ./photos --max-size 500M

# Exchange text and stop after 15 minutes of inactivity
python -m httpdir --only-text --open --timeout 15m
```

See `python -m httpdir --help` for all options.

## Development

Run the server tests from the repository root in a virtual environment.

```bash
python -m pip install -e ".[test]"
python -m pytest -q
```

See [CONTRIBUTING.md](https://github.com/anar-bastanov/httpdir/blob/main/CONTRIBUTING.md) for browser tests and pull requests.

## License

Copyright &copy; 2026 Anar Bastanov <br>
Licensed under the [MIT License](https://github.com/anar-bastanov/httpdir/blob/main/LICENSE).
