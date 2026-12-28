"use strict";
const $ = (s) => document.querySelector(s);
const $$ = (s) => [...document.querySelectorAll(s)];
const paths = {
  qr: "M3 3h6v6H3zM15 3h6v6h-6zM3 15h6v6H3zM14 14h3v3h4m-7 0v4h3m4 0h.1m0-7h-.1",
  down: "M6 9l6 6 6-6",
  folder: "M2 7V6a2 2 0 0 1 2-2h5l3 3h8a2 2 0 0 1 2 2v9a2 2 0 0 1-2 2H4a2 2 0 0 1-2-2Z",
  file: "M14 2H6a2 2 0 0 0-2 2v16a2 2 0 0 0 2 2h12a2 2 0 0 0 2-2V8z M14 2v6h6",
  image:
    "M5 3h14a2 2 0 0 1 2 2v14a2 2 0 0 1-2 2H5a2 2 0 0 1-2-2V5a2 2 0 0 1 2-2ZM3 18l5-5 3 3 5-6 5 5M10 8a1.5 1.5 0 1 1-3 0 1.5 1.5 0 0 1 3 0Z",
  video: "M4 5h10q2 0 2 2v10q0 2-2 2H4q-2 0-2-2V7q0-2 2-2Zm12 5 6-4v12l-6-4",
  audio: "M9 18V5l11-2v13M9 18a3 3 0 1 1-6 0 3 3 0 0 1 6 0ZM20 16a3 3 0 1 1-6 0 3 3 0 0 1 6 0Z",
  zip: "M3 4h18v5H3zM5 9v11h14V9m-9 4h4",
  chat: "M4 3h16q1 0 1 2v11q0 2-2 2H9l-6 4V5Q3 3 4 3M8 9h8m-8 4h5",
  activity: "M3 7h18l-4-4m4 14H3l4 4",
  moon: "M20 15A9 9 0 0 1 9 3a9 9 0 1 0 11 12Z",
  sun: "M17 12a5 5 0 1 0-10 0 5 5 0 1 0 10 0M12 1v2m0 18v2M1 12h2m18 0h2M4 4l2 2m12 12 2 2M4 20l2-2M18 6l2-2",
  search: "M17 10a7 7 0 1 1-14 0 7 7 0 1 1 14 0m-2 5 6 6",
  sort: "M7 21V3L3 7m14-4v18l4-4",
  download: "M12 3v12m-5-5 5 5 5-5M4 15v4q0 2 2 2h12q2 0 2-2v-4",
  plus: "M12 4v16M4 12h16",
  close: "M6 6l12 12M6 18 18 6",
  next: "M9 6l6 6-6 6",
  send: "M2 10 22 2 14 22l-3-9-9-3m9 3L22 2",
  copy: "M8 8h13v13H8zM4 15H3V3h12v1",
  remove: "M3 6h18M9 6V3h6v3M6 6l1 15h10l1-15m-7 4v7m4-7v7",
  pause: "M8 5v14M16 5v14",
  play: "M6 4v16l14-8Z",
  check: "M4 12l5 5L20 6",
  upload: "M12 16V3m-5 5 5-5 5 5M4 15v4q0 2 2 2h12q2 0 2-2v-4",
};

paths.text = paths.file + "M8 12h8M8 16h6";
const svg = (name) =>
  '<svg aria-hidden="true" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.7" stroke-linecap="round" stroke-linejoin="round"><path d="' +
  paths[name] +
  '"/></svg>';
$$("[data-icon]").forEach((i) => (i.innerHTML = svg(i.dataset.icon)));

function el(tag, cls = "", label) {
  const node = document.createElement(tag);
  node.className = cls;
  if (label !== undefined) node.textContent = label;
  return node;
}

function button(label, click, icon) {
  const b = el("button", icon ? "icon" : "", label);
  if (icon) {
    b.innerHTML = svg(icon);
    b.title = label;
    b.setAttribute("aria-label", label);
  }
  b.onclick = click;
  return b;
}

function theme(dark) {
  document.documentElement.classList.toggle("dark", dark);
  $("#theme").innerHTML = svg(dark ? "sun" : "moon");
}

theme(matchMedia("(prefers-color-scheme: dark)").matches);
try {
  if (localStorage.theme) theme(localStorage.theme === "dark");
} catch {}

$("#theme").onclick = () => {
  const dark = !document.documentElement.classList.contains("dark");
  theme(dark);
  try {
    localStorage.theme = dark ? "dark" : "light";
  } catch {}
};

let toastTimer;

function toast(msg) {
  const t = $("#toast");
  t.textContent = msg;
  t.hidden = false;
  clearTimeout(toastTimer);
  toastTimer = setTimeout(() => (t.hidden = true), 4000);
}

const fail = (e) => toast(e.message);
const bytes = (n) => {
  const k = Math.min(4, Math.floor(Math.log(Math.max(1, n)) / Math.log(1024)));
  return +(n / 1024 ** k).toFixed(k ? 1 : 0) + " " + ["B", "KB", "MB", "GB", "TB"][k];
};

const date = (n) =>
  new Date(n).toLocaleString(undefined, {
    month: "short",
    day: "numeric",
    hour: "numeric",
    minute: "2-digit",
  });
const empty = (msg) => el("div", "empty", msg);

async function api(url, data, method = data ? "POST" : "GET") {
  const r = await fetch(url, {
    method,
    headers: { "X-Httpdir": "1", "Content-Type": "application/json" },
    body: data ? JSON.stringify(data) : undefined,
    cache: "no-store",
  });

  const result = await r.json().catch(() => ({ error: "Session unavailable" }));
  if (!r.ok) throw Object.assign(new Error(result.error || "Request failed"), { status: r.status });
  return result;
}

let state,
  view,
  folder = "",
  items = [],
  listVersion = "",
  listRequest = 0,
  statusRequest = 0,
  polling;
let connecting = false,
  loading = false,
  refreshing = false;
const selected = new Set();
const jobs = [];

function show(name) {
  view = name;
  $("#toast").hidden = true;
  $$("main section").forEach((s) => (s.hidden = s.id !== name));
  $$("nav button").forEach((b) => {
    b.classList.toggle("selected", b.dataset.view === name);
    b.setAttribute("aria-pressed", b.dataset.view === name);
  });
  if (name === "files" && state.downloads) load(folder, true);
  if (name === "text") {
    $("#unread").hidden = true;
    if (matchMedia("(pointer:fine)").matches) $("#message").focus({ preventScroll: true });
  }
  if (name === "activity") renderJobs();
}

$$("nav button").forEach((b) => (b.onclick = () => show(b.dataset.view)));

$("#queue").onclick = () => show("activity");

function configureSession(session) {
  $(".brand").title = "httpdir " + session.version;
  $("nav").hidden = false;
  $('[data-view="files"]').hidden = !(session.uploads || session.downloads);
  $('[data-view="text"]').hidden = !session.text;
  $("#drop").hidden = !session.uploads;
  $("#invite").hidden = !session.links.length;
  $("#online").title = session.host ? "Manage session devices" : "Active browsers";
  $("#network").hidden = session.links.length < 2;

  session.links.forEach((url, i) => {
    const ip = new URL(url).hostname,
      name = session.networks[ip];
    $("#network").add(new Option(name ? ip + " · " + name : ip, i));
  });

  if (session.once) {
    $("#fileInput").multiple = false;
    $("#directory").hidden = true;
  }
  $("#browser").hidden = !session.downloads;
  if (!session.downloads) $("#file-heading").textContent = "Upload to this computer";
  if (session.once) $("#choose").lastChild.textContent = "Upload file";

  const hints = [];
  if (session.uploads && !matchMedia("(pointer:coarse)").matches)
    hints.push("Drop files anywhere to upload");
  if (session.uploads && session.limit) hints.push(bytes(session.limit) + " per file");
  if (!session.uploads) hints.push("Downloads only");
  $("#hint").hidden = !hints.length;
  $("#hint").textContent = hints.join(" · ");

  $("#scope").textContent = session.host
    ? "Activity across all devices in this session."
    : "Activity on this device in this session.";
  if (session.persistent)
    $("#text .page-head p").textContent =
      "Messages are shared with everyone here and saved on the host.";

  $("#notice").hidden = !session.once;
  $("#notice").textContent = "This session closes after the first completed transfer.";
  show(session.uploads || session.downloads ? "files" : "text");
}

function renderIncoming(uploads) {
  $("#incoming").replaceChildren(
    ...uploads.map((upload) => {
      const item = el("div", "panel job");
      item.append(
        detail(upload.name, "Incoming · " + bytes(upload.offset) + " / " + bytes(upload.size)),
      );
      const bar = el("progress");
      bar.max = upload.size || 1;
      bar.value = upload.offset;
      item.append(bar);
      return item;
    }),
  );
}

async function refresh(background = false) {
  if (background && refreshing) return;
  refreshing = true;
  const id = ++statusRequest;
  try {
    const current = await api(state ? "status?notes=" + state.notesVersion : "status");
    if (id !== statusRequest) return;

    const before = state;
    if (current.notes === null) current.notes = before.notes;
    state = current;
    $("#online").classList.remove("offline");
    $("#count").textContent = current.host
      ? current.online + (current.online === 1 ? " device" : " devices")
      : current.online + " online";
    $("#online").disabled = !current.host;
    if (!before) configureSession(current);

    if (before?.notesVersion !== current.notesVersion) {
      if (
        before &&
        view !== "text" &&
        current.notes.some(
          (n) => n.owner !== current.id && !before.notes.some((old) => old.id === n.id),
        )
      )
        $("#unread").hidden = false;
      if (!current.notes.length) $("#unread").hidden = true;
      renderNotes();
    }
    if (JSON.stringify(before?.history) !== JSON.stringify(current.history)) renderHistory();
    if (JSON.stringify(before?.incoming) !== JSON.stringify(current.incoming)) {
      renderIncoming(current.incoming);
    }

    if (
      $("#devices").open &&
      (JSON.stringify(before?.devices) !== JSON.stringify(current.devices) ||
        JSON.stringify(before?.blocked) !== JSON.stringify(current.blocked))
    )
      renderDevices();
  } catch (e) {
    if (!state) throw e;
    $("#online").classList.add("offline");
    $("#count").textContent = "Offline";
    if (e.status === 401 || e.status === 403) {
      clearInterval(polling);
      $("#greeting").textContent = "Disconnected";
      $("#problem").textContent = e.message;
      $("nav").hidden = true;
      $$("dialog").forEach((d) => d.close());
      show("gate");
    }
  } finally {
    if (id === statusRequest) refreshing = false;
  }
}

async function connect(pin) {
  if (connecting || polling) return;
  connecting = true;
  try {
    const login = () => api("connect", { pin });
    const data = navigator.locks
      ? await navigator.locks.request(location.pathname, login)
      : await login();
    if (data.pin) {
      $("#greeting").textContent = "Session locked";
      $("#unlock").hidden = false;
      $("#pin").focus();
      return;
    }
    $("#pin").value = "";
    $("#unlock").hidden = true;
    await refresh();
    polling = setInterval(async () => {
      await refresh(true);
      if (view === "files" && state?.downloads && !document.hidden) load(folder);
    }, 3500);
  } catch (e) {
    $("#problem").textContent = e.message;
    if ($("#unlock").hidden) $("#greeting").textContent = "Connection failed";
  } finally {
    connecting = false;
  }
}

$("#unlock").onsubmit = (e) => {
  e.preventDefault();
  connect($("#pin").value);
};

function join(path, name) {
  return path ? path + "/" + name : name;
}

async function load(path, user = false) {
  if (loading && !user) return;
  loading = true;
  const id = ++listRequest;
  try {
    const data = await api("list?path=" + encodeURIComponent(path) + (user ? "&user=1" : ""));
    if (id !== listRequest) return;
    const version = JSON.stringify(data);
    if (folder === path && version === listVersion) return;
    if (folder !== path) $("#search").value = "";
    folder = path;
    listVersion = version;
    items = data.map((f) => ({ ...f, path: join(folder, f.name) }));
    breadcrumbs();
    render();
  } catch (e) {
    if (id !== listRequest) return;
    if (user) fail(e);
    if (folder && path === folder && e.status === 404) load("", true);
  } finally {
    if (id === listRequest) loading = false;
  }
}

function breadcrumbs() {
  const crumbs = $("#crumbs");
  crumbs.hidden = !folder;
  crumbs.replaceChildren();
  if (!folder) return;
  const parts = folder.split("/");
  ["Home", ...parts].forEach((name, index) => {
    if (index) crumbs.insertAdjacentHTML("beforeend", svg("next"));
    const b = button(name, () => load(parts.slice(0, index).join("/"), true));
    b.className = "plain";
    crumbs.append(b);
  });
  crumbs.scrollLeft = crumbs.scrollWidth;
}

const ext = (f) => (f.name.includes(".") ? f.name.split(".").pop().toLowerCase() : "");
const mime = (f) => (Object.hasOwn(state.previews, ext(f)) ? state.previews[ext(f)] : "");

function glyph(f) {
  const type = f.folder ? "folder" : ext(f) === "zip" ? "zip" : mime(f).split("/")[0];
  const i = el("i", "glyph " + type);
  i.innerHTML = svg(paths[type] ? type : "file");
  return i;
}

function visible() {
  const query = $("#search").value.trim().toLowerCase();
  const sort = $("#sort").value;
  const key = sort.replace("-", "");
  return items
    .filter((f) => f.name.toLowerCase().includes(query))
    .sort(
      (a, b) =>
        b.folder - a.folder ||
        (sort.startsWith("-") ? -1 : 1) *
          (key === "name"
            ? a.name.localeCompare(b.name, undefined, { numeric: true, sensitivity: "base" })
            : a[key] - b[key]),
    );
}

function selection() {
  const shown = $$("#rows input");
  const n = shown.filter((c) => c.checked).length;
  $("#all").indeterminate = n > 0 && n < shown.length;
  $("#all").checked = n > 0 && n === shown.length;
  $("#all").disabled = !shown.length;
  $("#selection").hidden = !selected.size;
  $("#selection span").textContent = selected.size + " selected";
  $("#zip span").textContent = selected.size
    ? "ZIP selected (" + selected.size + ")"
    : $("#search").value.trim()
      ? "ZIP results"
      : "Download ZIP";
  $("#zip").title = selected.size
    ? "Download selected files and folders"
    : $("#search").value.trim()
      ? "Download matching items"
      : "Download this entire folder";
  $("#zip").classList.toggle("active", !!selected.size);
  $("#zip").disabled = !(shown.length || selected.size);
}

const fileUrl = (f) => "file?path=" + encodeURIComponent(f.path);

function download(url) {
  const a = el("a");
  a.href = url;
  a.download = "";
  document.body.append(a);
  a.click();
  a.remove();
}

const pendingArchives = new Set();

async function archive(paths) {
  const key = JSON.stringify(paths);
  if (pendingArchives.has(key)) return;
  pendingArchives.add(key);
  try {
    const result = await api("archives", { paths });
    download(result.url);
    toast("ZIP download started");
  } catch (e) {
    fail(e);
  } finally {
    pendingArchives.delete(key);
  }
}

$("#zip").onclick = () =>
  archive(
    selected.size
      ? [...selected]
      : $("#search").value.trim()
        ? visible().map((f) => f.path)
        : [folder],
  );

$("#clear").onclick = () => {
  selected.clear();
  render();
};

$("#all").onchange = (e) => {
  visible().forEach((f) => (e.target.checked ? selected.add(f.path) : selected.delete(f.path)));
  render();
};

$("#search").oninput = render;

$("#sort").onchange = () => {
  $("#sort-label").textContent = $("#sort").selectedOptions[0].textContent;
  render();
};

function render() {
  const data = visible();
  $("#total").textContent = "(" + data.length + ")";
  const list = document.createDocumentFragment();
  for (const f of data) {
    const row = el("div", "row");
    const c = el("input");
    c.type = "checkbox";
    c.setAttribute("aria-label", "Select " + f.name);
    c.checked = selected.has(f.path);
    row.classList.toggle("checked", c.checked);
    c.onchange = () => {
      if (c.checked) selected.add(f.path);
      else selected.delete(f.path);
      row.classList.toggle("checked", c.checked);
      selection();
    };
    const b = button("", () =>
      f.folder ? load(f.path, true) : mime(f) ? preview(f) : download(fileUrl(f)),
    );
    b.className = "entry";
    b.title = f.name;
    const label = el("span", "filename", f.name);
    const size = f.folder ? "—" : bytes(f.size);
    label.append(el("small", "", (f.folder ? "Folder" : size) + " · " + date(f.modified)));
    b.append(glyph(f), label);
    const d = button(
      (f.folder ? "Download ZIP of " : "Download ") + f.name,
      () => (f.folder ? archive([f.path]) : download(fileUrl(f))),
      "download",
    );
    row.append(c, b, el("span", "", size), el("span", "", date(f.modified)), d);
    list.append(row);
  }
  $("#rows").replaceChildren(
    data.length ? list : empty(items.length ? "No matching files" : "This folder is empty"),
  );
  selection();
}

$$("[data-close]").forEach((b) => (b.onclick = () => b.closest("dialog").close()));

for (const dialog of $$("dialog")) {
  if ("closedBy" in dialog) {
    dialog.closedBy = "any";
    continue;
  }

  const outside = (event) => {
    if (event.target !== dialog) return false;
    const { left, right, top, bottom } = dialog.getBoundingClientRect();
    const { clientX: x, clientY: y } = event;
    return x < left || x >= right || y < top || y >= bottom;
  };
  let startedOutside = false;
  dialog.addEventListener("pointerdown", (event) => {
    startedOutside = event.isPrimary && event.button === 0 && outside(event);
  });
  dialog.addEventListener("click", (event) => {
    if (startedOutside && outside(event)) dialog.close();
    startedOutside = false;
  });
}

$("#preview").onclose = () => $("#media").replaceChildren();

async function preview(f) {
  const dialog = $("#preview");
  const url = fileUrl(f) + "&preview=1";
  const type = mime(f).split("/")[0];
  const media = el({ application: "iframe", image: "img", text: "pre" }[type] || type);
  $("#preview strong").textContent = f.name;
  $("#preview a").href = fileUrl(f);
  $("#media").replaceChildren(media);
  dialog.showModal();
  if (type === "text") {
    try {
      const r = await fetch(url);
      media.textContent = r.ok ? await r.text() : "Preview unavailable";
    } catch {
      media.textContent = "Preview unavailable";
    }
  } else {
    media.controls = true;
    media.title = f.name;
    media.onerror = () => media.replaceWith(empty("Preview unavailable. Download to open."));
    media.src = url;
  }
}

function chunk(job, start, end) {
  return new Promise((resolve, reject) => {
    const xhr = new XMLHttpRequest();
    job.xhr = xhr;
    xhr.open("PUT", "uploads/" + job.id + "?offset=" + start);
    xhr.setRequestHeader("X-Httpdir", "1");
    xhr.responseType = "json";
    xhr.timeout = 120000;
    xhr.upload.onprogress = (e) => {
      job.sent = start + e.loaded;
      progress(job);
    };
    xhr.onload = () => {
      if (xhr.status === 200 && xhr.response) return resolve(xhr.response);
      const error = new Error(xhr.response?.error || "Upload failed (" + xhr.status + ")");
      error.status = xhr.status;
      reject(error);
    };
    xhr.onabort = xhr.onerror = xhr.ontimeout = () => reject(new Error("Interrupted"));
    xhr.send(job.file.slice(start, end));
  });
}

let running = 0;

function pump() {
  const next = jobs.find((job) => job.mode === "queued" && !job.running);
  if (next && running < (state.once ? 1 : 3)) {
    running++;
    next.running = true;
    run(next).finally(() => {
      running--;
      next.running = false;
      pump();
    });
    pump();
  }
  renderJobs();
}

async function resumeUpload(job) {
  if (job.id) {
    try {
      return await api("uploads/" + job.id);
    } catch (error) {
      if (error.status !== 404) throw error;
    }
  }
  if (job.mode === "active") {
    const upload = await api("uploads", { name: job.name, size: job.file.size });
    job.id = upload.id;
  }
  return { offset: 0 };
}

async function run(job) {
  job.mode = "active";
  try {
    let result = await resumeUpload(job);
    job.started = performance.now();
    job.initial = job.sent = result.offset;
    while (!result.saved && job.mode === "active") {
      result = await chunk(
        job,
        result.offset,
        Math.min(job.file.size, result.offset + state.chunk),
      );
      job.sent = result.offset;
    }
    if (result.saved) {
      jobs.splice(jobs.indexOf(job), 1);
      toast("Uploaded " + result.saved);
      refresh();
      if (state.downloads) load(folder);
    }
  } catch (e) {
    if (job.mode === "active") {
      if (e.status === 410 && job.id && !job.restarted) {
        job.id = null;
        job.sent = 0;
        job.restarted = true;
        job.mode = "queued";
        toast("Partial file lost. Restarting " + job.name);
        return;
      }
      job.mode = "error";
      job.error = e.message;
      if (e.status === 404 || e.status === 410) job.id = null;
      toast(job.name + " · " + job.error);
    }
  } finally {
    job.xhr = null;
    if (job.mode === "cancelled" && jobs.includes(job)) discard(job);
  }
}

function discard(job) {
  if (!jobs.includes(job)) return;
  if (job.id)
    api("uploads/" + job.id, null, "DELETE").catch((e) => {
      if (e.status !== 404) fail(e);
    });
  jobs.splice(jobs.indexOf(job), 1);
}

function add(files, names) {
  if (!state?.uploads) return;
  if (state.once && (files.length > 1 || jobs.length))
    return toast("Choose a single file for this one-transfer session");
  let skipped = 0;
  for (const file of files) {
    if (state.limit && file.size > state.limit) {
      skipped++;
      continue;
    }
    jobs.push({
      file,
      name: names?.get(file) || file.webkitRelativePath || file.name,
      mode: "queued",
      sent: 0,
    });
    if (state.once) break;
  }
  if (skipped) toast(skipped + " file(s) over the upload limit");
  pump();
}

const input = $("#fileInput"),
  folders = $("#folderInput");
for (const picker of [input, folders])
  picker.onchange = () => {
    add(picker.files);
    picker.value = "";
  };

$("#choose").onclick = () => input.click();

$("#directory").onclick = () => folders.click();
if (!("webkitdirectory" in folders)) $("#directory").hidden = true;
const dropTarget = $("#drop-target");

function canDrop() {
  return view === "files" && state?.uploads && !$("dialog[open]");
}

document.addEventListener("dragover", (e) => {
  if (!e.dataTransfer.types.includes("Files")) return;
  e.preventDefault();
  dropTarget.hidden = !canDrop();
  e.dataTransfer.dropEffect = canDrop() ? "copy" : "none";
});

document.addEventListener("dragleave", (e) => {
  if (!e.relatedTarget) dropTarget.hidden = true;
});

window.addEventListener("blur", () => (dropTarget.hidden = true));

async function collect(entry, names) {
  if (entry.isFile) {
    const file = await new Promise((resolve, reject) => entry.file(resolve, reject));
    names.set(file, entry.fullPath.replace(/^\//, ""));
  } else if (entry.isDirectory) {
    const reader = entry.createReader();
    while (true) {
      const entries = await new Promise((resolve, reject) => reader.readEntries(resolve, reject));
      if (!entries.length) break;
      for (const child of entries) await collect(child, names);
    }
  }
}

document.ondrop = async (e) => {
  if (!e.dataTransfer.types.includes("Files")) return;
  e.preventDefault();
  dropTarget.hidden = true;
  if (!canDrop()) return;
  const entries = [...e.dataTransfer.items].map((i) => i.webkitGetAsEntry?.()).filter(Boolean);
  if (!entries.some((entry) => entry.isDirectory)) return add(e.dataTransfer.files);
  const names = new Map();
  try {
    for (const entry of entries) await collect(entry, names);
    if (names.size) add([...names.keys()], names);
    else toast("No files in this folder");
  } catch {
    toast("Folder unavailable. Try the folder button instead.");
  }
};

document.addEventListener("paste", (e) => {
  if (canDrop() && e.clipboardData.files.length) add(e.clipboardData.files);
});

function progress(job) {
  const speed = (job.sent - job.initial) / Math.max(0.1, (performance.now() - job.started) / 1000);
  const eta = Math.ceil((job.file.size - job.sent) / speed);
  if (!job.bar) return;
  job.bar.value = job.sent;
  job.sub.textContent =
    bytes(job.sent) +
    " / " +
    bytes(job.file.size) +
    (speed > 0 ? " · " + bytes(speed) + "/s · " + eta + "s left" : "");
}

function renderJobs() {
  const total = jobs.length;
  $("#pending").hidden = $("#queue").hidden = !total;
  $("#pending").textContent = total;
  $("#queue span").textContent =
    total +
    " upload" +
    (total === 1 ? "" : "s") +
    (jobs.some((job) => job.mode === "error") ? " · Needs attention" : " · View transfers");

  const group = document.createDocumentFragment();
  if (view === "activity") {
    for (const job of jobs) {
      const item = el("div", "panel job");
      const line = el("div", "line");
      const info = el("div", "details");
      const text = el("div");
      job.sub = el(
        "div",
        "sub",
        job.mode === "error" ? job.error : job.mode === "paused" ? "Paused" : "Queued",
      );
      text.append(el("strong", "", job.name), job.sub);
      info.append(text);

      const actions = el("div", "actions");
      if (job.mode === "active")
        actions.append(
          button(
            "Pause",
            () => {
              job.mode = "paused";
              job.xhr?.abort();
              renderJobs();
            },
            "pause",
          ),
        );
      if (["paused", "error"].includes(job.mode))
        actions.append(
          button(
            "Resume",
            () => {
              job.mode = "queued";
              job.restarted = false;
              pump();
            },
            "play",
          ),
        );
      actions.append(
        button(
          "Cancel",
          () => {
            job.mode = "cancelled";
            if (job.running) job.xhr?.abort();
            else discard(job);
            renderJobs();
          },
          "close",
        ),
      );
      line.append(info, actions);
      job.bar = el("progress");
      job.bar.max = job.file.size || 1;
      job.bar.value = job.sent;
      if (job.mode === "active") progress(job);
      item.append(line, job.bar);
      group.append(item);
    }
  }
  $("#jobs").replaceChildren(group);
}

function detail(title, sub) {
  const d = el("div");
  d.append(el("div", "", title), el("div", "sub", sub));
  return d;
}

function renderHistory() {
  const h = $("#history");
  h.replaceChildren();
  if (!state.history.length) h.append(empty("Completed transfers will appear here"));
  for (const event of state.history) {
    const line = el("div", "line");
    const info = el("div", "details");
    const i = el("i");
    const text = event.kind === "Text" || event.kind === "Removed";
    const kind = event.kind === "Text" ? "Sent" : event.kind;
    const size = text
      ? event.size.toLocaleString() + (event.size === 1 ? " character" : " characters")
      : bytes(event.size);
    const icon = { Text: "chat", Removed: "remove" }[event.kind];
    i.innerHTML = svg(icon || kind.toLowerCase());
    info.append(i, detail(event.name, [kind, event.device, date(event.time)].join(" · ")));
    line.append(info, el("span", "sub", size));
    h.append(line);
  }
}

const message = $("#message");
const wrapLines = $("#wrap-lines");
const anchors = new WeakMap();

function setWrap() {
  $("#text").classList.toggle("nowrap", !wrapLines.checked);
  message.wrap = wrapLines.checked ? "soft" : "off";
}

try {
  wrapLines.checked = localStorage.wrapLines !== "off";
} catch {}
setWrap();

function measure(field, read) {
  const text = field === message ? field.value : field.textContent;
  const mirror = field === message ? draftMeasure : el("pre", "measure");
  if (mirror.textContent !== text + "\u200b") mirror.textContent = text + "\u200b";
  const style = getComputedStyle(field);
  mirror.style.fontSize = style.fontSize;
  mirror.style.width =
    field.clientWidth - parseFloat(style.paddingLeft) - parseFloat(style.paddingRight) + "px";
  if (!mirror.isConnected) $("#composer").append(mirror);

  const range = document.createRange();
  range.setStart(mirror.firstChild, 0);
  range.setEnd(mirror.firstChild, 1);

  const origin = range.getBoundingClientRect();

  function point(offset) {
    range.setStart(mirror.firstChild, offset);
    range.setEnd(mirror.firstChild, offset + 1);
    const r = range.getBoundingClientRect();
    return { top: r.top - origin.top, left: r.left - origin.left };
  }

  function first() {
    let lo = 0,
      hi = text.length;
    if (!field.scrollTop) return 0;
    const y = field.scrollTop - parseFloat(style.lineHeight) + 1;
    while (lo < hi) {
      const mid = (lo + hi) >>> 1,
        pos = point(mid);
      if (pos.top < y) lo = mid + 1;
      else hi = mid;
    }
    return lo;
  }
  try {
    return read(point, first);
  } finally {
    if (field !== message) mirror.remove();
  }
}

function remember(field) {
  const last = anchors.get(field);
  if (last && last.top === field.scrollTop && last.left === field.scrollLeft) return last.offset;
  if (!field.scrollTop && !field.scrollLeft) return 0;
  return measure(field, (point, first) => {
    let offset = first();
    if (!field.scrollLeft) return offset;
    const text = field === message ? field.value : field.textContent;
    const end = text.indexOf("\n", offset);
    let hi = end < 0 ? text.length : end;
    while (offset < hi) {
      const mid = (offset + hi) >>> 1;
      if (point(mid).left < field.scrollLeft) offset = mid + 1;
      else hi = mid;
    }
    return offset;
  });
}

wrapLines.onchange = () => {
  const fields = [message, ...$$(".note pre")],
    offsets = fields.map(remember);
  setWrap();
  fields.forEach((field, i) => {
    const offset = offsets[i];
    const pos = offset ? measure(field, (point) => point(offset)) : { top: 0, left: 0 };
    field.scrollTop = pos.top;
    field.scrollLeft = wrapLines.checked ? 0 : pos.left;
    anchors.set(field, { offset, top: field.scrollTop, left: field.scrollLeft });
  });
  try {
    localStorage.wrapLines = wrapLines.checked ? "on" : "off";
  } catch {}
  scheduleNumbers();
};

const draftMeasure = el("pre", "measure");
let numberFrame;

function scheduleNumbers() {
  if (!numberFrame) numberFrame = requestAnimationFrame(updateNumbers);
}

function updateNumbers() {
  numberFrame = 0;
  if (!message.clientWidth) return;
  const value = message.value,
    numbers = $("#numbers");
  const caret =
    message.selectionDirection === "backward" ? message.selectionStart : message.selectionEnd;
  const prefix = value.slice(0, caret),
    line = prefix.split("\n").length;
  const column = Array.from(prefix.slice(prefix.lastIndexOf("\n") + 1)).length + 1;
  $("#cursor").textContent = "Ln " + line + ", Col " + column;
  numbers.style.width = Math.max(4, String(value.split("\n").length).length + 2) + "ch";

  const rows = measure(message, (point, first) => {
    const start = value.slice(0, first()).lastIndexOf("\n") + 1;
    let offset = start,
      n = value.slice(0, start).split("\n").length;
    const visible = [];
    while (offset <= value.length) {
      const y = point(offset).top - message.scrollTop;
      if (y >= message.clientHeight) break;
      const row = el("span", n === line ? "current" : "", n++);
      row.style.top = y + "px";
      visible.push(row);
      offset = value.indexOf("\n", offset) + 1;
      if (!offset) break;
    }
    return visible;
  });
  numbers.replaceChildren(...rows);
}

new ResizeObserver(scheduleNumbers).observe(message);
message.addEventListener("scroll", scheduleNumbers);

document.addEventListener("selectionchange", () => {
  if (document.activeElement === message) scheduleNumbers();
});
let sending = false;

function updateComposer() {
  const value = message.value;
  anchors.delete(message);
  scheduleNumbers();
  const length = Array.from(value).length;
  const limit = Number(message.dataset.limit);
  $("#characters").textContent = length
    ? length.toLocaleString() + " / " + limit.toLocaleString()
    : "";
  message.setCustomValidity(length > limit ? "Message exceeds the character limit." : "");
  $("#characters").classList.toggle("error", length > limit);
  $("#send").disabled = sending || !value.trim() || length > limit;
}

$("#message").oninput = updateComposer;
if (/Mac|iPad|iPhone/.test(navigator.platform)) $("#shortcut").textContent = "⌘ + Enter";

$("#composer").onsubmit = async (e) => {
  e.preventDefault();
  const field = $("#message");
  if (sending || !field.value.trim()) return;
  sending = true;
  updateComposer();
  try {
    const text = field.value;
    await api("notes", { text });
    if (field.value === text) field.value = "";
    await refresh();
  } catch (e) {
    fail(e);
  } finally {
    sending = false;
    updateComposer();
  }
};

$("#message").onkeydown = (e) => {
  if (!e.isComposing && e.key === "Enter" && (e.ctrlKey || e.metaKey)) {
    e.preventDefault();
    $("#composer").requestSubmit();
  }
};

async function copy(text, node) {
  try {
    await navigator.clipboard.writeText(text);
  } catch {
    const selection = window.getSelection();
    selection.selectAllChildren(node);
    let copied = false;
    try {
      copied = document.execCommand("copy");
    } catch {}
    if (!copied) {
      toast("Text selected. Use Copy on your device.");
      return false;
    }
    selection.removeAllRanges();
  }
  return true;
}

function renderNotes() {
  const notes = $("#notes");
  const existing = new Map([...notes.children].map((node) => [node.dataset.id, node]));
  const next = [];
  for (const n of state.notes) {
    if (existing.has(n.id)) {
      next.push(existing.get(n.id));
      continue;
    }
    const card = el("article", "note");
    card.dataset.id = n.id;
    const head = el("div", "line");

    const actions = el("div", "actions");
    const content = el("pre", "", n.text);
    const copyButton = button("Copy", async () => {
      const copied = await copy(n.text, content);
      if (copied) {
        copyButton.innerHTML = svg("check") + "Copied";
        setTimeout(() => (copyButton.innerHTML = svg("copy") + "Copy"), 1800);
      }
    });
    copyButton.insertAdjacentHTML("afterbegin", svg("copy"));
    actions.append(copyButton);
    if (n.owner === state.id || state.host) {
      const remove = button(
        "Delete message",
        async () => {
          if (!confirm("Delete this message for everyone?")) return;
          remove.disabled = true;
          try {
            await api("notes", { remove: n.id });
            await refresh();
          } catch (e) {
            fail(e);
          } finally {
            remove.disabled = false;
          }
        },
        "remove",
      );
      actions.append(remove);
    }
    const meta = el("div", "sub");
    meta.append(
      el("strong", "", n.owner === state.id ? "You" : n.name),
      el("span", "", date(n.time)),
    );
    head.append(meta, actions);
    card.append(head, content);
    next.push(card);
  }
  if (!next.length) next.push(empty("Messages from connected devices will appear here."));

  for (const node of existing.values()) if (!next.includes(node)) node.remove();
  next.forEach((node, index) => {
    if (notes.children[index] !== node) notes.insertBefore(node, notes.children[index] || null);
  });
}

$("#online").onclick = () => {
  renderDevices();
  $("#devices").showModal();
};

function showLink() {
  const index = $("#network").selectedIndex;

  const image = new Image();
  image.id = "qr";
  image.alt = "QR code for " + new URL(state.links[index]).hostname;
  image.src = "qr?index=" + index;
  $("#qr").replaceWith(image);
  $("#link").textContent = state.links[index];
  $("#copy-link").lastChild.textContent = "Copy link";
}

$("#invite").onclick = () => {
  showLink();
  $("#share").showModal();
};

$("#network").onchange = showLink;

$("#copy-link").onclick = async () => {
  const link = $("#link").textContent;
  const copied = await copy(link, $("#link"));
  if ($("#link").textContent !== link) return;
  $("#copy-link").lastChild.textContent = copied ? "Copied" : "Link selected";
};

async function manage(data) {
  try {
    await api("devices", data);
    await refresh();
  } catch (e) {
    fail(e);
  }
}

function renderDevices() {
  const list = $("#peers");
  list.replaceChildren();
  for (const d of state.devices) {
    const line = el("div", "line");
    const name = d.online ? d.name : "Recent connection";
    line.append(detail(name + (d.id === state.id ? " (you)" : ""), d.ip));
    if (!d.host) line.append(button("Block IP", () => manage({ id: d.id })));
    list.append(line);
  }
  for (const ip of state.blocked) {
    const line = el("div", "line");
    line.append(
      detail(ip, "Blocked"),
      button("Allow", () => manage({ unblock: ip })),
    );
    list.append(line);
  }
}

connect();
