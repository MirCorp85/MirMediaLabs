"use client";

// "Add from Cast": pick characters built in the lab's Cast panel. CopyCat gets the same picture Cast's kit hands to
// every tool (/api/char/kit → picture: the CopyCat sheet, else the front view, else the hero), as a normal upload.
import { useEffect, useState } from "react";

type CastCard = { id: string; name: string; updated?: number; files: Record<string, string>; build?: { state?: string; cands?: string[] | null } };
export type CastPick = { file: File; name: string; id: string };

const THUMB_KEYS = ["copycat", "front", "hero", "ref_sheet", "face"];

function fileUrl(c: CastCard, f: string, w?: number) {
  return `/api/assets/file?id=${encodeURIComponent(c.id)}&f=${encodeURIComponent(f)}&t=${Math.round(c.updated ?? 0)}${w ? `&w=${w}` : ""}`;
}

const KIT_KEYS = ["copycat", "front", "hero"];          // what /api/char/kit can hand over as the picture

function thumbOf(c: CastCard) {
  const k = THUMB_KEYS.find((key) => c.files?.[key]);
  const cand = c.build?.cands?.[0];
  return k ? fileUrl(c, c.files[k], 240) : cand ? fileUrl(c, cand, 240) : null;
}

function usable(c: CastCard) {
  return KIT_KEYS.some((key) => c.files?.[key]);
}

// A Cast character → the picture CopyCat uploads, exactly what Cast's kit gives every tool.
export async function castCharacter(id: string): Promise<CastPick> {
  const kit = await fetch(`/api/char/kit?id=${encodeURIComponent(id)}`, { credentials: "same-origin" }).then((r) => r.json());
  if (!kit || kit.error) throw new Error(kit?.error || "that character is gone");
  const url: string | null = kit.picture || kit.hero;
  if (!url) throw new Error(`${kit.name || "This character"} has no picture yet: finish it in Cast first`);
  const blob = await fetch(url, { credentials: "same-origin" }).then((r) => {
    if (!r.ok) throw new Error(`could not load ${kit.name || "the character"}'s picture`);
    return r.blob();
  });
  const ext = blob.type === "image/jpeg" ? "jpg" : blob.type === "image/webp" ? "webp" : "png";
  const name = String(kit.name || "character").replace(/[^\w-]+/g, "_").slice(0, 40) || "character";
  return { file: new File([blob], `cast_${name}.${ext}`, { type: blob.type || "image/png" }), name: kit.name || name, id };
}

function openCast() {
  // inside the lab, Cast opens as its own panel; on its own, go to the Cast page
  try {
    const top = window.top as (Window & { mmlCast?: () => void }) | null;
    if (top && top !== window && typeof top.mmlCast === "function") { top.mmlCast(); return; }
  } catch { /* another origin: fall through */ }
  window.location.href = "/cast";
}

export function CastPicker({ room, onPick }: { room: number; onPick: (picks: CastPick[]) => void }) {
  const [open, setOpen] = useState(false);
  const [list, setList] = useState<CastCard[] | null>(null);
  const [error, setError] = useState("");
  const [busy, setBusy] = useState("");
  const [chosen, setChosen] = useState<string[]>([]);

  useEffect(() => {
    if (!open) return;
    setList(null); setError(""); setChosen([]);
    fetch("/api/char", { credentials: "same-origin" })
      .then((r) => r.json())
      .then((d) => setList((d.characters ?? []) as CastCard[]))
      .catch(() => setError("Cast isn't reachable right now."));
  }, [open]);

  useEffect(() => {
    if (!open) return;
    const esc = (event: KeyboardEvent) => { if (event.key === "Escape") setOpen(false); };
    addEventListener("keydown", esc);
    return () => removeEventListener("keydown", esc);
  }, [open]);

  async function add(ids: string[]) {
    setBusy(ids.join()); setError("");
    try {
      const picks = [];
      for (const id of ids) picks.push(await castCharacter(id));
      onPick(picks);
      setOpen(false);
    } catch (e) {
      setError(e instanceof Error ? e.message : String(e));
    } finally {
      setBusy("");
    }
  }

  function toggle(id: string) {
    if (room <= 1) { void add([id]); return; }
    setChosen(chosen.includes(id) ? chosen.filter((x) => x !== id) : chosen.length < room ? [...chosen, id] : chosen);
  }

  const ready = list ?? [];
  return (<>
    <button type="button" className="cast-add" onClick={() => setOpen(true)}>Add from Cast</button>
    {open && (
      <div className="cast-pick" role="dialog" aria-modal="true" aria-label="Add a character from Cast" onClick={() => setOpen(false)}>
        <div className="cast-box" onClick={(event) => event.stopPropagation()}>
          <div className="cast-head">
            <h3>Add from Cast</h3>
            <button type="button" className="remove" aria-label="Close" onClick={() => setOpen(false)}>×</button>
          </div>
          <p className="hint">{room > 1 ? `Pick up to ${room}. ` : ""}CopyCat uses the same picture Cast made for it (the CopyCat sheet, else the front view).</p>
          {error && <p className="cast-err">{error}</p>}
          {list === null && !error && <p className="hint">Loading your characters…</p>}
          {list !== null && !ready.length && (
            <div className="cast-empty">
              <p>No Cast characters yet.</p>
              <button type="button" className="cast-add" onClick={openCast}>Open Cast to make one</button>
            </div>
          )}
          {!!ready.length && (
            <div className="cast-grid">
              {ready.map((c) => {
                const on = chosen.includes(c.id);
                return (
                  <button type="button" key={c.id} className={`cast-card${on ? " on" : ""}`} disabled={!!busy || !usable(c)} onClick={() => toggle(c.id)}>
                    {thumbOf(c) ? <img src={thumbOf(c) ?? ""} alt="" loading="lazy" /> : <div className="cast-none" />}
                    <span>{c.name || "Character"}</span>
                    {!usable(c) && <small>{c.build?.state === "running" ? "still building in Cast" : c.build?.state === "pick" ? "pick its hero in Cast first" : "no picture yet: finish it in Cast"}</small>}
                    {busy.split(",").includes(c.id) && <small>adding…</small>}
                  </button>
                );
              })}
            </div>
          )}
          {room > 1 && !!ready.length && (
            <div className="cast-foot">
              <button type="button" className="cast-add" disabled={!chosen.length || !!busy} onClick={() => add(chosen)}>
                Add {chosen.length || ""} character{chosen.length === 1 ? "" : "s"}
              </button>
            </div>
          )}
        </div>
      </div>
    )}
  </>);
}
