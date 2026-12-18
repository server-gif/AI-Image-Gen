import { useEffect, useState } from "react";
import { AudioLines, Clapperboard, Cpu, Feather, Film, HardDriveDownload, Image as ImageIcon, LibraryBig, MessageSquare, ScrollText } from "lucide-react";
import { api, store, save, type SystemInfo } from "./api";
import Studio from "./pages/Studio";
import Models from "./pages/Models";
import Chat from "./pages/Chat";
import Library from "./pages/Library";
import ImageTool from "./pages/ImageTool";
import VideoTool from "./pages/VideoTool";
import VoiceTool from "./pages/VoiceTool";
import TranscribeTool from "./pages/TranscribeTool";
import { UpdateBanner } from "./components/Updates";
import { JobStatus } from "./components/JobStatus";
import { LaunchAnimation, shouldPlayLaunch } from "./components/LaunchAnimation";

export type Page = "studio" | "image" | "video" | "voice" | "transcribe" | "chat" | "library" | "models";

const NAV: { id: Page; label: string; icon: typeof Clapperboard }[] = [
  { id: "studio", label: "Studio", icon: Clapperboard },
  { id: "image", label: "Image", icon: ImageIcon },
  { id: "video", label: "Video", icon: Film },
  { id: "voice", label: "Voice", icon: AudioLines },
  { id: "transcribe", label: "Transcribe", icon: ScrollText },
  { id: "library", label: "Library", icon: LibraryBig },
  { id: "chat", label: "Chat", icon: MessageSquare },
  { id: "models", label: "Models", icon: HardDriveDownload },
];

export default function App() {
  const [page, setPage] = useState<Page>(() => {
    // deep link: http://127.0.0.1:8420/#transcribe opens that page
    const hash = location.hash.slice(1) as Page;
    return NAV.some((n) => n.id === hash) ? hash : store<Page>("aiimagegen.page", "studio");
  });
  const [sys, setSys] = useState<SystemInfo | null>(null);
  const [offline, setOffline] = useState(false);
  const [updating, setUpdating] = useState(false);
  const [intro, setIntro] = useState(shouldPlayLaunch);   // the launch animation, once per window

  useEffect(() => save("aiimagegen.page", page), [page]);

  useEffect(() => {
    let alive = true;
    const load = () =>
      api<SystemInfo>("/api/system")
        .then((s) => { if (alive) { setSys(s); setOffline(false); } })
        .catch(() => alive && setOffline(true));
    load();
    const t = setInterval(load, 5000);
    return () => { alive = false; clearInterval(t); };
  }, []);

  // open a finished project in Studio's done view (Studio reads its state from localStorage on mount)
  const [studioKey, setStudioKey] = useState(0);
  const openProject = (pid: string) => {
    save("aiimagegen.result", { project: pid });
    save("aiimagegen.stage", "done");
    setPage("studio");
    setStudioKey((k) => k + 1);   // remount, so Studio re-reads that state even if it is already open
  };
  // the sidebar's job status opens Studio after handing it a finished script or video: remount it too
  const go = (p: Page) => { setPage(p); if (p === "studio") setStudioKey((k) => k + 1); };

  const hw = sys?.hardware;
  const gpu = hw?.gpus.find((g) => g.vram_mb) ?? hw?.gpus[0];
  const allReady = sys ? Object.values(sys.ready).every(Boolean) : false;

  return (
    <div className="shell">
      <aside className="sidebar">
        <div className="brand">
          <div className="brand-mark"><Feather size={18} /></div>
          <div>
            <div className="brand-name">AI Image Generator</div>
            <div className="brand-sub">Local AI, light on your PC</div>
          </div>
        </div>
        <nav>
          {NAV.map(({ id, label, icon: Icon }) => (
            <button key={id} className={`nav-item ${page === id ? "active" : ""}`} onClick={() => setPage(id)}>
              <Icon size={18} />
              <span>{label}</span>
              {id === "models" && sys && !allReady && <span className="dot" title="Setup needed" />}
            </button>
          ))}
        </nav>
        <JobStatus page={page} go={go} openProject={openProject} />
        <div className="hw-chip" title={hw ? `${hw.cpu}\n${hw.ram_gb} GB RAM` : ""}>
          <Cpu size={16} />
          <div>
            <div className="hw-main">{offline ? "Backend offline" : gpu ? gpu.name.replace("NVIDIA GeForce ", "") : hw ? "CPU only" : "Detecting…"}</div>
            {hw && !offline && (
              <div className="hw-sub">
                {hw.vram_mb ? `${(hw.vram_mb / 1024).toFixed(0)} GB VRAM · ` : hw.igpu && hw.backend === "vulkan" ? `${Math.round(hw.igpu.memory_mb / 1024)} GB shared · ` : ""}{hw.ram_gb} GB RAM · {hw.backend.toUpperCase()}
              </div>
            )}
          </div>
        </div>
      </aside>
      <main className="content">
        {offline && !updating && (
          <div className="banner error">Can't reach AI Image Generator. If you closed it from the tray icon, open it again from the Start menu.</div>
        )}
        <UpdateBanner onRestarting={setUpdating} />
        {page === "studio" && <Studio key={studioKey} sys={sys} goModels={() => setPage("models")} goLibrary={() => setPage("library")} />}
        {page === "image" && <ImageTool goModels={() => setPage("models")} canAnimate={!!sys?.video_ready}
          onAnimate={(ref) => { save("aiimagegen.videoStart", ref); setPage("video"); }} />}
        {page === "video" && <VideoTool goModels={() => setPage("models")} />}
        {page === "voice" && <VoiceTool goModels={() => setPage("models")} />}
        {page === "transcribe" && <TranscribeTool goModels={() => setPage("models")} />}
        {page === "library" && <Library goStudio={() => setPage("studio")} openProject={openProject} />}
        {page === "chat" && <Chat sys={sys} goModels={() => setPage("models")} />}
        {page === "models" && <Models sys={sys} />}
      </main>
      {intro && <LaunchAnimation onDone={() => setIntro(false)} />}
    </div>
  );
}
