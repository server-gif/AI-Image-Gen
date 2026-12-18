// Only a small, fixed API is exposed to the page: no Node access. The UI talks to the local backend over
// HTTP; updates (electron-updater, in main.js) go through these three calls and one status event.
const { contextBridge, ipcRenderer } = require("electron");

contextBridge.exposeInMainWorld("aiimagegenDesktop", {
  isDesktop: true,
  platform: process.platform,
  updates: {
    get: () => ipcRenderer.invoke("update:get"),
    check: () => ipcRenderer.invoke("update:check"),
    install: () => ipcRenderer.invoke("update:install"),
    onStatus: (cb) => {
      const h = (_e, s) => cb(s);
      ipcRenderer.on("update-status", h);
      return () => ipcRenderer.removeListener("update-status", h);
    },
  },
});
