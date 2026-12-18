// Nothing from Node is exposed to the page; the UI talks to the local backend over HTTP only.
const { contextBridge } = require("electron");

contextBridge.exposeInMainWorld("aiimagegenDesktop", { isDesktop: true, platform: process.platform });
