import io
import tempfile
import threading
import zipfile
from itertools import pairwise
from pathlib import Path

from cheroot.wsgi import Server
from playwright.sync_api import expect, sync_playwright

from httpdir.app import create_app
from httpdir.config import CHUNK, Config

from .layout import check_layout


def check_editor(page, device):
    page.click('[data-view="text"]')
    page.fill("#message", "one\n\nthree\n\nfive")

    expect(page.locator("#cursor")).to_have_text("Ln 5, Col 5")
    rows = page.locator("#numbers span")
    expect(rows).to_have_count(5)
    tops = rows.evaluate_all(
        "items => items.map(row => row.getBoundingClientRect().top)"
    )
    assert all(y > x for x, y in pairwise(tops)), tops

    text = "\n".join(f"{device} {i}\t" + "command " * 32 for i in range(80))
    page.fill("#message", text)
    page.press("#message", "Control+Enter")
    note = page.locator(".note pre").first
    expect(note).to_have_text(text)
    assert note.text_content() == text
    page.fill("#message", text)
    fields = [page.locator("#message"), note]
    for field in fields:
        field.evaluate("n => n.scrollTop = 2400")

    page.uncheck("#wrap-lines")
    for field in fields:
        width, viewport, top = field.evaluate(
            "n => [n.scrollWidth, n.clientWidth, n.scrollTop]"
        )
        assert width > viewport and 0 < top < 2400, (
            device,
            width,
            viewport,
            top,
        )

    page.check("#wrap-lines")
    for field in fields:
        assert field.evaluate(
            "n => n.scrollWidth <= n.clientWidth "
            "&& Math.abs(n.scrollTop - 2400) <= 24"
        )
    assert page.input_value("#message") == text

    page.uncheck("#wrap-lines")
    page.reload()
    page.click('[data-view="text"]')
    expect(page.locator("#wrap-lines")).not_to_be_checked()

    page.check("#wrap-lines")


def check_upload_restart(page, root, session):
    page.click('[data-view="files"]')
    payload = b"a" * CHUNK + b"end"
    attempts = []

    def remove_partial(route):
        key = route.request.url.split("/")[-1].split("?")[0]
        upload = session.uploads[key]
        assert upload.path.parent == root and upload.offset == CHUNK
        attempts.append(key)
        if len(attempts) <= 2:
            upload.path.unlink()
        route.continue_()

    page.route(f"**/uploads/*?offset={CHUNK}", remove_partial)
    page.set_input_files(
        "#fileInput",
        {"name": "restart.txt", "mimeType": "text/plain", "buffer": payload},
    )
    page.click("#queue")
    resume = page.get_by_role("button", name="Resume")
    expect(resume).to_be_visible(timeout=15000)
    assert len(set(attempts)) == 2
    assert not (root / "restart.txt").exists()
    resume.click()
    expect(page.locator(".job")).to_have_count(0, timeout=15000)
    assert (root / "restart.txt").read_bytes() == payload


def check_tab_focus(page):
    page.press('[data-view="files"]', "Tab")
    tab = page.locator('[data-view="text"]')
    expect(tab).to_be_focused()
    expect(tab).to_have_css("outline-style", "none")
    expect(tab).to_have_css("text-decoration-line", "underline")


def check_dialog_dismissal(pc):
    for trigger, selector in [("#invite", "#share"), ("#online", "#devices")]:
        dialog = pc.locator(selector)
        pc.click(trigger)
        dialog.locator("strong").first.click()
        expect(dialog).to_be_visible()
        pc.keyboard.press("Escape")
        expect(dialog).to_be_hidden()

        pc.click(trigger)
        box = dialog.bounding_box()
        pc.mouse.move(box["x"] + 25, box["y"] + 25)
        pc.mouse.down()
        pc.mouse.move(3, 3)
        pc.mouse.up()
        expect(dialog).to_be_visible()
        pc.mouse.click(3, 3)
        expect(dialog).to_be_hidden()


def check_network_picker(pc, session):
    pc.click("#invite")
    pc.locator("#qr").evaluate("img => img.decode()")
    expect(pc.locator("#link")).to_have_text(session.urls[0])
    expect(pc.locator("#network option").last).to_contain_text(
        "Wireless adapter"
    )
    pc.select_option("#network", "1")
    pc.locator("#qr").evaluate("img => img.decode()")
    expect(pc.locator("#qr")).to_have_attribute("src", "qr?index=1")
    expect(pc.locator("#link")).to_have_text(session.urls[1])
    pc.click("#share [data-close]")


def check_downloads(phone):
    phone.fill("#search", "notes")
    expect(phone.locator(".entry")).to_have_count(1)
    phone.fill("#search", "")
    phone.check('#rows input[aria-label="Select Photos"]')
    phone.check('#rows input[aria-label="Select Travel notes.txt"]')

    with phone.expect_download() as event:
        phone.click("#zip")
    with zipfile.ZipFile(
        io.BytesIO(event.value.path().read_bytes())
    ) as archive:
        assert set(archive.namelist()) == {
            "Photos/",
            "Photos/other.txt",
            "Travel notes.txt",
        }

    phone.click("#clear")
    phone.locator(".entry").filter(has_text="Travel notes").click()
    preview = phone.locator("#media pre")
    expect(preview).to_have_text("Itinerary")
    assert (
        preview.bounding_box()["y"]
        == phone.locator("#media").bounding_box()["y"]
    )
    phone.touchscreen.tap(3, 3)
    expect(phone.locator("#preview")).to_be_hidden()
    expect(phone.locator("#media pre")).to_have_count(0)
    phone.locator(".entry").filter(has_text="Travel notes").click()
    phone.keyboard.press("Escape")
    expect(phone.locator("#preview")).to_be_hidden()
    phone.locator(".entry").filter(has_text="Photos").click()
    expect(phone.locator("#rows .entry")).to_have_count(1)
    phone.click("#crumbs button:first-child")


def check_resume(phone, root, session):
    phone.route(
        f"**/uploads/*?offset={CHUNK}", lambda route: route.abort(), times=1
    )
    phone.set_input_files(
        "#fileInput",
        [
            {
                "name": "a.txt",
                "mimeType": "text/plain",
                "buffer": b"a" * 4500000,
            },
            {"name": "b.txt", "mimeType": "text/plain", "buffer": b"b"},
        ],
    )

    phone.click("#queue")
    expect(phone.locator('[aria-label="Resume"]')).to_be_visible()
    assert any(u.offset == CHUNK for u in session.uploads.values())
    phone.click('[aria-label="Resume"]')
    expect(phone.locator(".job")).to_have_count(0, timeout=15000)

    phone.click('[data-view="files"]')
    expect(phone.locator("#rows .entry")).to_have_count(7, timeout=15000)
    assert (root / "a.txt").read_bytes() == b"a" * 4500000
    assert (root / "b.txt").read_bytes() == b"b"


def check_text_exchange(pc, phone):
    phone.click('[data-view="text"]')
    phone.fill(
        "#message", "https://docs.python.org/3/library/http.server.html"
    )
    phone.evaluate("""() => {
        document.querySelector('#composer').requestSubmit();
        document.querySelector('#composer').requestSubmit();
    }""")

    expect(pc.locator("#unread")).to_be_visible(timeout=9000)
    pc.click('[data-view="text"]')
    expect(pc.locator("#unread")).to_be_hidden()
    expect(pc.locator(".note pre")).to_have_text(
        "https://docs.python.org/3/library/http.server.html"
    )

    pc.fill("#message", "python -m http.server 8000")
    pc.screenshot(path="build/text.png", full_page=True)
    phone.screenshot(path="build/text-mobile.png", full_page=True)
    pc.click(".note .actions button:first-child")
    expect(pc.locator(".note .actions button:first-child")).to_have_text(
        "Copied"
    )


def check_host_controls(pc):
    pc.click("#online")
    expect(pc.locator("#peers button")).to_have_text("Block IP")
    pc.click("#devices [data-close]")

    pc.click("#theme")
    pc.click('[data-view="activity"]')
    expect(pc.locator("#activity h2")).to_have_count(0)
    expect(pc.locator("#history .line")).to_have_count(4)
    pc.screenshot(path="build/transfers.png", full_page=True)


def check_message_history(pc):
    pc.click('[data-view="text"]')
    pc.fill("#message", "🌐")
    expect(pc.locator("#characters")).to_contain_text("1 / ")
    expect(pc.locator("#cursor")).to_have_text("Ln 1, Col 2")
    pc.click("#send")
    note = pc.locator(".note").first
    expect(note.locator("pre")).to_have_text("🌐")
    pc.once("dialog", lambda dialog: dialog.accept())
    note.get_by_role("button", name="Delete message").click()
    pc.click('[data-view="activity"]')
    history = pc.locator("#history .line")
    expect(history.first).to_contain_text("Removed")
    expect(history.nth(1)).to_contain_text("Sent")
    for row in (history.first, history.nth(1)):
        expect(row.locator(":scope > .sub")).to_have_text("1 character")


def check_two_tabs(phone, session, root, errors):
    tab = phone.context.new_page()
    tab.on("pageerror", errors.append)
    tab.goto(session.urls[0])

    phone.click('[data-view="files"]')
    expect(tab.locator(".entry")).to_have_count(7)

    for page, payload in [(phone, b"first"), (tab, b"second")]:
        page.set_input_files(
            "#fileInput",
            {"name": "twice.txt", "mimeType": "text/plain", "buffer": payload},
        )
    expect(tab.locator(".entry")).to_have_count(9, timeout=12000)
    assert {f.read_bytes() for f in root.glob("twice*.txt")} == {
        b"first",
        b"second",
    }


def exercise(root):
    (root / "Photos").mkdir()
    (root / "Photos" / "other.txt").write_text("hello")
    (root / "Travel notes.txt").write_text("Itinerary")
    for filename, size in [
        ("Summer trip.mp4", 137350144),
        ("Project outline.pdf", 2012200),
        ("Images.zip", 12733645),
    ]:
        with (root / filename).open("wb") as f:
            f.truncate(size)

    app = create_app(Config(root, root, pin="4321"))
    session = app.extensions["httpdir"]
    server = Server(("127.0.0.1", 0), app)
    server.prepare()
    worker = threading.Thread(target=server.serve, daemon=True)
    worker.start()

    base = f"http://127.0.0.1:{server.bind_addr[1]}"
    session.urls = [base + session.share_path]
    session.urls.append(session.urls[0].replace("127.0.0.1", "192.0.2.10"))
    session.networks = {
        "127.0.0.1": "Loopback",
        "192.0.2.10": "Wireless adapter",
    }

    try:
        with sync_playwright() as p:
            edge = Path(
                "C:/Program Files (x86)/Microsoft/Edge/Application/msedge.exe"
            )
            b = p.chromium.launch(
                executable_path=edge if edge.exists() else None, headless=True
            )
            pc = b.new_page(viewport={"width": 1240, "height": 850})
            mobile = b.new_context(
                viewport={"width": 390, "height": 844},
                is_mobile=True,
                has_touch=True,
                accept_downloads=True,
            )
            phone = mobile.new_page()
            phone.add_init_script(
                "delete HTMLDialogElement.prototype.closedBy"
            )
            errors = []
            for page in (phone, pc):
                page.set_default_timeout(6000)
                page.on("pageerror", errors.append)

            pc.goto(base + session.host_path)
            phone.goto(base + session.share_path)
            phone.fill("#pin", "4321")
            phone.click("#unlock button")
            for page, label in [(pc, "desktop"), (phone, "mobile")]:
                expect(page).to_have_title("httpdir")
                expect(page.get_by_role("img", name="httpdir")).to_have_text(
                    "http://dir"
                )
                expect(page.locator("#rows .entry")).to_have_count(5)
                assert page.evaluate(
                    "document.documentElement.scrollWidth<=innerWidth"
                )
                page.screenshot(path=f"build/{label}.png", full_page=True)
                check_tab_focus(page)

            check_dialog_dismissal(pc)
            check_network_picker(pc, session)
            check_downloads(phone)
            check_resume(phone, root, session)
            check_text_exchange(pc, phone)
            check_host_controls(pc)
            check_message_history(pc)
            check_two_tabs(phone, session, root, errors)

            pc.click('[data-view="files"]')
            check_layout(pc, root)
            check_editor(pc, "desktop")
            check_editor(phone, "phone")
            check_upload_restart(phone, root, session)
            assert not errors, errors
            b.close()
            print("Browser checks passed")
    finally:
        server.stop()
        worker.join(3)
        session.sweep(True)


if __name__ == "__main__":
    Path("build").mkdir(exist_ok=True)
    with tempfile.TemporaryDirectory() as folder:
        exercise(Path(folder))
