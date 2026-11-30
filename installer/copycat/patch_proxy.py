"""Fix live progress (and turn on live sampling previews) in comfy-api-proxy 0.1.6. Setup runs this after installing the proxy.

The proxy throttles progress frames across nodes, so the next node's start is always dropped and the
page sits on the last node. It also sends a node's files only when the whole job ends, so mask previews
never arrive mid-run. Drop this once a proxy release fixes both.

Live sampling previews follow the lab's live_preview setting (sharp | fast | off), read per job from the
prefs file named in COPYCAT_PREFS (the lab passes it when it starts the proxy).
"""
import importlib.util
import pathlib
import sys

FIXES = {
    "app.py": [
        (
            """\
        bridge = JobEventBridge(
            self.comfyui, job_id, client_id=client_id, snapshot=snapshot, session=self.session
        )
""",
            """\
        bridge = JobEventBridge(
            self.comfyui,
            job_id,
            client_id=client_id,
            snapshot=snapshot,
            node_outputs=lambda node_id, output: self._outputs(job_id, {"outputs": {node_id: output}}, base),
            session=self.session,
        )
""",
        ),
        (
            """        if extra_data:
            payload["extra_data"] = extra_data
""",
            """        # Ask ComfyUI for live sampling previews (the lab's live_preview setting, read per job).
        extra_data = dict(extra_data or {})
        extra_data.setdefault("preview_method", _lab_preview_method())
        if extra_data:
            payload["extra_data"] = extra_data
""",
        ),
        (
            """def _b64url_decode(s: str) -> bytes:
""",
            """def _lab_preview_method() -> str:
    \"\"\"The lab's live_preview setting (sharp | fast | off) from COPYCAT_PREFS -> ComfyUI preview_method.\"\"\"
    import os
    try:
        with open(os.environ.get("COPYCAT_PREFS") or "", encoding="utf-8") as f:
            pick = str(json.load(f).get("live_preview") or "sharp")
    except (OSError, ValueError, AttributeError):
        pick = "sharp"
    return {"sharp": "taesd", "fast": "latent2rgb", "off": "none"}.get(pick, "taesd")


def _b64url_decode(s: str) -> bytes:
""",
        ),
    ],
    "realtime.py": [
        (
            """\
StatusSnapshotFn = Callable[[], Awaitable[dict[str, Any]]]
""",
            """\
StatusSnapshotFn = Callable[[], Awaitable[dict[str, Any]]]
NodeOutputsFn = Callable[[str, dict[str, Any]], list[dict[str, Any]]]
""",
        ),
        (
            """\
        snapshot: StatusSnapshotFn,
        session: aiohttp.ClientSession,
""",
            """\
        snapshot: StatusSnapshotFn,
        node_outputs: NodeOutputsFn,
        session: aiohttp.ClientSession,
""",
        ),
        (
            """\
        self._snapshot = snapshot
        self._session = session
        self._last_progress_emit = 0.0
""",
            """\
        self._snapshot = snapshot
        self._node_outputs = node_outputs
        self._session = session
        self._last_progress_emit = 0.0
        self._last_progress_node: str | None = None
""",
        ),
        (
            """\
                    if self._is_executed_text(msg.data):
                        for frame in await self._reconcile_outputs(seen_outputs):
""",
            """\
                    if self._is_executed_text(msg.data):
                        # /history only lists a prompt's outputs once it has
                        # finished, so surface this node's files from the frame.
                        data = json.loads(msg.data)["data"]
                        live = self._node_outputs(str(data["node"]), data.get("output") or {})
                        for frame in self._final_outputs({"outputs": live}, seen_outputs):
                            yield frame
                        for frame in await self._reconcile_outputs(seen_outputs):
""",
        ),
        (
            """\
            now = time.monotonic()
            if now - self._last_progress_emit < _THROTTLE_SECONDS:
                return []
            self._last_progress_emit = now
            return [sse_frame("progress", self._translate_progress(mtype, data))]
""",
            """\
            progress = self._translate_progress(mtype, data)
            now = time.monotonic()
            # Throttle step updates of one node only: ComfyUI sends an empty
            # progress_state when a node finishes and the next node's start a
            # few ms later, so throttling across nodes always dropped the start.
            node = progress["current_node"]
            if node == self._last_progress_node and now - self._last_progress_emit < _THROTTLE_SECONDS:
                return []
            self._last_progress_emit = now
            self._last_progress_node = node
            return [sse_frame("progress", progress)]
""",
        ),
    ],
}

package = pathlib.Path(importlib.util.find_spec("comfy_api_proxy").origin).parent
for name, fixes in FIXES.items():
    path = package / name
    text = path.read_text(encoding="utf-8")
    if all(new in text for _, new in fixes):
        continue
    for old, new in fixes:
        if new in text:
            continue
        if text.count(old) != 1:
            sys.exit(f"Could not fix live progress in {path}. patch_proxy.py is written for comfy-api-proxy 0.1.6.")
        text = text.replace(old, new)
    path.write_text(text, encoding="utf-8", newline="\n")
    print(f"Fixed live progress in {path}")
