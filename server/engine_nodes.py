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
