"""Activity providers for the panels (see activity.py): each reads the work state its panel already keeps and turns it
into chat live-card items. A panel that isn't loaded yet simply has no items. CAST registers its own provider
(characters.activity_items)."""
import os
import sys
import time

import activity
import core

RECENT_S = activity.KEEP_DONE_S       # finished work shown for this long
LIVE = ("queued", "running")


def _mod(name):
    m = sys.modules.get(name)
    if m:
        return m
    return next((v for k, v in list(sys.modules.items()) if k.endswith("." + name)), None)


def _recent(t):
    """Finished within the card window. No end time (a panel that never stamps one, e.g. a cancel) counts as just now:
    activity.py then stamps the first time it saw it finished and drops the card after the window."""
    return not t or time.time() - float(t) < RECENT_S


def _fresh(t, hours=24):
    """Waiting for the person: shown while it is under a day old (an old parked project shouldn't haunt the chat)."""
    return bool(t) and time.time() - float(t) < hours * 3600


def _lib(name):
    """A lab library file name → thumbnail URL (images and videos; audio has none)."""
    n = str(name or "").split("/")[-1]
    if n.lower().endswith((".png", ".jpg", ".jpeg", ".webp", ".gif", ".mp4", ".webm", ".mov", ".mkv")):
        return "/thumb/" + n
    return None


def _users(sub):
    d = os.path.join(core.DATA, sub)
    try:
        return [u for u in os.listdir(d) if os.path.isdir(os.path.join(d, u))]
    except OSError:
        return []


# ── Studio apps (freefield): its own GPU queue, with stage + ComfyUI progress on each job ──────────────────────────
def studio_items():
    ff = _mod("freefield")
    if not ff:
        return []
    out = []
    for j in ff.jobs(None, 40):
        if j.get("status") not in LIVE and not _recent(j.get("finished") or j.get("started") or j.get("created")):
            continue
        pr = j.get("progress") or {}
        files = j.get("files") or []
        out.append({"id": j["id"], "title": j.get("name") or j.get("app"), "state": j.get("status"), "user": j.get("user"),
                    "step": j.get("name") or "", "stage": j.get("stage") or None, "pct": pr.get("pct"),
                    "started": j.get("started") or j.get("created"), "finished": j.get("finished"), "error": j.get("error"),
                    "thumb": _lib(files[0]) if files and j.get("status") == "done" else None, "open": "mmlStudio:" + str(j.get("app") or "")})
    return out


# ── Motion Studio (motion_wizard): one project file per video ─────────────────────────────────────────────────────
def motion_items():
    mw = _mod("motion_wizard")
    if not mw:
        return []
    out = []
    for u in _users("motion_wizard"):
        try:
            rows = mw.listing(u)
        except Exception:
            continue
        for p in rows:
            st = p.get("state")
            if not (st == "running" or (st == "waiting" and _fresh(p.get("updated")))
                    or (st in ("done", "error", "stopped") and _recent(p.get("updated")))):
                continue
            pg = p.get("progress") or {}
            job = (pg.get("job") or {}).get("id")
            state = {"running": "running", "waiting": "waiting", "done": "done", "error": "error", "stopped": "cancelled"}[st]
            out.append({"id": p["id"], "title": p.get("title") or "video", "state": state, "user": u,
                        "step": ("needs you: " + str(p.get("wait") or "your OK")) if st == "waiting" else (pg.get("now") or ""),
                        "stage": None if job else (pg.get("detail") or None), "pct": None if job else pg.get("pct"), "job": job,
                        "started": p.get("created"), "finished": None if st == "running" else p.get("updated"),
                        "error": p.get("error"), "thumb": _lib((p.get("src") or "").replace("lib:", "")),
                        "open": 'mmlMotion:{"run":"%s"}' % p["id"], "cancellable": st == "running"})
    return out


def motion_cancel(pid):
    mw, rm = _mod("motion_wizard"), _mod("remotion")
    if not mw:
        return
    mw._STOP[pid] = True
    for u in _users("motion_wizard"):
        p = mw.load(u, pid) if hasattr(mw, "load") else None
        if p and rm:
            for j in list(rm.JOBS.values()):           # a render in flight stops right away (same as the panel's Stop)
                if j.get("id") == (p.get("render") or {}).get("job") and j.get("status") == "running":
                    j["status"] = "cancelled"


# ── Kinetic editor renders (pct is 0..1) + other Remotion renders (pct 0..100) ─────────────────────────────────────
def _render_rows(mod, frac, skip=()):
    out = []
    for jid, j in list(getattr(mod, "JOBS", {}).items()):
        if j.get("user") in ("_pipeline",) or jid in skip:
            continue
        if j.get("status") not in LIVE and not _recent(j.get("finished")):
            continue
        pct = j.get("pct")
        if isinstance(pct, (int, float)) and frac:
            pct *= 100
        secs = j.get("dur")
        title = (j.get("purpose") or "video").replace("-", " ") + (" · %.0f s" % secs if isinstance(secs, (int, float)) else "")
        out.append({"id": jid, "title": title, "state": j.get("status"),
                    "user": j.get("user"), "step": "rendering the video", "stage": j.get("stage") or None, "pct": pct,
                    "started": j.get("started"), "finished": j.get("finished"), "error": j.get("error"),
                    "thumb": _lib(j.get("name")) if j.get("status") == "done" else None})
    return out


def kinetic_items():
    k = _mod("kinetic")
    rows = _render_rows(k, True) if k else []
    for r in rows:
        r["open"] = 'mmlMotion:{"editor":1}'
    return rows


def kinetic_cancel(jid):
    k = _mod("kinetic")
    if k and jid in k.JOBS and k.JOBS[jid].get("status") == "running":
        k.JOBS[jid]["status"] = "cancelled"


def remotion_items():
    rm, mw = _mod("remotion"), _mod("motion_wizard")
    if not rm:
        return []
    owned = set()                                     # renders a Motion Studio video owns show on that video's card
    if mw:
        for u in _users("motion_wizard"):
            try:
                for p in mw.listing(u):
                    if p.get("state") in ("running", "waiting") or _recent(p.get("updated")):
                        j = ((mw.load(u, p["id"]) or {}).get("render") or {}).get("job")
                        if j:
                            owned.add(j)
            except Exception:
                pass
    rows = _render_rows(rm, False, owned)
    for r in rows:
        r["open"] = "mmlMotion"
    return rows


def remotion_cancel(jid):
    rm = _mod("remotion")
    if rm and jid in rm.JOBS and rm.JOBS[jid].get("status") == "running":
        rm.JOBS[jid]["status"] = "cancelled"


# ── Video editor exports ──────────────────────────────────────────────────────────────────────────────────────────
def editor_items():
    ed = _mod("editor")
    if not ed:
        return []
    out = []
    for rid, r in list(ed.RENDERS.items()):
        if r.get("status") not in LIVE and not _recent(r.get("finished")):
            continue
        out.append({"id": rid, "title": r.get("name") or "export", "state": r.get("status"), "user": r.get("user"),
                    "step": "exporting the edit", "stage": r.get("stage") or None, "pct": r.get("pct"),
                    "started": r.get("started"), "finished": r.get("finished"), "error": r.get("error"),
                    "thumb": _lib(r.get("name")) if r.get("status") == "done" else None, "open": "mmlEditor"})
    return out


def editor_cancel(rid):
    ed = _mod("editor")
    r = ed and ed.RENDERS.get(rid)
    if r and r.get("status") == "running":
        r["cancel"] = True
        p = r.get("_proc")
        if p:
            try:
                p.kill()
            except Exception:
                pass


# ── Downloader ────────────────────────────────────────────────────────────────────────────────────────────────────
def grab_items():
    g = _mod("grab")
    if not g:
        return []
    out = []
    for jid, j in list(g.JOBS.items()):
        st = {"canceled": "cancelled", "failed": "error"}.get(j.get("status"), j.get("status"))
        if st not in LIVE and not _recent(j.get("ended")):
            continue
        files = j.get("files") or []
        extra = " · ".join(x for x in (j.get("speed"), ("%s left" % j["eta"]) if j.get("eta") else "") if x)
        out.append({"id": jid, "title": j.get("title") or j.get("url"), "state": st, "user": j.get("user"),
                    "step": "downloading as %s" % (j.get("mode") or "file").upper(),
                    "stage": ((j.get("stage") or "") + (" · " + extra if extra else "")) or None, "pct": j.get("pct"),
                    "started": j.get("created"), "finished": j.get("ended"), "error": j.get("error"),
                    "thumb": (_lib(files[0]) if files else j.get("thumb")) if st == "done" else None, "open": "mmlGrab"})
    return out


def grab_cancel(jid):
    g = _mod("grab")
    j = g and g.JOBS.get(jid)
    if j and j.get("status") in LIVE:
        j["status"] = "canceled"


# ── Node flow runs ────────────────────────────────────────────────────────────────────────────────────────────────
def flow_items():
    nf = _mod("nodeflow")
    if not nf:
        return []
    out = []
    for rid, r in list(nf.RUNS.items()):
        st = {"stopped": "cancelled"}.get(r.status, r.status)
        if st not in LIVE and not _recent(r.finished):
            continue
        nodes = r.nodes or {}
        busy = [n for n in nodes.values() if n.get("status") == "running"]
        done = sum(1 for n in nodes.values() if n.get("status") == "done")
        outs = [o.get("url") for n in nodes.values() for o in n.get("outs") or [] if o.get("kind") in ("image", "video")]
        out.append({"id": rid, "title": (r.g or {}).get("name") or "flow", "state": st, "user": r.user,
                    "step": "node %d of %d%s" % (min(done + 1, len(nodes)), len(nodes),
                                                 (" · " + busy[0].get("note")) if busy and busy[0].get("note") else ""),
                    "job": r.job, "started": r.started, "finished": r.finished, "error": r.error,
                    "thumb": outs[-1] if outs and st == "done" else None, "open": "mmlFlow"})
    return out


def flow_cancel(rid):
    nf = _mod("nodeflow")
    r = nf and nf.RUNS.get(rid)
    if r:
        r.stop = True
        if r.job:
            r.h["cancel"](r.job)


# ── Series: episode runs + the picture queue ─────────────────────────────────────────────────────────────────────
def series_items():
    sr, se = _mod("series_run"), _mod("series")
    if not sr or not se:
        return []
    out = []
    for u in _users("series"):
        d = os.path.join(core.DATA, "series", u)
        for f in os.listdir(d):
            if not f.endswith(".run.json") and not f.endswith(".queue.json"):
                continue
            sid = f.split(".")[0]
            try:
                name = (se.load(u, sid) or {}).get("name") or "series"
            except Exception:
                name = "series"
            if f.endswith(".run.json"):
                run = sr.load_run(u, sid) or {}
                st = run.get("state")
                if st not in ("running",) and not (st in ("done", "stopped", "paused") and _recent(run.get("updated"))):
                    continue
                step = run.get("step") or {}
                label = sr.LABEL.get(step.get("kind"), step.get("kind") or "")
                out.append({"id": sid + "/run", "title": name, "user": u,
                            "state": {"running": "running", "done": "done", "stopped": "cancelled", "paused": "cancelled"}[st],
                            "step": ("episode %s · %s" % (run.get("ep") or "", label)).strip(" ·") + (
                                " %s" % (step["i"] + 1) if isinstance(step.get("i"), int) else ""),
                            "job": step.get("job"), "started": run.get("started"),
                            "finished": None if st == "running" else run.get("updated"), "error": run.get("error"),
                            "open": "mmlSeries:" + sid})
            else:
                for x in (sr.queue_status(u, sid) or {}).get("items") or []:
                    if x.get("state") not in LIVE and not _recent(x.get("done_t") or x.get("t")):
                        continue
                    out.append({"id": "%s/q/%s" % (sid, x["id"]), "title": name, "user": u, "state": x.get("state"),
                                "step": x.get("label") or x.get("kind"), "job": x.get("job"),
                                "started": x.get("t"), "finished": x.get("done_t"), "error": x.get("error"),
                                "open": "mmlSeries:" + sid})
    return out


def series_cancel(item):
    sr = _mod("series_run")
    sid, _, rest = item.partition("/")
    for u in _users("series"):
        if not os.path.isfile(os.path.join(core.DATA, "series", u, sid + ".json")):
            continue
        if rest == "run":
            sr.control(u, sid, "stop")
        elif rest.startswith("q/"):
            sr.queue_cancel(u, sid, rest[2:])


# ── Production (one-sentence producer) ───────────────────────────────────────────────────────────────────────────
def production_items():
    pr = _mod("producer")
    if not pr:
        return []
    out = []
    for u in _users("produce"):
        try:
            rows = pr.listing(u)
        except Exception:
            continue
        for p in rows:
            st = p.get("state")
            if not (st == "running" or (st == "waiting" and _fresh(p.get("updated")))
                    or (st in ("done", "paused", "cancelled") and _recent(p.get("updated")))):
                continue
            run, pics = p.get("run") or {}, p.get("pictures") or {}
            pct = None
            if pics.get("total"):
                pct = 100.0 * (pics.get("done") or 0) / pics["total"]
            elif run.get("done") is not None and (run.get("done") or 0) + (run.get("left") or 0):
                pct = 100.0 * run["done"] / (run["done"] + run["left"])
            out.append({"id": p["id"], "title": p.get("title"), "user": u,
                        "state": {"running": "running", "waiting": "waiting", "done": "done", "paused": "cancelled",
                                  "cancelled": "cancelled"}[st],
                        "step": ("needs your OK: " if st == "waiting" else "") + str(p.get("label") or p.get("stage") or ""),
                        "stage": None, "pct": pct, "started": p.get("created"),
                        "finished": None if st == "running" else p.get("updated"), "error": p.get("error"),
                        "thumb": _lib(p.get("final")), "open": "mmlProjects:" + p["id"]})
    return out


def production_cancel(pid):
    pr = _mod("producer")
    for u in _users("produce"):
        if os.path.isfile(os.path.join(core.DATA, "produce", u, pid + ".json")):
            pr.control(u, pid, "pause")


_CC_KINDS = {"swap": "person swap", "simple": "person swap", "advanced": "multi-person swap", "dance": "copy a dance",
             "object": "object swap", "post": "post-processing", "picture": "picture to video"}


# ── CopyCat (runs in its own app; the lab only sees start / finish, no %) ──────────────────────────────────────────
def copycat_items():
    cc = _mod("copycat")
    if not cc:
        return []
    out = []
    try:                                          # the lab's own copy of each finished run (CopyCat's file name is not in the library)
        saved = cc._core().load_json(cc._saved_file(), {})
    except Exception:
        saved = {}
    for r in cc.runs():
        t0 = (r.get("startedAt") or 0) / (1000.0 if (r.get("startedAt") or 0) > 1e11 else 1.0)
        st = {None: "running", "succeeded": "done", "failed": "error", "expired": "error"}.get(r.get("status"), "done")
        if st == "running" and time.time() - t0 > 6 * 3600:       # a run the page never closed
            continue
        if st != "running" and not _recent(t0 + 1800 if not r.get("finishedAt") else r["finishedAt"] / 1000.0):
            continue
        kind = r.get("kind") or "run"
        stage = "rendering in CopyCat" if st == "running" else None
        if st == "running":                       # the CopyCat app knows its queue place (no step %: it drives ComfyUI itself)
            try:
                j = cc._SESSION.get("%s%s/api/jobs/%s" % (cc.UP, cc.BASE, r.get("id")), timeout=2).json()
                if j.get("queuePosition"):
                    stage = "waiting in CopyCat's queue (#%s)" % j["queuePosition"]
                elif j.get("status") == "queued":
                    stage = "waiting for the GPU"
            except Exception:
                pass
        out.append({"id": r.get("id"), "title": _CC_KINDS.get(kind, kind.replace("_", " ")), "state": st,
                    "user": "owner", "step": "%s clip%s" % (r.get("clips") or 1, "" if (r.get("clips") or 1) == 1 else "s")
                    if st == "running" else "", "stage": stage,
                    "started": t0, "error": "the run failed" if st == "error" else None,
                    "thumb": _lib(((saved.get(r.get("id")) or [None])[0]) if st == "done" else None), "open": "mmlCopyCat", "cancellable": False})
    return out


# ── Design canvas (ComfyArt): only a count of GPU renders in flight ───────────────────────────────────────────────
_DESIGN = {"t": None}


def design_items():
    ds = _mod("design")
    n = len(getattr(ds, "_ACTIVE", ()) or ()) if ds else 0
    if not n:
        _DESIGN["t"] = None
        return []
    _DESIGN["t"] = _DESIGN["t"] or time.time()
    return [{"id": "canvas", "title": "canvas", "state": "running", "user": "owner",
             "step": "%d render%s on the canvas" % (n, "" if n == 1 else "s"), "stage": "rendering", "started": _DESIGN["t"],
             "open": "mmlDesign"}]


# ── VIRAL Remix (owner) + caption renders ──────────────────────────────────────────────────────────────────────────
def remix_items():
    rx = _mod("remix")
    if not rx:
        return []
    out = []
    for r in rx.all_():
        st = {"failed": "error"}.get(r.get("status"), r.get("status"))
        if st not in LIVE and not _recent(r.get("updated")):
            continue
        att = r.get("attempts") or []
        best = r.get("best")
        lib = best.get("lib") if isinstance(best, dict) else (att[-1].get("lib") if att and st == "done" else None)
        out.append({"id": r["id"], "title": r.get("title") or "remix", "state": st, "user": "owner",
                    "step": "attempt %d" % len(att) if att else "", "stage": r.get("stage") or None,
                    "started": r.get("created"), "finished": None if st in LIVE else r.get("updated"), "error": r.get("error"),
                    "thumb": _lib(lib), "open": "mmlSocial:remix"})
    return out


def remix_cancel(rid):
    rx = _mod("remix")
    if rx:
        rx.cancel(rid)


def viral_items():
    v = _mod("viral")
    if not v:
        return []
    out = []
    for pid, c in list((v._STATE.get("captions") or {}).items()):
        st = {"failed": "error"}.get(c.get("status"), c.get("status"))
        if st not in LIVE and not _recent(c.get("t")):
            continue
        out.append({"id": "captions/" + str(pid), "title": "captions", "state": st, "user": "owner",
                    "step": "burning captions into a post", "stage": c.get("stage") or None, "started": c.get("t"),
                    "error": c.get("error"), "open": "mmlSocial:trends", "cancellable": False})
    return out


def register():
    P = activity.provide
    P("studio", "Studio", "diamond", "mmlStudio", studio_items, lambda i: _mod("freefield").cancel(i))
    P("motion", "Motion", "sparkle", "mmlMotion", motion_items, motion_cancel)
    P("kinetic", "Kinetic", "bolt", 'mmlMotion:{"editor":1}', kinetic_items, kinetic_cancel)
    P("remotion", "Motion render", "film", "mmlMotion", remotion_items, remotion_cancel)
    P("editor", "Editor", "scissors", "mmlEditor", editor_items, editor_cancel)
    P("grab", "Downloader", "download", "mmlGrab", grab_items, grab_cancel)
    P("flow", "Flow", "chain", "mmlFlow", flow_items, flow_cancel)
    P("series", "Series", "tv", "mmlSeries", series_items, series_cancel)
    P("production", "Production", "film", "mmlProjects", production_items, production_cancel)
    P("copycat", "CopyCat", "user", "mmlCopyCat", copycat_items, None)
    P("design", "Design", "pencil", "mmlDesign", design_items, None)
    P("remix", "Remix", "globe", "mmlSocial:remix", remix_items, remix_cancel)
    P("viral", "VIRAL", "globe", "mmlSocial:trends", viral_items, None)
