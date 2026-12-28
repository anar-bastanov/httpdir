# Using httpdir

Run httpdir on the computer that holds the files or will receive them. Only the host needs Python. Other devices can use a browser or an HTTP client such as `curl`.

[Start a session](#start-a-session) · [Browser](#browser) · [Permissions](#permissions) · [Files and folders](#files-and-folders) · [Text](#text) · [Direct transfers](#direct-transfers) · [PIN and HTTPS](#pin-and-https) · [Networks and QR codes](#networks-and-qr-codes) · [Stopping the server](#stopping-the-server) · [Logs](#logs) · [Troubleshooting](#troubleshooting)

## Start a session

```bash
python -m httpdir
```

This shares the current directory on port 8000 until you press `Ctrl+C`. By default, guests can download files, upload to `Received` and exchange text.

| Installation on the host | Command to use throughout this guide |
| --- | --- |
| `python -m pip install httpdir` | `python -m httpdir` with the same Python interpreter |
| `pipx install httpdir` | `httpdir` |
| [Download `httpdir.pyz`](https://github.com/anar-bastanov/httpdir/releases/latest) | `python httpdir.pyz` using the path to the downloaded file |

All three take the same arguments and require Python 3.11 or newer. Use `-h` or `--help` for a summary and `-v` or `--version` for the version. A positional argument always names a file or directory, even one named `version`. Use `--` before a name starting with a dash.

### Which address should I use?

| Terminal label | Who uses it | What it opens |
| --- | --- | --- |
| **Share** | Anyone you invite | The web app. The QR code contains this link. |
| **Host only** | You | The web app with device controls, QR codes and session-wide history. Keep this link private. |
| **Direct** | HTTP clients | Files, directory listings, ZIPs and text. Appears only with `--authless`. |

Share and Host links change each time you start the server. The Direct address depends only on the protocol, address and port. If you reuse those, an old Direct URL can reach a new share.

Use a trusted network. The default connection is unencrypted HTTP. See [PIN and HTTPS](#pin-and-https) to restrict access and encrypt traffic.

## Browser

Scan the QR code with your phone or open **Share** in a browser. Use `--open` to open the host page on the computer running httpdir.

### Download files and folders

In **Files**, open a folder to browse it. Click a filename to preview supported images, audio, video, PDFs and text. Text previews show up to 1 MiB. Clicking an unsupported file starts a download. Use the download button beside a file to save the original or beside a folder to download it recursively as a ZIP.

The ZIP button above the list changes with your selection.

| Button | Contents |
| --- | --- |
| **Download ZIP** | The current folder and its contents |
| **ZIP results** | Items matching the current search, including the contents of matching folders |
| **ZIP selected** | Checked files and folders, including selections made in other folders |

Search matches names in the current folder. Checking the top box selects the visible results. An explicit selection takes priority over a search. Use **Clear selection** to return to the current folder or results.

For example, check `report.pdf`, open `Photos`, check two pictures and choose **ZIP selected**. The archive keeps their relative paths. Selecting both a folder and a file inside it includes the file once.

### Upload files and folders

Choose **Upload files**, **Upload folder** or drop files onto the Files tab. Folder uploads preserve the paths of the files your browser supplies. Empty folders have no files to send.

Uploads always go to the host's [destination](#files-and-folders), even when you're browsing a subfolder. In **Transfers**, you can pause, resume, retry or cancel a browser upload. Keep the tab open. Reloading the page loses its queue.

The browser sends up to three files at a time in 4 MiB chunks. Inactive partial uploads expire after an hour. If the partial file disappears during a transfer, the browser tries to restart that file once. Stopping the server discards unfinished uploads. To remove a completed file, use the host's file manager.

### Manage a session

On the host page, **Connect** shows the QR code and a copyable Share link. If there are several network addresses, pick one from the menu.

Open the device count to see connected browsers. A browser counts as online if it checked for updates in the last 20 seconds. Closing a tab can take that long to register. Tabs sharing a browser session count together.

**Block IP** disconnects guests at that address and denies further requests from it, including Direct requests. Devices sharing an IP are affected together. **Allow** lets them reconnect. Blocks last for this session.

**Transfers** shows the host the last 100 events across the session. Guests see their own events from that history. It records file sizes for uploads and downloads, and character counts for sent and deleted messages. Direct clients appear as **Direct** without adding a browser to the online count. Restarting clears the history and leaves completed files on disk.

## Permissions

The same permissions apply to the web app and Direct requests. Choose one `--only-*` flag to enable a single feature, or disable features individually.

| Option | List, preview, download and ZIP | Upload | Read and send text |
| --- | :---: | :---: | :---: |
| Default | Yes | Yes | Yes |
| `--no-download` | No | Yes | Yes |
| `--no-upload` | Yes | No | Yes |
| `--no-text` | Yes | Yes | No |
| `--only-download` | Yes | No | No |
| `--only-upload` | No | Yes | No |
| `--only-text` | No | No | Yes |

Two different `--no-*` flags leave one feature enabled. For example, `--no-upload --no-text` is equivalent to `--only-download`. Repeated flags, multiple `--only-*` flags, mixing the two families and disabling all three features are errors.

```bash
# Collect photos and let people send captions without browsing other uploads
python -m httpdir --no-download -d ./Inbox

# Share handouts and let people send questions
python -m httpdir ./Handouts --no-upload

# Exchange files in both directions with no message board
python -m httpdir ./Shared --no-text
```

`--no-download` still lets everyone read shared text. Use `--only-upload` for a file inbox with no listing or messages.

## Files and folders

The **source** is what guests can download. The **destination** is where incoming files land. Relative paths on the command line start in the directory where you ran httpdir.

| Argument | Behavior |
| --- | --- |
| `PATH` or `-s PATH`, `--source PATH` | Share a directory or a single file. Defaults to the current directory. Use either the positional path or the option. |
| `-d DIR`, `--destination DIR` | Save uploads here. Defaults to `Received` inside a shared directory or beside a shared file. |
| `--hidden` | Include hidden files and folders and allow uploads with hidden names. |
| `--max-size SIZE` | Limit each uploaded file. The default `0` sets no user-defined limit. |
| `--collision MODE` | Handle existing names with `rename` (default), `reject` or `overwrite`. |

### Where uploads become visible

| Command | What guests can download |
| --- | --- |
| `python -m httpdir ./Shared` | Everything eligible under `Shared`, including completed uploads under `Received` |
| `python -m httpdir ./Shared -d ./Shared` | New uploads alongside existing files at the root |
| `python -m httpdir ./Shared -d ./Inbox` | Files in `Shared`. The sibling `Inbox` stays outside the listing and ZIPs. |
| `python -m httpdir report.pdf` | Just `report.pdf`. Uploads still go to a sibling `Received` directory. |

The destination can overlap the source. A file saved under a shared directory becomes available at its path there if downloads are enabled. Saving outside the source is useful when several people contribute files privately.

A download source must exist. The destination can be new. httpdir stages each upload in a temporary file and creates missing destination directories when it saves the completed file. If you delete an empty destination between transfers, the next upload can recreate it.

### Size and name conflicts

Sizes are whole bytes or use binary multiples. `500M`, `500MB` and `500MiB` all mean 500 × 1024² bytes. The same forms work with `K`, `G` and `T`. The limit applies to each file in a folder and leaves downloads and ZIPs unaffected.

```bash
python -m httpdir --only-upload -d ./Submissions --collision reject --max-size 50M
```

| Mode | Two clients upload `report.pdf` |
| --- | --- |
| `rename` | Both files are saved. The later one gets an available numbered name. |
| `reject` | The first file saved keeps the name. A conflicting upload fails with `409`. |
| `overwrite` | The last successful save replaces the file, including an existing file you shared. |

These rules also apply across tabs and servers writing to the same directory. Each file is published separately, so a conflict in a folder upload leaves completed files in place. With `overwrite`, choose the destination carefully if it contains originals.

### Paths and exclusions

* Explicit source and destination paths resolve symbolic links at startup. Inside those directories, httpdir skips symbolic links, Windows reparse points and special files. If the default `Received` is a link, specify the intended destination with `-d`.
* Hidden entries include names beginning with a dot and files marked hidden or system on Windows. `--hidden` keeps the other exclusions in effect.
* The configured message store, certificate and key are excluded from listings, downloads, ZIPs and upload targets. Internal temporary names are reserved.
* Use relative paths with `/` in requests. Empty components, `.`, `..`, backslashes, colons and control characters are invalid. Uploads must use portable names, so avoid Windows device names, trailing spaces or dots, and the characters `< > " | ? *`.
* ZIPs stream from disk. They preserve folders, omit excluded entries and avoid duplicating nested selections. Keep the source files in place until the download finishes.

## Text

Open **Text**, paste a message and choose **Send**, `Ctrl+Enter` or `Cmd+Enter`. **Wrap lines** changes how the editor and messages display long lines. **Copy** preserves the original text.

Everyone with text access can read the latest 100 messages. Each must contain nonblank UTF-8 text of up to 65,536 characters. Browser users can delete their own messages for everyone. The host can delete any message.

```bash
python -m httpdir --only-text --open --messages ./notes.json
```

Messages normally disappear on shutdown. `--messages FILE` saves the latest 100 to a dedicated JSON file and reloads them next time. Use a new path or an existing httpdir message store. A new session with that file shares its saved messages with the new guests.

`--messages` requires text sharing. Give each running server its own message file. If you edit, replace or remove it during a session, restart the server before sending or deleting messages. The message file, TLS certificate and key must have distinct paths and cannot be the source or destination itself.

## Direct transfers

Start the host with `--authless` to accept requests without a browser session alongside the web app. A configured PIN and all transfer permissions still apply.

```bash
python -m httpdir ./Shared -d ./Inbox --authless
```

On another device, replace `http://HOST:PORT/` with the printed **Direct** address. Use `curl.exe` in Windows PowerShell if `curl` is an alias. Appending a filename to a Share link won't create a download link.

Names such as `s`, `host` and `text` work as ordinary file paths. For example, `GET /text` downloads a file named `text`. `GET /?text` requests the latest message. Combining `?text` with a file path or ZIP selection returns `400`.

### List and download

```bash
# List the root and a subfolder
curl -f http://HOST:PORT/
curl -f http://HOST:PORT/docs/

# Save a file under its original name
curl -fO http://HOST:PORT/docs/report.pdf

# Save a file under a different name
curl -f "http://HOST:PORT/Photos/Day%201.jpg" -o day-1.jpg
```

| Share | Response to `GET /` |
| --- | --- |
| Directory with downloads enabled | JSON listing |
| Single file with downloads enabled | The file itself |
| Text alone | Latest message, or `204` when empty |
| Uploads with or without text, downloads disabled | `403`. Use `GET /?text` if text is enabled. |

Each listing entry includes `name`, `folder`, `size` in bytes, `modified` in milliseconds since the Unix epoch, and a URL-encoded `url` starting with `/`. Append that path to the server's scheme, host and port. Folder URLs end in `/`. A trailing slash on a file path gives `404`.

Use `HEAD` to inspect a file or `Range` to request part of one. For example, after an interrupted download, resume from the size of the local file if the source hasn't changed.

```bash
curl -I http://HOST:PORT/docs/report.pdf
curl -fC - -o report.pdf http://HOST:PORT/docs/report.pdf
```

### Download a ZIP

```bash
# The entire share
curl -f "http://HOST:PORT/?zip" -o shared.zip

# A folder and everything in it
curl -f "http://HOST:PORT/Photos/?zip" -o photos.zip

# Selected paths from different folders
curl -f "http://HOST:PORT/?zip=Photos&zip=docs/report.pdf" -o selection.zip
```

Use `?zip` on the folder you want, or repeat `zip=PATH` at the root. All selected paths are relative to the source. Quote URLs containing `&` so the shell passes the entire selection to `curl`. Encode spaces as `%20` and literal `+` in query values as `%2B`. ZIP downloads stream as they're built. Restart an interrupted ZIP from the beginning.

### Upload

```bash
# Save as Inbox/photo.jpg
curl -f -T photo.jpg http://HOST:PORT/

# Choose the remote path, creating subfolders as needed
curl -f -T photo.jpg http://HOST:PORT/Trip/cover.jpg
```

`curl -T` sends a `PUT` and appends the local filename when the URL ends in `/`. Each request sends one complete file with a known `Content-Length`. Partial PUTs with `Content-Range` are rejected. Retry an interrupted upload from the beginning.

A successful upload returns `201` with the saved path relative to the destination and the number of bytes received. Check `saved` if a name conflict could have renamed the file.

```json
{"saved":"Trip/cover.jpg","offset":2048}
```

### Send and read text

```bash
curl -f --data-binary "Ready" http://HOST:PORT/
curl -f --data-binary "@notes.txt" http://HOST:PORT/
curl -f "http://HOST:PORT/?text"
```

`POST /` sends the raw UTF-8 request body as one message. The second command sends the contents of `notes.txt`, including line breaks. Use `-T` instead to transfer the file itself. `GET /?text` returns the newest message as plain text, or `204` if there are no messages. The browser shows the full message list.

## PIN and HTTPS

These three switches control different parts of a connection.

| Options | Browser guest | Direct client |
| --- | --- | --- |
| Default | Share link | Disabled |
| `--pin 0123` | Share link and PIN | Disabled |
| `--authless` | Share link | Server address |
| `--authless --pin 0123` | Share link and PIN | Server address and HTTP Basic password |

HTTPS works with every row. It encrypts the connection. A PIN controls access. Plain HTTP sends both credentials and content without encryption.

### Enter a PIN

`--pin` accepts 4 to 12 digits. The browser prompts when a guest joins and remembers the session in a cookie. The Host only link grants host access directly.

For Direct requests use [`curl -u httpdir`](https://curl.se/docs/manpage.html#-u) and enter the PIN at the password prompt. The username is arbitrary. Each request needs the password, including requests for uploads, text and ZIPs.

```bash
# Host
python -m httpdir --authless --pin 0123 --https

# Client, after verifying the temporary certificate below
curl --cacert httpdir.pem -u httpdir https://HOST:PORT/
```

Enter `0123` including the leading zero. Omit `-u httpdir` when the host has no PIN.

### Wrong PINs

`--pin-limit` requires `--pin`. By default, five wrong PINs from one IP in a rolling minute trigger a temporary lockout. Use `--pin-limit 3` for three per minute or `--pin-limit 3/2m` for three in two minutes. Both values must be positive. The window uses the same [time units](#stopping-the-server) as `--timeout`.

Browser and Direct clients at the same IP share the count. Missing credentials don't count. A successful check clears it. At the limit, even a correct PIN returns `429` until the oldest failure expires. The `Retry-After` header gives the wait in seconds.

### Temporary certificate

`--https` generates a self-signed certificate covering `localhost` and the IP addresses for this session. It expires after two days and changes on restart. Regular installations include `cryptography`. For `httpdir.pyz`, install it with `python -m pip install cryptography` or provide an existing certificate.

Browsers and `curl` may reject the certificate because its issuer is unknown. Compare its SHA-256 fingerprint with the one printed by the host before trusting it.

For `curl`, one way to get the public certificate is to save the following as `verify.py` in an empty directory on a client with Python. Run `python verify.py HOST PORT` using the host and port from the Direct address.

```python
import hashlib
import ssl
import sys
from pathlib import Path

host, port = sys.argv[1:]
pem = ssl.get_server_certificate((host, int(port)), timeout=5)
der = ssl.PEM_cert_to_DER_cert(pem)
print(hashlib.sha256(der).digest().hex(":"))
Path("httpdir.pem").write_text(pem, encoding="ascii")
```

Only use `--cacert httpdir.pem` if the entire fingerprint matches. Repeat after each restart. This trusts the certificate for that command alone.

### Existing certificate

```bash
python -m httpdir --cert server.pem --key server.key --authless
```

Supply both files. They enable HTTPS automatically and take precedence over `--https`. Keep the private key on the host. Connect using a hostname or IP covered by the certificate. For a private CA, give `curl` its public CA certificate with `--cacert`. Omit that option when the issuer is already trusted.

## Networks and QR codes

| Option | Default | What it changes |
| --- | --- | --- |
| `-b`, `--bind ADDRESS` | `0.0.0.0` | Listen on all IPv4 interfaces, a specific local IPv4 address or a hostname resolving to one. |
| `-p`, `--port PORT` | `8000` | Choose a port from 1 to 65535. Use `0` to let the OS choose a free one. |
| `--qr IP`, `--qr all`, `--qr none` | First listed address | Print a terminal QR code for a listed IPv4 address, show all codes or hide them. Links and the Connect menu remain available. |
| `--open` | Off | Launch the host page in the default browser. |

The terminal labels each QR code with its IP. httpdir skips adapters the OS reports as disconnected and puts link-local addresses last. Among the remaining addresses it prefers the system's default route. If no network address is available it falls back to `127.0.0.1`.

A laptop can use Ethernet for its default route while a phone connects to its hotspot. In that case choose the hotspot address in **Connect** or use `--qr all`. Changing the QR code only changes the link you show. Use `--bind` to restrict where the server listens.

```bash
# Choose a network on the host page and use a free port
python -m httpdir --open --qr none -p 0

# Try the web app on this computer alone
python -m httpdir -b 127.0.0.1 --open
```

You can run several servers in the same directory. Give each a free listening address and port, and a different `--messages` file if you save text. They have independent sessions and histories. Files written under a common source may appear in all of them.

## Stopping the server

Without `--once` or `--timeout`, the server runs until you stop it. Closing a browser tab leaves the host running.

* `--once` stops after the first completed download, ZIP, upload or sent message across all clients. A ZIP counts as one download. Browsing, previews, text reads and `HEAD` requests leave the session open. A byte range covering only part of a file doesn't count, even if it reaches the end.
* `--timeout TIME` stops after inactivity. Use whole seconds or append `s`, `m`, `h` or `d`. For example, `90` and `90s` are equivalent. The default `0` disables the timer. Background browser refreshes don't keep the share alive. An active transfer can finish.
* Combine them to close the share after one transfer or after a period of inactivity, whichever comes first.

```bash
# Wait up to 15 idle minutes for someone to download the report
python -m httpdir report.pdf --only-download --once --timeout 15m

# Receive one file with a size limit
python -m httpdir --only-upload -d ./Inbox --max-size 100M --once
```

For a one-time download use `--only-download` as well as `--once`. Otherwise someone sending text or uploading a file can end the session first. In a one-transfer session the browser accepts one file at a time and hides folder uploads. With `--only-text --once`, sending a message ends the session before another client can fetch it. Use `--messages` to keep the message on the host.

## Logs

The host terminal shows request times, client IPs, HTTP statuses, methods and activity. Successful downloads and previews include the relative path. ZIP requests show up to three selected paths and the number of additional selections. A failure before path lookup may show only the operation.

```text
12:03:10  192.168.1.24  200 GET  Direct download 'docs/report.pdf'
12:03:12  192.168.1.24  404 GET  direct
```

| Option | Output |
| --- | --- |
| `--log-level info` | Default. Connections, browser counts, navigation, transfers and errors |
| `--log-level error` | Errors, including rejected requests |
| `--log-level debug` | Every request, including routine browser polling |
| `-q`, `--quiet` | No activity logs. Startup links and notices still print. |

Choose a log level or quiet mode. Neither setting changes the Transfers tab. Message logs show lengths instead of message bodies. The terminal still contains private startup links.

In a terminal, labels are bold, links and client IPs are cyan, times are dim and errors are red. Only the terminal theme's own colors are used, so the text stays readable on its background. Output written to a file or pipe is never colored.

| Option | Output |
| --- | --- |
| `--color auto` | Default. Color only in a terminal. A non-empty `NO_COLOR` turns it off, and a non-empty `FORCE_COLOR` turns it on. |
| `--color never` | Plain text, whatever the environment says |
| `--color always` | Color even when output is redirected, e.g. to `less -R` |

## Troubleshooting

| Symptom | Check |
| --- | --- |
| No request appears at `--log-level debug` | Check the network, chosen adapter, address, port and protocol. Try the same Share link in another browser. Check local network permissions, guest Wi-Fi isolation and the host firewall. |
| The page works only on the host | `127.0.0.1` and `localhost` refer to the device opening the link. Use a listed LAN address on other devices. |
| The port is busy | Stop the other server or use `-p 0` and copy the new address. |
| `curl` gets HTML or an invalid link | Start with `--authless` and use the Direct address. Use the current Share link in browsers. |
| `curl: (60)` | [Certificate verification](https://curl.se/docs/sslcerts.html) failed before HTTP. Check the hostname, certificate and fingerprint. |
| Uploaded files are missing from the listing | Check the **Receiving** path on the host, download permissions, hidden names and whether you're sharing a single file. |
| A message file is locked | Another server may be using it. Choose a different file or stop that server. |

### HTTP responses

Use `curl -i --fail-with-body` to inspect the headers and error message while returning a nonzero exit code on HTTP errors. For downloads, `-f` avoids saving an HTTP error body as the requested file.

| Status | Meaning |
| --- | --- |
| `200` / `206` | Successful read or requested byte range |
| `201` | Direct upload or message accepted |
| `204` | No message to read |
| `400` | Invalid path, malformed selection, invalid text or unsupported upload format |
| `401` | Missing or incorrect PIN, or a missing browser session |
| `403` | Disabled operation, blocked IP or denied access |
| `404` | Missing or excluded path, invalid link or Direct access disabled |
| `409` | Name conflict, changed upload state or competing transfer with `--once` |
| `410` | Lost partial upload or a one-transfer session that has just finished |
| `411` | Direct upload missing a known length |
| `413` | Upload or request body too large |
| `415` | Unsupported preview format |
| `416` | Byte range outside the file |
| `429` | PIN limit reached or too many pending uploads or ZIP requests |
| `507` | File operation failed. Check available space, names and the destination. |
