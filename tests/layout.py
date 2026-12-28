from playwright.sync_api import expect

CHECK = """() => {
  const issues = new Set();
  const rect = (node) => node.getBoundingClientRect();
  const visible = (node) => node.getClientRects().length > 0;
  const label = (node) => node.id || node.className || node.tagName;

  if (document.documentElement.scrollWidth > innerWidth + 1) {
    issues.add("page overflow");
  }

  const groups = [
    ".bar", "nav", ".actions", ".page-head", ".tools", ".row", "#drop",
    ".line", ".end", ".dialog-head", "#selection", "#crumbs", ".editor",
    ".text-heading", ".position"
  ];

  for (const group of document.querySelectorAll(groups.join(", "))) {
    if (!visible(group)) continue;

    const children = [...group.children].filter(visible);
    const box = rect(group);

    for (const [index, node] of children.entries()) {
      const a = rect(node);
      if (a.left < box.left - 1 || a.right > box.right + 1) {
        issues.add(label(group) + " outside " + label(node));
      }

      for (const other of children.slice(index + 1)) {
        const b = rect(other);
        const width = Math.min(a.right, b.right) - Math.max(a.left, b.left);
        const height = Math.min(a.bottom, b.bottom) - Math.max(a.top, b.top);
        if (width > 1 && height > 1) {
          issues.add(label(node) + " overlaps " + label(other));
        }
      }
    }
  }

  const controls = [
    "button", ".filename", "#text:not(.nowrap) .note pre",
    "dialog[open]", ".sort", "#history"
  ];

  for (const node of document.querySelectorAll(controls.join(", "))) {
    if (visible(node) && node.scrollWidth > node.clientWidth + 1) {
      issues.add(label(node) + " clipped");
    }
  }

  const left = rect(document.querySelector("#all")).left;
  const tabs = [...document.querySelectorAll("nav button")].filter(visible);
  const separators = matchMedia("(width > 19.5rem)").matches;
  tabs.forEach((tab, i) => {
    const bar = getComputedStyle(tab, "::before").content !== "none";
    if (bar !== (i > 0 && separators)) issues.add("tab separator");
  });

  const head = document.querySelector("section:not([hidden]) .page-head");
  if (head) {
    const title = rect(head.querySelector("h1"));
    if (Math.abs(title.left - rect(head).left) > 1 ||
        Math.abs(title.top - rect(head).top) > 1) issues.add("heading alignment");
    const content = [...head.parentElement.children].find(node =>
      node !== head && visible(node) && rect(node).height > 0);
    const gap = parseFloat(getComputedStyle(head).marginBottom);
    if (content && Math.abs(rect(content).top - rect(head).bottom - gap) > 1)
      issues.add("heading spacing");
  }
  for (const row of document.querySelectorAll("#rows .row")) {
    if (visible(row) && Math.abs(rect(row.firstChild).left - left) > 1) {
      issues.add("checkbox alignment");
    }
  }

  return [...issues];
}"""


def check_layout(page, root):
    (root / ("long_" + "x" * 120 + ".txt")).write_text("a" * 400)
    page.evaluate("load('',true)")
    page.locator("#all").check()
    page.select_option("#sort", "-modified")
    clear = page.locator("#clear")
    clear.hover()
    expect(clear).to_have_css("background-color", "rgba(0, 0, 0, 0)")
    expect(clear).to_have_css("text-decoration-line", "underline")
    client = page.context.new_cdp_session(page)
    sizes = [
        (round(1280 / z), round(900 / z), z)
        for z in (0.5, 0.67, 0.8, 1, 1.25, 1.5, 1.75, 2, 2.5, 3, 4, 5)
    ]
    sizes.extend(
        (w, 700, 1)
        for w in (
            280,
            312,
            320,
            360,
            375,
            384,
            385,
            390,
            412,
            688,
            689,
            768,
            832,
            833,
            1024,
            1920,
        )
    )
    errors = []

    def inspect(label):
        for width, height, scale in sizes:
            client.send(
                "Emulation.setDeviceMetricsOverride",
                {
                    "width": width,
                    "height": height,
                    "deviceScaleFactor": scale,
                    "mobile": False,
                },
            )
            issues = page.evaluate(CHECK)
            if issues:
                errors.append((label, width, issues))
        client.send("Emulation.clearDeviceMetricsOverride")

    try:
        inspect("files")
        page.click("#invite")
        page.locator("#qr").evaluate("img => img.decode()")
        inspect("connect")
        page.click("#share [data-close]")
        page.click("#online")
        inspect("devices")
        page.click("#devices [data-close]")
        page.click('[data-view="text"]')
        text = "<b>plain text</b>\nhttps://example.org/" + "x" * 500
        page.fill("#message", text)
        page.press("#message", "Control+Enter")
        expect(page.locator(".note pre").first).to_have_text(text)
        expect(page.locator(".note pre b")).to_have_count(0)
        page.fill("#message", "a" * 65000)
        inspect("text")
        page.uncheck("#wrap-lines")
        inspect("text without wrapping")
        page.check("#wrap-lines")
        page.click('[data-view="activity"]')
        inspect("transfers")
    finally:
        client.detach()
    assert not errors, errors
    print(f"Layout checks passed at {len(sizes)} sizes across five views.")
