"""Small ComfyUI node packs the lab ships itself, written into the engine's custom_nodes folder.

They live here as text (not as files next to the app) so an app update brings them to installs that Setup already
finished: comfy.start() calls install() before it launches the engine, and ComfyUI loads them like any other pack.
"""
import os

PACKS = {
    # CopyCat's simple swap wires this node between the person mask and H3 Clip Shots (installer/copycat/lib/simple.ts).
    # Without it CopyCat stops with "Missing nodes: H3MaskToRoleMap".
    "mml-h3-role-map": '''"""H3MaskToRoleMap for CopyCat simple swaps: turns the mask of the person being replaced into an H3 role map,
so H3 Clip Shots outlines that person as <Subject 1>. Part of MIR MEDIA LABS (GPL-3.0)."""
import torch


class H3MaskToRoleMap:
    @classmethod
    def INPUT_TYPES(cls):
        return {"required": {"mask": ("MASK", {"tooltip": "The mask of the person being replaced (white = that person)."})}}

    RETURN_TYPES = ("H3_ROLE_MAP",)
    RETURN_NAMES = ("role_map",)
    FUNCTION = "convert"
    CATEGORY = "conditioning/minimax/context_loop"
    DESCRIPTION = "Mask of the replaced person -> an H3 role map with that person as <Subject 1>, for H3 Clip Shots outlines."

    def convert(self, mask):
        m = mask if mask.dim() == 3 else mask.reshape(-1, *mask.shape[-2:])
        return ((m > 0.5).to(torch.uint8),)


NODE_CLASS_MAPPINGS = {"H3MaskToRoleMap": H3MaskToRoleMap}
NODE_DISPLAY_NAME_MAPPINGS = {"H3MaskToRoleMap": "H3 Mask -> Role Map"}


# ── memory guard for H3 prompts (CopyCat) ───────────────────────────────────────────────────────────────────────────
# A CopyCat prompt loads the shot describer, SAM3, the ~15 GB H3 text encoder and the ~20 GB H3 model in one go. ComfyUI
# keeps earlier models staged in RAM and never unloads one dynamic model to make room for another, so on Windows the
# commit charge runs out and the engine aborts ("HostBuffer.read_file_slice failed"). Two small hooks free RAM first.
# They touch ComfyUI internals, so every step is guarded: if anything is missing the engine runs exactly as before.
import gc
import logging

try:
    import execution
    import comfy.model_management as mm
except Exception:                                    # not inside a ComfyUI engine
    execution = mm = None


def _uses_h3(prompt):
    try:
        return any("MiniMaxH3" in str((n or {}).get("class_type", "")) for n in prompt.values())
    except Exception:
        return False


def _cls(p):
    try:
        return type(p.model).__name__
    except Exception:
        return ""


def _commit_free_gb():
    """Free commit charge (RAM + page file) in GB on Windows; 99 elsewhere or on any error."""
    try:
        import ctypes
        import os
        if os.name != "nt":
            return 99.0

        class MS(ctypes.Structure):
            _fields_ = [("dwLength", ctypes.c_ulong), ("dwMemoryLoad", ctypes.c_ulong),
                        ("ullTotalPhys", ctypes.c_ulonglong), ("ullAvailPhys", ctypes.c_ulonglong),
                        ("ullTotalPageFile", ctypes.c_ulonglong), ("ullAvailPageFile", ctypes.c_ulonglong),
                        ("ullTotalVirtual", ctypes.c_ulonglong), ("ullAvailVirtual", ctypes.c_ulonglong),
                        ("ullAvailExtendedVirtual", ctypes.c_ulonglong)]
        ms = MS()
        ms.dwLength = ctypes.sizeof(MS)
        if not ctypes.windll.kernel32.GlobalMemoryStatusEx(ctypes.byref(ms)):
            return 99.0
        return ms.ullAvailPageFile / 2 ** 30
    except Exception:
        return 99.0


def _clean():
    mm.cleanup_models_gc()
    gc.collect()
    mm.soft_empty_cache()


if execution is not None and mm is not None:
    # A: an H3 prompt starts with nothing left over from the previous job
    _orig_exec = getattr(getattr(execution, "PromptExecutor", None), "execute_async", None)
    if _orig_exec is not None and not getattr(_orig_exec, "_mml_h3_clean", False):
        async def _exec_h3_clean(self, prompt, prompt_id, extra_data={}, execute_outputs=[]):
            if _uses_h3(prompt) and getattr(mm, "current_loaded_models", None):
                try:
                    mm.unload_all_models()
                    _clean()
                    logging.info("[MML] H3 prompt: unloaded leftover models first")
                except Exception as e:
                    logging.warning("[MML] H3 pre-clean skipped: %s", e)
            return await _orig_exec(self, prompt, prompt_id, extra_data, execute_outputs)
        _exec_h3_clean._mml_h3_clean = True
        execution.PromptExecutor.execute_async = _exec_h3_clean

    # B: when an H3 model loads, drop the other models this prompt used before it (describer, SAM3, ...)
    _orig_load = getattr(mm, "load_models_gpu", None)
    if _orig_load is not None and not getattr(_orig_load, "_mml_h3_swap", False):
        def _load_h3(models, *a, **kw):
            try:
                if any(_cls(m).startswith("MiniMaxH3") for m in models):
                    keep = set(id(m) for m in models)
                    drop_te = any(_cls(m) == "MiniMaxH3" for m in models) and _commit_free_gb() < 26
                    drop = []
                    for i in range(len(mm.current_loaded_models) - 1, -1, -1):
                        lm = mm.current_loaded_models[i]
                        p = lm.model
                        if p is None or id(p) in keep:
                            continue
                        c = _cls(p)
                        if c.startswith("MiniMaxH3") and not (drop_te and "TEModel" in c):
                            continue
                        if lm.model_unload(1e32):
                            drop.append(i)
                    for i in sorted(drop, reverse=True):
                        mm.current_loaded_models.pop(i)
                    if drop:
                        _clean()
                        logging.info("[MML] H3 load: freed %d other model(s) first", len(drop))
            except Exception as e:
                logging.warning("[MML] H3 load pre-drop skipped: %s", e)
            return _orig_load(models, *a, **kw)
        _load_h3._mml_h3_swap = True
        mm.load_models_gpu = _load_h3
''',
}


def install(custom_nodes):
    """Write every pack that is missing or out of date. Returns the names it wrote ([] when the folder isn't there:
    an engine the lab didn't install is left alone)."""
    wrote = []
    if not os.path.isdir(custom_nodes):
        return wrote
    for name, src in PACKS.items():
        p = os.path.join(custom_nodes, name, "__init__.py")
        try:
            if os.path.isfile(p) and open(p, encoding="utf-8").read() == src:
                continue
            os.makedirs(os.path.dirname(p), exist_ok=True)
            with open(p, "w", encoding="utf-8", newline="\n") as f:
                f.write(src)
            wrote.append(name)
        except OSError:
            pass
    return wrote
