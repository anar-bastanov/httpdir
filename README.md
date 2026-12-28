# httpdir

Like `python -m http.server`, but you can send files back, share text and download selected files and folders as a ZIP.

## Requirements

* Python 3.11 or newer on the host
* Devices on the same local network

## Installation

Install from [PyPI](https://pypi.org/project/httpdir/) with `pip`.

```bash
python -m pip install httpdir
```

Alternatively, use `pipx install httpdir` or download [`httpdir.pyz`](https://github.com/anar-bastanov/httpdir/releases/latest).

## Usage

Run this in the directory you want to share.

```bash
python -m httpdir
```

For `pipx`, replace `python -m httpdir` with `httpdir`. For the portable version, use `python httpdir.pyz`.

Scan the QR code with your phone or open the **Share** link in a browser. Keep the **Host only** link private. Press `Ctrl+C` to stop sharing.

By default, uploads go to `Received` inside the shared directory, so anyone with the **Share** link can download them. Use `-d` to save them elsewhere.

```bash
# Share photos and save incoming files separately
python -m httpdir ./Photos -d ./Inbox

# Collect files without sharing any
python -m httpdir --only-upload -d ./Inbox

# Copy text between devices
python -m httpdir --only-text --open

# Share one file and stop after the first download
python -m httpdir report.pdf --only-download --once
```

For transfers without a browser, add `--authless`. Anyone who can reach the **Direct** address can use it unless you set `--pin`.

```bash
# On the host
python -m httpdir ./Photos --only-download --authless

# On another computer, replace http://HOST:PORT/ with the Direct address
curl -f "http://HOST:PORT/?zip" -o photos.zip
```

HTTP is unencrypted by default. See the [usage guide](https://github.com/anar-bastanov/httpdir/blob/main/docs/USAGE.md) for HTTPS, permissions and the full list of options.

## Development

See [CONTRIBUTING.md](https://github.com/anar-bastanov/httpdir/blob/main/CONTRIBUTING.md) for setup and tests.

## License

Copyright &copy; 2026 Anar Bastanov <br>
Licensed under the [MIT License](https://github.com/anar-bastanov/httpdir/blob/main/LICENSE).
