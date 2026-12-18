// AI Image Generator desktop shell: starts the bundled Python backend and shows the UI in its own window.
// Nothing is hosted online: the backend listens on 127.0.0.1 only.
const { app, BrowserWindow, Menu, shell, dialog } = require("electron");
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
