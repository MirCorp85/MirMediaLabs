"""PANEL ACTIVITY — what each panel (CAST, CopyCat, Design, Studio apps, Motion …) is doing right now, for the live
progress cards in the main chat.

Panels don't keep a second copy of their state: each one registers a small *provider* that reads the state it already
has and returns its work items. A panel without a convenient state can push items instead (track / finish). This
module merges both, fills in the live render stage + percent from the lab job an item is waiting on (medialab JOBS),
keeps finished items on screen for a while (so a result shows even when the panel forgets the item at once), and
serves them at /api/activity.

Item fields a provider may return (all optional except id):
    id, title, state ('queued'|'running'|'waiting' (needs the person)|'done'|'error'|'cancelled'), step (the panel's own step line, e.g.
    "hero candidate 2/4"), stage (live stage text), pct (0-100), started, finished (epoch s), error, result (a lab
    library file name: shown via /thumb/<name>) or thumb (any URL), open (URL that opens the item), job (lab job id
    whose stage/progress fill in stage/pct), user (owner id), cancellable (bool)
"""
import threading
import time

KEEP_DONE_S = 10 * 60          # a finished card stays this long, then leaves the chat
_LOCK = threading.Lock()
PROVIDERS = {}                  # key -> {"label", "icon", "url", "items": fn() -> [item], "cancel": fn(id) | None}
_PUSHED = {}                    # (key, id) -> item, for panels that push (track/finish)
_SEEN = {}                      # (key, id) -> last item seen live; carries finished items for KEEP_DONE_S
_HK = {}                        # job(jid) -> public job dict
_CACHE = {}                     # key -> (t, items)
CACHE_S = 1.5


def provide(key, label, icon, url, items=None, cancel=None):
    """Register a panel. items() → list of item dicts (see module doc); cancel(item_id) stops one."""
    PROVIDERS[key] = {"label": label, "icon": icon, "url": url, "items": items, "cancel": cancel}


def track(key, item_id, **fields):
    """Push-style: create or update one item of a panel."""
    with _LOCK:
        it = _PUSHED.setdefault((key, str(item_id)), {"id": str(item_id), "state": "running", "started": time.time()})
        it.update({k: v for k, v in fields.items()})


def finish(key, item_id, state="done", **fields):
    """Push-style: mark an item finished (done / error / cancelled)."""
    track(key, item_id, state=state, finished=time.time(), **fields)


def _job_live(it):
    """Fill stage / pct from the lab job this item waits on (the panel's own text wins)."""
    jid = it.get("job")
    if not jid or "job" not in _HK:
        return
    j = _HK["job"](jid) or {}
    pr = j.get("progress") or {}
    if not it.get("stage"):
        st = (pr.get("what") or j.get("stage") or "").strip(" .…")
        if j.get("status") == "queued":
            st = "waiting for the GPU"
        if st:
            it["stage"] = st
    if it.get("pct") is None:
        if isinstance(pr.get("pct"), (int, float)):
            it["pct"] = pr["pct"]
        elif isinstance(pr.get("value"), (int, float)) and pr.get("max"):
            it["pct"] = 100.0 * pr["value"] / pr["max"]


def snapshot(visible=lambda user: True):
    """Every panel's current items (+ recently finished), newest first, filtered by visible(user_id)."""
    now = time.time()
    live = {}
    for key, pv in list(PROVIDERS.items()):
        got, c = [], _CACHE.get(key)
        if c and now - c[0] < CACHE_S:            # several open pages poll every 2 s: read each panel's state once
            got = c[1]
        elif pv["items"]:
            try:
                got = pv["items"]() or []
            except Exception as e:                 # a broken provider must never break the chat
                print("[activity] %s: %s" % (key, e))
            _CACHE[key] = (now, got)
        for it in got:
            if it and it.get("id") is not None:
                live[(key, str(it["id"]))] = dict(it, id=str(it["id"]))
    with _LOCK:
        for k, it in list(_PUSHED.items()):
            live.setdefault(k, dict(it))
            if it.get("state") in ("done", "error", "cancelled") and now - (it.get("finished") or now) > KEEP_DONE_S:
                _PUSHED.pop(k, None)
        for k, it in live.items():
            prev = _SEEN.get(k)
            it["started"] = it.get("started") or (prev or {}).get("started") or now
            it["state"] = it.get("state") or "running"
            if it["state"] in ("done", "error", "cancelled") and not it.get("finished"):
                it["finished"] = (prev or {}).get("finished") or now     # first time we see it finished
            _SEEN[k] = it
        for k, prev in list(_SEEN.items()):        # gone from its panel: it ended (the panel forgot it)
            if k in live:
                continue
            if prev.get("state") in ("queued", "running", "waiting"):
                prev = dict(prev, state="done", finished=now, stage=None, pct=None, thumb=None, result=None)   # result unknown
                _SEEN[k] = prev
            if now - (prev.get("finished") or now) > KEEP_DONE_S:
                _SEEN.pop(k, None)
        rows = []
        for (key, iid), it in _SEEN.items():
            if it.get("state") in ("done", "error", "cancelled") and now - (it.get("finished") or now) > KEEP_DONE_S:
                continue
            if not visible(it.get("user")):
                continue
            pv = PROVIDERS.get(key) or {}
            r = dict(it, key=key, uid="%s:%s" % (key, iid), panel=pv.get("label") or key, icon=pv.get("icon") or "sparkle",
                     open=it.get("open") or pv.get("url"), cancellable=bool(pv.get("cancel")) and it.get("cancellable", True))
            rows.append(r)
    for r in rows:
        if r["state"] in ("queued", "running"):
            _job_live(r)
        else:
            r["pct"] = None
        r.pop("user", None)
        if r.get("error"):                         # a card shows one readable line, not a stack trace
            lines = [x.strip() for x in str(r["error"]).splitlines() if x.strip()]
            pick = next((x for x in reversed(lines) if x.lower().startswith(("error", "runtimeerror", "valueerror"))), None)
            r["error"] = (pick or (lines[0] if lines else ""))[:240]
    rows.sort(key=lambda r: (r["state"] not in ("queued", "running", "waiting"), -(r.get("started") or 0)))
    return rows


def cancel(uid):
    key, _, iid = (uid or "").partition(":")
    pv = PROVIDERS.get(key)
    if not pv or not pv.get("cancel"):
        return False
    pv["cancel"](iid)
    _CACHE.pop(key, None)
    return True


def owner_of(uid):
    with _LOCK:
        key, _, iid = (uid or "").partition(":")
        it = _SEEN.get((key, iid))
        return it.get("user") if it else None


def register(app, hk):
    """hk: job(jid) → public job, visible(user_id) → bool, json (flask.jsonify), request."""
    from flask import jsonify, request
    _HK.update(hk)

    @app.route("/api/activity")
    def activity_list():
        return jsonify({"items": snapshot(hk["visible"]), "t": time.time()})

    @app.route("/api/activity/cancel", methods=["POST"])
    def activity_cancel():
        u = (request.get_json(silent=True) or {}).get("uid") or ""
        if not hk["visible"](owner_of(u)):
            return jsonify({"error": "not yours"}), 403
        try:
            ok = cancel(u)
        except Exception as e:
            return jsonify({"error": str(e)[:300]}), 500
        return (jsonify({"ok": True}) if ok else (jsonify({"error": "this panel can't cancel from the chat"}), 400))
