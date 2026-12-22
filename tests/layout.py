"""Responsive layout regression checks for the Chromium browser suite."""

from playwright.sync_api import expect

# Check visible sibling rectangles as well as page overflow. Text inside a
# textarea and tall previews can scroll independently by design.
CHECK = """() => {
  const issues = [];
  const rect = node => node.getBoundingClientRect();
  const visible = node => !!node.getClientRects().length;
  const label = node => node.id || node.className || node.tagName;
  if (document.documentElement.scrollWidth > innerWidth + 1) issues.push("page overflow");
  for (const group of document.querySelectorAll(
    '.bar, nav, .actions, .page-head, .tools, .row, #drop, .line, .end, .dialog-head, #selection, #crumbs, .editor, .text-heading, .position'
  )) {
    if (!visible(group)) continue;
    const children = [...group.children].filter(visible);
    const box = rect(group);
    for (const [i, node] of children.entries()) {
      const r = rect(node);
      if (r.left < box.left-1 || r.right > box.right+1) issues.push(label(group)+' outside '+label(node));
      for(const other of children.slice(i+1)) {
        const o = rect(other);
        if (Math.min(r.right,o.right)-Math.max(r.left,o.left)>1 &&
            Math.min(r.bottom,o.bottom)-Math.max(r.top,o.top)>1)
          issues.push(label(group)+' collision '+label(node)+' '+label(other));
      }
    }
  }
  for(const node of document.querySelectorAll('button, .filename, #text:not(.nowrap) .note pre, dialog[open], .sort, #history')) {
    if(visible(node) && node.scrollWidth > node.clientWidth+1) issues.push(label(node)+' clipped');
  }
  for (const item of document.querySelectorAll('#rows .row')) {
    if(!visible(item)) continue;
    if(Math.abs(rect(item.firstChild).left - rect(document.querySelector('#all')).left)>1)
      issues.push('checkbox alignment');
  }
  return [...new Set(issues)];
}"""


def check_layout(page, root):
    (root / ("long_" + "x" * 120 + ".txt")).write_text("a" * 400)
    page.evaluate("load('',true)")
    page.locator("#all").check()
    page.select_option("#sort", "-modified")
    client = page.context.new_cdp_session(page)
    # Match browser zoom by changing the CSS viewport and pixel ratio together.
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
