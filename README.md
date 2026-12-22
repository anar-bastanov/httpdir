# httpdir

Like `python -m http.server`, but you can send files back, download whole folders as a ZIP and share text.

Run it in the directory you want to share and scan the QR code with your phone. All you need on the other end is a browser.

## Requirements

* Python 3.11 or newer on the host
* Both devices on the same network

## Installation

```bash
python -m pip install httpdir
```

You can also download `httpdir.pyz` from [Releases](https://github.com/anar-bastanov/httpdir/releases/latest) and run it with `python httpdir.pyz` without installing anything else for HTTP.

## Usage

```bash
python -m httpdir
```

Or simply run `httpdir`. Use `--open` to open the host page on your computer. Keep the **Host only** link private.

If you have several network adapters, use **Connect** on the host page to switch QR codes. You can also run `httpdir --qr 192.168.1.5` with your own IP or `httpdir --qr all` to print every code.

* **Files** lets you upload multiple files, preview them and download selected files and folders as a ZIP.
* **Text** lets you send links and snippets in either direction. Turn off **Wrap lines** to scroll through long commands horizontally.
* **Transfers** shows the transfer history and lets you pause, resume or cancel uploads. Keep the tab open to resume.

By default, httpdir shares the current directory on port 8000 and creates `Received` inside it when the first upload finishes. Anyone in the session can download those files. Use `-d` to put incoming files elsewhere.

If two uploads have the same name, httpdir keeps both and adds ` (1)` to the second name. Use `--collision reject` to keep the first file or `--collision overwrite` to keep the last one to finish.

> [!WARNING]
> HTTP traffic is unencrypted. Use a trusted network and share only what you intend to make available.

## Examples

```bash
# Share one file and stop after it is downloaded
httpdir report.pdf --read-only --once

# Share one directory and receive files in another
httpdir ./shared -d ./inbox -p 9000

# Receive files without sharing any
httpdir --upload-only -d ./photos --max-size 500M

# Exchange text and stop after 15 minutes of inactivity
httpdir --text-only --open --timeout 15m

# Check the version and list all options
httpdir --version
httpdir --help
```

The terminal shows connections, transfers and errors. Use `--log-level error` for errors only, `--log-level debug` for every request or `-q` to hide activity. Press `Ctrl+C` to stop the server.

## Development

Run these commands from the repository root in a virtual environment.

```bash
python -m pip install -e ".[test]"
python -m pytest -q
```

See [CONTRIBUTING.md](https://github.com/anar-bastanov/httpdir/blob/main/CONTRIBUTING.md) for browser tests and pull requests.

## License

Copyright &copy; 2026 Anar Bastanov <br>
Licensed under the [MIT License](https://github.com/anar-bastanov/httpdir/blob/main/LICENSE).
