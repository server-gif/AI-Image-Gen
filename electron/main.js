// AI Image Generator desktop shell: starts the bundled Python backend and shows the UI in its own window.
// Nothing is hosted online: the backend listens on 127.0.0.1 only.
const { app, BrowserWindow, Menu, shell, dialog, ipcMain } = require("electron");
const { autoUpdater } = require("electron-updater");
const { spawn, execFile } = require("child_process");
const crypto = require("crypto");
const path = require("path");
const fs = require("fs");
const net = require("net");
const http = require("http");

const isPackaged = app.isPackaged;
// Packaged: resources/fb/{python,app}. Dev (npm start): the staged copy in electron/build/stage,
// or, if that's missing, the source checkout with backend/.venv.
const STAGE = isPackaged ? path.join(process.resourcesPath, "fb") : path.join(__dirname, "build", "stage");
const ROOT = path.resolve(__dirname, "..");

function backendCommand() {
  const stagedPy = path.join(STAGE, "python", "pythonw.exe");
  if (fs.existsSync(stagedPy)) {
    const cwd = path.join(STAGE, "app", "backend");
    return { exe: stagedPy, args: [path.join(cwd, "run.py"), "--no-browser"], cwd };
  }
  const venvPy = path.join(ROOT, "backend", ".venv", "Scripts", "pythonw.exe");
  const cwd = path.join(ROOT, "backend");
  return { exe: venvPy, args: [path.join(cwd, "run.py"), "--no-browser"], cwd };
}

// Models and videos are many GB: keep them in Local AppData (not Roaming, not the install folder),
// so updating or reinstalling the app never deletes them.
const DATA_DIR = isPackaged
  ? path.join(process.env.LOCALAPPDATA || app.getPath("userData"), "AI Image Generator", "data")
  : path.join(ROOT, "data");

const TOKEN = crypto.randomBytes(24).toString("hex");
let backend = null;
let port = 8420;
let win = null;
let quitting = false;

function freePort(preferred) {
  return new Promise((resolve) => {
    const s = net.createServer();
    s.once("error", () => {
      const s2 = net.createServer();
      s2.listen(0, "127.0.0.1", () => {
        const p = s2.address().port;
        s2.close(() => resolve(p));
      });
    });
    s.listen(preferred, "127.0.0.1", () => s.close(() => resolve(preferred)));
  });
}

function ping() {
  return new Promise((resolve) => {
    const req = http.get({ host: "127.0.0.1", port, path: "/", timeout: 1500 }, (res) => {
      res.resume();
      resolve(res.statusCode < 500);
    });
    req.on("error", () => resolve(false));
    req.on("timeout", () => { req.destroy(); resolve(false); });
  });
}

async function waitForBackend(timeoutMs = 120000) {
  const start = Date.now();
  while (Date.now() - start < timeoutMs) {
    if (!backend || backend.exitCode !== null) return false;
    if (await ping()) return true;
    await new Promise((r) => setTimeout(r, 400));
  }
  return false;
}

function startBackend() {
  const { exe, args, cwd } = backendCommand();
  if (!fs.existsSync(exe)) {
    throw new Error(`Python runtime not found:\n${exe}\n\nRun "npm run stage" in the electron folder first.`);
  }
  fs.mkdirSync(DATA_DIR, { recursive: true });
  backend = spawn(exe, args, {
    cwd,
    windowsHide: true,
    stdio: "ignore",
    env: {
      ...process.env,
      AIIMAGEGEN_DATA: DATA_DIR,
      AIIMAGEGEN_PORT: String(port),
      AIIMAGEGEN_SHUTDOWN_TOKEN: TOKEN,
      AIIMAGEGEN_DESKTOP: "1",   // updates are handled here (electron-updater), not by the backend
      PYTHONUTF8: "1",
    },
  });
  backend.on("exit", (code) => {
    backend = null;
    if (!quitting && win) {
      dialog.showErrorBox("AI Image Generator", `The AI Image Generator engine stopped unexpectedly (code ${code}).\n\nLog: ${path.join(DATA_DIR, "logs", "app.log")}`);
      app.quit();
    }
  });
}

function stopBackend() {
  return new Promise((resolve) => {
    if (!backend) return resolve();
    const pid = backend.pid;
    const done = () => {
      // Anything still alive (engines, ffmpeg): kill the whole process tree.
      execFile("taskkill", ["/pid", String(pid), "/T", "/F"], { windowsHide: true }, () => resolve());
    };
    const req = http.request(
      { host: "127.0.0.1", port, path: "/api/shutdown", method: "POST", headers: { "x-aiimagegen-token": TOKEN }, timeout: 2000 },
      (res) => { res.resume(); setTimeout(done, 1500); }
    );
    req.on("error", done);
    req.on("timeout", () => { req.destroy(); done(); });
    req.end();
  });
}

// ---------------------------------------------------------------- automatic updates
// Every push to main is built and published as a GitHub release (.github/workflows/release.yml).
// electron-updater finds it, downloads it in the background, and the page offers "Restart to update";
// if the user doesn't, it installs when the app is closed. The page sees the same status shape as the
// backend's /api/update (see frontend/src/components/Updates.tsx).
const RELEASES = "https://github.com/server-gif/AI-Image-Gen/releases";
const CHECK_EVERY_MS = 4 * 3600 * 1000;
const upd = {
  current: app.getVersion(), available: false, newest_seen: null, enabled: true, last_check: null,
  state: "idle", progress: 0, error: null, latest: null, downloaded: false,
};

function updLog(...args) {
  try {
    fs.mkdirSync(path.join(DATA_DIR, "logs"), { recursive: true });
    fs.appendFileSync(path.join(DATA_DIR, "logs", "updater.log"), `${new Date().toISOString()} ${args.join(" ")}\n`);
  } catch { /* logging must never break updating */ }
}

function apiGet(p) {
  return new Promise((resolve) => {
    const req = http.get({ host: "127.0.0.1", port, path: p, timeout: 3000 }, (res) => {
      let body = "";
      res.on("data", (c) => { body += c; });
      res.on("end", () => { try { resolve(JSON.parse(body)); } catch { resolve(null); } });
    });
    req.on("error", () => resolve(null));
    req.on("timeout", () => { req.destroy(); resolve(null); });
  });
}

function notesText(notes) {
  const raw = Array.isArray(notes) ? notes.map((n) => n.note || "").join("\n\n") : String(notes || "");
  return raw.replace(/<br\s*\/?>/gi, "\n").replace(/<\/(p|li|h\d)>/gi, "\n").replace(/<[^>]+>/g, "")
    .replace(/&amp;/g, "&").replace(/&lt;/g, "<").replace(/&gt;/g, ">").replace(/&quot;/g, '"').trim().slice(0, 6000);
}

async function updSnapshot() {
  const s = await apiGet("/api/update");          // the "check automatically" switch and "something is busy"
  upd.enabled = s ? s.enabled !== false : upd.enabled;
  const busy = s && s.busy;
  const { downloaded, ...rest } = upd;
  return { ...rest, can_install: downloaded && !busy, reason: downloaded && busy ? busy : null };
}

async function updPush() {
  if (win && !win.isDestroyed()) win.webContents.send("update-status", await updSnapshot());
}

function updCheck() {
  if (!isPackaged || upd.downloaded || upd.state === "downloading") return;
  autoUpdater.checkForUpdates().catch((e) => updLog("check failed:", e && e.message));
}

function setupUpdates() {
  autoUpdater.autoDownload = true;
  autoUpdater.autoInstallOnAppQuit = true;
  autoUpdater.logger = { info: (m) => updLog("info", m), warn: (m) => updLog("warn", m), error: (m) => updLog("error", m), debug: () => {} };
  const now = () => Date.now() / 1000;
  autoUpdater.on("checking-for-update", () => { upd.state = "checking"; upd.error = null; updPush(); });
  autoUpdater.on("update-not-available", (i) => {
    Object.assign(upd, { state: "idle", newest_seen: i.version, last_check: now() });
    updPush();
  });
  autoUpdater.on("update-available", (i) => {
    Object.assign(upd, {
      available: true, newest_seen: i.version, last_check: now(), state: "downloading", progress: 0,
      latest: { version: i.version, name: `AI Image Generator ${i.version}`, notes: notesText(i.releaseNotes),
                url: `${RELEASES}/tag/v${i.version}`, published: i.releaseDate, size: null },
    });
    updPush();
  });
  autoUpdater.on("download-progress", (p) => { upd.state = "downloading"; upd.progress = (p.percent || 0) / 100; updPush(); });
  autoUpdater.on("update-downloaded", () => { Object.assign(upd, { state: "idle", progress: 1, downloaded: true }); updPush(); });
  autoUpdater.on("error", (e) => {
    const msg = String((e && e.message) || e).split("\n")[0].slice(0, 200);
    updLog("error:", msg);
    Object.assign(upd, { state: upd.available && !upd.downloaded ? "error" : "idle", last_check: now(),
                         error: `Couldn't update: ${msg}` });
    updPush();
  });

  const local = (e) => { try { return new URL(e.senderFrame.url).host === `127.0.0.1:${port}`; } catch { return false; } };
  ipcMain.handle("update:get", (e) => (local(e) ? updSnapshot() : null));
  ipcMain.handle("update:check", async (e) => {
    if (!local(e)) return null;
    if (!isPackaged) { upd.error = "Updates work only in the installed app."; return updSnapshot(); }
    updCheck();
    return updSnapshot();
  });
  ipcMain.handle("update:install", async (e) => {
    if (!local(e)) return null;
    const s = await updSnapshot();
    if (!s.can_install) return s;
    upd.state = "installing";
    await updPush();
    quitting = true;
    await stopBackend();         // engines must not hold files the installer replaces
    backend = null;
    autoUpdater.quitAndInstall(true, true);    // silent install, then start the new version
    return { ...s, state: "installing" };
  });

  if (!isPackaged) return;
  const auto = async () => { if ((await updSnapshot()).enabled) updCheck(); };
  setTimeout(auto, 15000);
  setInterval(auto, CHECK_EVERY_MS);
}

function createWindow() {
  win = new BrowserWindow({
    width: 1360,
    height: 880,
    minWidth: 900,
    minHeight: 600,
    title: "AI Image Generator",
    backgroundColor: "#0f0f12",
    icon: path.join(__dirname, "build", "icon.ico"),
    autoHideMenuBar: true,
    webPreferences: {
      preload: path.join(__dirname, "preload.js"),
      contextIsolation: true,
      nodeIntegration: false,
      sandbox: true,
    },
  });
  win.loadFile(path.join(__dirname, "loading.html"));

  // External links (Hugging Face, GitHub releases, ...) open in the normal browser.
  const isLocal = (u) => u.startsWith(`http://127.0.0.1:${port}`) || u.startsWith("file:");
  win.webContents.setWindowOpenHandler(({ url }) => {
    if (!isLocal(url)) shell.openExternal(url);
    return { action: isLocal(url) ? "allow" : "deny" };
  });
  win.webContents.on("will-navigate", (e, url) => {
    if (!isLocal(url)) { e.preventDefault(); shell.openExternal(url); }
  });
  // Downloads triggered from the UI (videos, subtitles, images): ask where to save.
  win.webContents.session.on("will-download", (_e, item) => {
    item.setSaveDialogOptions({ defaultPath: path.join(app.getPath("downloads"), item.getFilename()) });
  });
  win.on("closed", () => { win = null; });
}

if (!app.requestSingleInstanceLock()) {
  app.quit();
} else {
  app.on("second-instance", () => {
    if (win) { if (win.isMinimized()) win.restore(); win.focus(); }
  });

  app.whenReady().then(async () => {
    Menu.setApplicationMenu(null);
    createWindow();
    try {
      port = await freePort(8420);
      startBackend();
      const ok = await waitForBackend();
      if (!ok) throw new Error(`The engine didn't start.\n\nLog: ${path.join(DATA_DIR, "logs", "app.log")}`);
      if (win) win.loadURL(`http://127.0.0.1:${port}`);
      setupUpdates();
    } catch (err) {
      dialog.showErrorBox("AI Image Generator", String(err.message || err));
      quitting = true;
      await stopBackend();
      app.quit();
    }
  });

  app.on("window-all-closed", () => app.quit());

  app.on("before-quit", async (e) => {
    if (quitting && !backend) return;
    e.preventDefault();
    quitting = true;
    await stopBackend();
    backend = null;
    app.quit();
  });
}
