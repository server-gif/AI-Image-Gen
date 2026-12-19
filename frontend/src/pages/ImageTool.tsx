import { useEffect, useRef, useState } from "react";
import { Clapperboard, Cloud, Download, ExternalLink, FolderOpen, ImagePlus, KeyRound, Loader2, RotateCcw, Trash2, Wand2, X } from "lucide-react";
import { api, fmtAbout, post, save, store, type Creation, type Estimates, type Job, type ToolOptions } from "../api";
import { PageLoading, Segmented, ago, ctrlEnter, fmtSecs } from "../components/ToolKit";
import { STYLES } from "./Studio";

type Quality = "fast" | "best";
type Form = {
  prompt: string; negative: string; model: string; aspect: string; style: string; count: number; seed: string; real: boolean;
  quality: Quality;
};
const EMPTY: Form = {
  prompt: "", negative: "", model: "", aspect: "portrait", style: "none", count: 1, seed: "", real: true, quality: "fast",
};
/** What the backend attaches to an image job (see /api/tools/image). */
type ImageInfo = { prompts?: string[]; count?: number; aspect?: string; total?: number; done?: number };
const RATIO: Record<string, string> = { portrait: "9 / 16", square: "1 / 1", landscape: "16 / 9" };
const isActive = (j: Job) => j.kind === "image" && (j.status === "queued" || j.status === "running");
// Real photo mode doesn't apply to these (they are meant to look drawn or rendered)
const NON_PHOTO = ["anime", "3d", "watercolor", "comic"];
const IDEAS = [
  "A cozy tea stall on a rainy Mumbai street at dusk, warm lights, reflections on the wet road",
  "A red panda astronaut floating inside a space station, soft light, detailed",
  "Minimal flat illustration of a lighthouse at sunrise, pastel colors",
];

/** Prompt → picture, with any installed image model. */
export default function ImageTool({ goModels, onAnimate, canAnimate }: {
  goModels: () => void; onAnimate: (ref: string) => void; canAnimate: boolean;
}) {
  const [opts, setOpts] = useState<ToolOptions | null>(null);
  const [form, setForm] = useState<Form>(() => ({ ...EMPTY, ...store<Partial<Form>>("aiimagegen.imageForm", {}) }));
  const [items, setItems] = useState<Creation[]>([]);
  const [error, setError] = useState<string | null>(null);
  const [open, setOpen] = useState<Creation | null>(null);
  const [est, setEst] = useState<Estimates | null>(null);   // this PC's timings (refreshed after each run)
  // Pictures being made: every Create adds a job; they are painted one after another and each picture
  // replaces its placeholder in the gallery as soon as it is saved. The form stays free for the next prompt.
  const [queue, setQueue] = useState<Job[]>([]);
  const seen = useRef<Map<string, number>>(new Map());   // job id -> pictures done, to refresh the gallery

  const load = () => {
    api<Creation[]>("/api/creations/image").then(setItems).catch(() => {});
    api<Estimates>("/api/estimates").then(setEst).catch(() => {});
  };
  useEffect(() => {
    api<ToolOptions>("/api/tools/options").then(setOpts).catch((e) => setError(e.message));
    load();
  }, []);
  useEffect(() => save("aiimagegen.imageForm", form), [form]);

  const set = (patch: Partial<Form>) => setForm((f) => ({ ...f, ...patch }));
  const [keyText, setKeyText] = useState("");
  const onlineModels = opts?.online_image_models ?? [];
  const local = opts?.image_models ?? [];
  const model = form.model && (local.some((m) => m.id === form.model) || onlineModels.some((m) => m.id === form.model))
    ? form.model : opts?.active.image || local[0]?.id || onlineModels[0]?.id || "";
  const online = onlineModels.find((m) => m.id === model);       // picked an online model (Google / Meta)
  const canCreate = form.prompt.trim().length >= 2 && !!model && (!online || online.ready);
  const perPicture = form.quality === "fast" ? est?.picture_fast_s : est?.picture_s;
  const waiting = queue.reduce((n, j) => n + Math.max(0, ((j.info as ImageInfo)?.total ?? 1) - ((j.info as ImageInfo)?.done ?? 0)), 0);

  // Follow the image jobs (also ones started before this page was opened).
  const poll = async () => {
    const all = await api<Job[]>("/api/jobs").catch(() => null);
    if (!all) return;
    let changed = false;
    for (const j of all.filter((x) => x.kind === "image" && seen.current.has(x.id))) {
      const done = (j.info as ImageInfo)?.done ?? 0;
      if (done !== seen.current.get(j.id)) { seen.current.set(j.id, done); changed = true; }
      if (!isActive(j)) {
        seen.current.delete(j.id);
        changed = true;
        if (j.status === "error") setError(j.error || "Something went wrong");
      }
    }
    const active = all.filter(isActive).sort((a, b) => b.created - a.created);    // newest first, like the gallery
    for (const j of active) if (!seen.current.has(j.id)) seen.current.set(j.id, (j.info as ImageInfo)?.done ?? 0);
    setQueue(active);
    if (changed) load();
  };
  useEffect(() => { poll(); }, []); // eslint-disable-line react-hooks/exhaustive-deps
  useEffect(() => {
    if (!queue.length) return;
    const t = setInterval(poll, 1500);
    return () => clearInterval(t);
  }, [queue.length > 0]); // eslint-disable-line react-hooks/exhaustive-deps

  async function generate() {
    if (!canCreate) return;
    setError(null);
    try {
      const j = await post<Job>("/api/tools/image", {
        prompt: form.prompt.trim(), negative: form.negative, model, aspect: form.aspect, style: form.style,
        count: form.count, seed: form.seed.trim() ? Number(form.seed) : -1, real: form.real && !online, quality: form.quality,
      });
      seen.current.set(j.id, 0);
      setQueue((q) => [j, ...q]);
      set({ prompt: "" });          // ready for the next idea while this one is painted
    } catch (e: any) {
      setError(e.message);
    }
  }

  async function saveKey(key: string) {
    if (!online) return;
    setError(null);
    try {
      await api("/api/online/key", { method: "PUT", body: JSON.stringify({ provider: online.provider, key }) });
      setKeyText("");
      setOpts(await api<ToolOptions>("/api/tools/options"));
    } catch (e: any) {
      setError(e.message);
    }
  }

  const cancelJob = (j: Job) => post(`/api/jobs/${j.id}/cancel`).catch(() => {}).then(poll);

  async function remove(c: Creation) {
    if (!confirm("Delete this image?")) return;
    await api(`/api/creations/image/${c.id}`, { method: "DELETE" });
    if (open?.id === c.id) setOpen(null);
    load();
  }

  const reuse = (c: Creation) => set({ prompt: c.prompt || "", negative: c.negative || "", model: c.model || "",
    aspect: c.aspect || "portrait", style: c.style || "none", seed: String(c.seed ?? ""), real: c.real ?? true,
    ...(c.quality === "fast" || c.quality === "best" ? { quality: c.quality } : {}) });

  if (!opts) return <PageLoading title="Image" subtitle="Describe a picture and your PC paints it. Nothing leaves your computer." error={error} />;
  if (!local.length && !onlineModels.length) {
    return (
      <div className="page">
        <header className="page-head"><h1>Image</h1></header>
        <div className="card empty">
          <ImagePlus size={28} />
          <h3>No image model yet</h3>
          <p className="muted">Download one in Models → Image (Z-Image Turbo or DreamShaper run well on 4 GB cards).</p>
          <button className="btn primary" onClick={goModels}>Open Models</button>
        </div>
      </div>
    );
  }

  return (
    <div className="page wide">
      <header className="page-head">
        <h1>Image</h1>
        <p className="muted">{online
          ? `Describe a picture and ${online.provider_name} makes it online with your API key.`
          : "Describe a picture and your PC paints it. Nothing leaves your computer."}</p>
      </header>
      {error && <div className="banner error"><span>{error}</span><button className="icon-btn" onClick={() => setError(null)}><X size={16} /></button></div>}

      <div className="tool">
        <aside className="card tool-form">
          <label className="lbl">Describe the image</label>
          <textarea rows={5} value={form.prompt} placeholder="e.g. A tea garden in Assam at sunrise, mist over the hills"
            onChange={(e) => set({ prompt: e.target.value })}
            onKeyDown={ctrlEnter(generate, canCreate)} />
          {!form.prompt && (
            <div className="chips tight">
              {IDEAS.map((i) => <button key={i} className="chip" onClick={() => set({ prompt: i })}>{i.split(",")[0]}</button>)}
            </div>
          )}

          <label className="lbl">Model</label>
          <select value={model} onChange={(e) => set({ model: e.target.value })}>
            {local.length > 0 && (
              <optgroup label="On this PC (free, private)">
                {local.map((m) => <option key={m.id} value={m.id}>{m.name}</option>)}
              </optgroup>
            )}
            {onlineModels.length > 0 && (
              <optgroup label="Online (your API key, paid per picture)">
                {onlineModels.map((m) => <option key={m.id} value={m.id}>{m.name}{m.ready ? "" : " · add key"}</option>)}
              </optgroup>
            )}
          </select>
          {!local.length && (
            <p className="muted tiny">No image model on this PC yet. <button className="link" onClick={goModels}>Download one in Models</button> to paint for free, offline.</p>
          )}
          {online && (
            <div className="online-note">
              <p className="tiny"><Cloud size={13} /> Your prompt is sent to {online.provider_name} and the picture is made on their
                servers, billed to your API key ({online.price}). The API has no free tier: the free pictures in
                the {online.provider === "google" ? "Gemini app" : "Meta AI app"} don't apply here.</p>
              {online.ready ? (
                <p className="tiny row wrap"><KeyRound size={13} /> {online.provider_name} API key saved on this PC.
                  <button className="link" onClick={() => { if (confirm(`Remove your ${online.provider_name} API key from this PC?`)) saveKey(""); }}>Remove key</button></p>
              ) : (
                <>
                  <label className="lbl">{online.provider_name} API key</label>
                  <div className="row">
                    <input type="password" value={keyText} placeholder="Paste your API key" autoComplete="off"
                      onChange={(e) => setKeyText(e.target.value)} onKeyDown={(e) => { if (e.key === "Enter" && keyText.trim()) saveKey(keyText); }} />
                    <button className="btn small" disabled={!keyText.trim()} onClick={() => saveKey(keyText)}>Save</button>
                  </div>
                  <p className="muted tiny">{online.key_help}. <a href={online.key_url} target="_blank" rel="noreferrer">Get a key <ExternalLink size={11} /></a> · kept only on this PC.</p>
                </>
              )}
            </div>
          )}

          <label className="lbl">Shape</label>
          <Segmented value={form.aspect} onChange={(aspect) => set({ aspect })}
            options={[["portrait", "Portrait 9:16"], ["square", "Square"], ["landscape", "Landscape 16:9"]]} />

          <label className="lbl">Style</label>
          <div className="styles">
            <button className={`style ${form.style === "none" ? "on" : ""}`} onClick={() => set({ style: "none" })}>
              <span className="swatch" style={{ background: "var(--card-2)" }} /> As written
            </button>
            {STYLES.map((st) => (
              <button key={st.id} className={`style ${form.style === st.id ? "on" : ""}`} onClick={() => set({ style: st.id })}>
                <span className="swatch" style={{ background: st.swatch }} /> {st.label}
              </button>
            ))}
          </div>

          {!online && <>
          <label className="toggle">
            <input type="checkbox" disabled={NON_PHOTO.includes(form.style)}
              checked={form.real && !NON_PHOTO.includes(form.style)} onChange={(e) => set({ real: e.target.checked })} />
            <span>Real photo (looks like a camera photo, not AI)</span>
          </label>
          <p className="muted tiny">
            {NON_PHOTO.includes(form.style)
              ? "Off for drawn styles. Pick As written, Cinematic or Photo to use it."
              : form.quality === "best"
                ? "Natural skin, real lighting, a face touch-up and film grain. Works with every model; takes about twice as long."
                : "Natural skin, real lighting and film grain. Choose Best quality below for the face touch-up too."}
          </p>

          <label className="lbl">Speed</label>
          <Segmented<Quality> value={form.quality} onChange={(quality) => set({ quality })}
            options={[["fast", "Fast"], ["best", "Best quality"]]} />
          <p className="muted tiny">
            {form.quality === "fast"
              ? "Skips the slow extras (face touch-up, full-detail decoding). Several times quicker on PCs without a graphics card."
              : "Adds a face touch-up and full-detail decoding. Slower, best for portraits."}
          </p>
          </>}

          <label className="lbl">How many</label>
          <Segmented value={form.count} onChange={(count) => set({ count })} options={[[1, "1"], [2, "2"], [3, "3"], [4, "4"]]} />

          {!online && <details className="adv">
            <summary className="lbl">Advanced</summary>
            <label className="lbl">Avoid (negative prompt)</label>
            <textarea rows={2} value={form.negative} placeholder="Leave empty for a sensible default" onChange={(e) => set({ negative: e.target.value })} />
            <label className="lbl">Seed (same seed + prompt = same image)</label>
            <input value={form.seed} placeholder="Random" inputMode="numeric" onChange={(e) => set({ seed: e.target.value.replace(/[^0-9]/g, "") })} />
          </details>}

          <button className="btn primary big full" disabled={!canCreate} onClick={generate} title="Ctrl+Enter">
            <Wand2 size={18} /> Create {form.count > 1 ? `${form.count} images` : "image"}
          </button>
          {waiting > 0 && (
            <p className="muted tiny">
              {waiting} picture{waiting > 1 ? "s" : ""} in line. Add more prompts any time: they are painted one after another
              (online pictures don't wait for the ones painting on this PC).
            </p>
          )}
          {perPicture != null && model === opts?.active.image && (
            <p className="muted tiny">About {fmtAbout(perPicture).replace("about ", "")} per picture on this PC{form.count > 1 ? `, ${fmtAbout(perPicture * form.count)} for ${form.count}` : ""}.</p>
          )}
        </aside>

        <section className="gallery-wrap">
          <div className="row between">
            <h3>Your images <span className="muted small">· {items.length}</span></h3>
            {items.length > 0 && <button className="btn ghost small" onClick={() => post("/api/creations/image/reveal")}><FolderOpen size={14} /> Open folder</button>}
          </div>
          {!items.length && !queue.length && <p className="muted small">Images you create appear here, saved on your PC.</p>}
          <div className="gallery">
            {queue.map((j) => {
              const info = (j.info || {}) as ImageInfo;
              const total = info.total ?? 1, done = info.done ?? 0;
              const left = Math.max(0, total - done);
              const painting = j.status === "running";
              // progress of the picture being painted now (the job's progress covers all of its pictures)
              const now = painting ? Math.max(0, Math.min(1, j.progress * total - done)) : 0;
              const prompt = info.prompts?.[0] ?? j.title.replace(/^Image: /, "");
              return Array.from({ length: left }, (_, k) => {
                const current = painting && k === left - 1;      // tiles are newest-first: the last one paints next
                return (
                  <figure key={`${j.id}-${k}`} className="creation card pending">
                    <div className="pending-media" style={{ aspectRatio: RATIO[info.aspect || "portrait"] }}>
                      {current ? (
                        <div className="pending-state">
                          <Loader2 size={20} className="spin" />
                          <span className="small">{j.stage.startsWith("Getting") || j.stage.startsWith("Asking") ? j.stage : `Painting… ${Math.round(now * 100)}%`}</span>
                          <div className="bar"><div style={{ width: `${Math.round(now * 100)}%` }} /></div>
                        </div>
                      ) : <div className="pending-state"><span className="small muted">Waiting in line</span></div>}
                    </div>
                    <figcaption>
                      <p className="clamp2 small">{prompt}</p>
                      <div className="row between">
                        <span className="muted tiny">{total > 1 ? `${done + left - k} of ${total}` : current ? "Painting" : "Waiting"}</span>
                        {k === 0 && <button className="icon-btn" title={total - done > 1 ? "Cancel these pictures" : "Cancel"} onClick={() => cancelJob(j)}><X size={15} /></button>}
                      </div>
                    </figcaption>
                  </figure>
                );
              });
            })}
            {items.map((c) => (
              <figure key={c.id} className="creation card">
                <button className="creation-media" onClick={() => setOpen(c)} title="View larger">
                  <img src={c.url} alt={c.prompt} loading="lazy" style={{ aspectRatio: `${c.width} / ${c.height}` }} />
                </button>
                <figcaption>
                  <p className="clamp2 small">{c.prompt}</p>
                  <div className="muted tiny">{c.model_name} · {fmtSecs(c.seconds)} · {ago(c.created)}</div>
                  <div className="row wrap">
                    <a className="icon-btn" href={c.url} download={`ai-image-generator-${c.id}.png`} title="Download"><Download size={15} /></a>
                    {canAnimate && <button className="icon-btn" title="Animate this picture" onClick={() => onAnimate(`image:${c.id}`)}><Clapperboard size={15} /></button>}
                    <button className="icon-btn" title="Use these settings again" onClick={() => reuse(c)}><RotateCcw size={15} /></button>
                    <button className="icon-btn" title="Delete" onClick={() => remove(c)}><Trash2 size={15} /></button>
                  </div>
                </figcaption>
              </figure>
            ))}
          </div>
        </section>
      </div>

      {open && (
        <div className="lightbox" onClick={() => setOpen(null)}>
          <img src={open.url} alt={open.prompt} onClick={(e) => e.stopPropagation()} />
          <div className="lightbox-bar" onClick={(e) => e.stopPropagation()}>
            <span className="small">{open.prompt}</span>
            <span className="muted tiny">{open.width}×{open.height}{open.seed != null ? ` · seed ${open.seed}` : ` · ${open.model_name}`}</span>
            <a className="btn small" href={open.url} download={`ai-image-generator-${open.id}.png`}><Download size={14} /> Download</a>
            {canAnimate && <button className="btn small" onClick={() => onAnimate(`image:${open.id}`)}><Clapperboard size={14} /> Animate</button>}
            <button className="icon-btn" onClick={() => setOpen(null)}><X size={16} /></button>
          </div>
        </div>
      )}
    </div>
  );
}
