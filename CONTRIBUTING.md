# Contributing to httpdir

## Running locally

From the repository root, activate a virtual environment with Python 3.11 or newer and run

```bash
python -m pip install -e ".[dev]"
python -m httpdir --bind 127.0.0.1 --port 0 --open
```

This opens the host page on a free local port. Open the **Share** link in a private window to try the other side of a transfer.

## Tests

Run `python -m pytest -q` for the server tests. If you changed the web interface, run the browser tests too.

```bash
python -m playwright install chromium
python -m tests.browser
```

The browser tests use temporary files and save desktop and mobile screenshots in `build/`.

## Pull requests

Describe what changed and how you tested it. For bug fixes, include the steps to reproduce the issue and a regression test when practical.
