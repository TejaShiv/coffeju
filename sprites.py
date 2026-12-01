"""
Sprite sheet loading for coffeju.

Reads Aseprite-format JSON (as shipped with the Frakassets pack) so frame
rectangles, per-frame durations and animation tags all come from the data
rather than from a hardcoded grid guess.

Artwork: "Free Pets Pack" by Frakassets, CC BY 4.0 - see assets/CREDITS.txt
"""
from __future__ import annotations

import json
import os

from AppKit import (NSImage, NSMakeRect, NSGraphicsContext,
                    NSCompositingOperationSourceOver)

HERE = os.path.dirname(os.path.abspath(__file__))
ASSETS = os.path.join(HERE, "assets")

# Aseprite writes frame rects with the origin at the TOP-left of the sheet;
# AppKit's drawInRect_fromRect_ wants them from the BOTTOM-left.
NEAREST = 1          # NSImageInterpolationNone - keeps pixel art crisp


class SpriteSheet:
    def __init__(self, name: str, size: int = 48):
        self.name = name
        self.size = size
        meta_path = os.path.join(ASSETS, f"{name}_{size}px_scroller.json")
        with open(meta_path) as fh:
            data = json.load(fh)

        meta = data["meta"]
        png = os.path.join(ASSETS, meta["image"])
        self.image = NSImage.alloc().initWithContentsOfFile_(png)
        if self.image is None:
            raise FileNotFoundError(png)
        self.sheet_h = float(meta["size"]["h"])

        frames = data["frames"]
        self.tags: dict[str, list[tuple]] = {}
        for t in meta["frameTags"]:
            seq = []
            for i in range(t["from"], t["to"] + 1):
                f = frames[i]
                r = f["frame"]
                # flip y into AppKit's coordinate space
                rect = NSMakeRect(r["x"], self.sheet_h - r["y"] - r["h"],
                                  r["w"], r["h"])
                seq.append((rect, f.get("duration", 83) / 1000.0))
            self.tags[t["name"]] = seq

        self.total = {k: sum(d for _, d in v) for k, v in self.tags.items()}

    diagonals = False           # Frakassets art is 4-way only

    # Frakassets names its sides in full; collapse any diagonal to a cardinal.
    _CARD = {"N": "North", "S": "South", "E": "East", "W": "West",
             "NE": "North", "NW": "North", "SE": "South", "SW": "South"}

    _ALIAS = {"Tired": "Happy", "Alert": "Idle"}

    def resolve(self, action: str, direction: str) -> str:
        side = self._CARD.get(direction, "South")
        tag = f"{action}_{side}"
        if tag not in self.tags:
            tag = f"{self._ALIAS.get(action, 'Idle')}_{side}"
        return tag

    def has(self, tag: str) -> bool:
        return tag in self.tags

    def frame(self, tag: str, elapsed: float):
        """Frame rect for `tag` at `elapsed` seconds, looping."""
        seq = self.tags.get(tag)
        if not seq:
            return None
        span = self.total[tag]
        t = elapsed % span if span > 0 else 0.0
        for rect, dur in seq:
            if t < dur:
                return rect
            t -= dur
        return seq[-1][0]

    def draw(self, tag: str, elapsed: float, dest, alpha: float = 1.0):
        src = self.frame(tag, elapsed)
        if src is None:
            return
        ctx = NSGraphicsContext.currentContext()
        if ctx is not None:
            ctx.setImageInterpolation_(NEAREST)
        self.image.drawInRect_fromRect_operation_fraction_(
            dest, src, NSCompositingOperationSourceOver, alpha)


# --- oneko -----------------------------------------------------------------
# Cell coordinates lifted from spriteSets in adryd's oneko.js. The JS stores
# them as CSS background-position multipliers (negative), so a pair (-3, -2)
# there is column 3, row 2 here, counting rows from the TOP of the sheet.
ONEKO_CELLS = {
    "idle":         [(3, 3)],
    "alert":        [(7, 3)],
    "tired":        [(3, 2)],
    "scratchSelf":  [(5, 0), (6, 0), (7, 0)],
    "sleeping":     [(2, 0), (2, 1)],
    "N":  [(1, 2), (1, 3)],
    "NE": [(0, 2), (0, 3)],
    "E":  [(3, 0), (3, 1)],
    "SE": [(5, 1), (5, 2)],
    "S":  [(6, 3), (7, 2)],
    "SW": [(5, 3), (6, 1)],
    "W":  [(4, 2), (4, 3)],
    "NW": [(1, 0), (1, 1)],
}
ONEKO_CELL = 32

# Any sheet in oneko's 256x128 / 8x4 layout can be loaded by this class.
# oneko-swift ships 27 of them; drop a .png in assets/ and add it here.
ONEKO_SHEETS = {
    "oneko":     "oneko.gif",
    "oneko-dog": "oneko-dog.png",
}
ONEKO_FPS = 0.16            # the original runs about this fast

# What our action vocabulary means on oneko's sheet.
ONEKO_ACTIONS = {
    "Idle": "idle",
    "Sleep": "sleeping",
    "Happy": "scratchSelf",     # washing itself - its natural idle flourish
    "Tired": "tired",
    "Alert": "alert",
}


class OnekoSheet:
    """The classic 8x4 oneko.gif. Same surface as SpriteSheet so a Critter
    doesn't care which kind of animal it is."""
    diagonals = True
    size = ONEKO_CELL

    def __init__(self, name: str = "oneko"):
        self.name = name
        png = os.path.join(ASSETS, ONEKO_SHEETS.get(name, f"{name}.png"))
        self.image = NSImage.alloc().initWithContentsOfFile_(png)
        if self.image is None:
            raise FileNotFoundError(png)
        self.sheet_h = float(self.image.size().height)
        self.tags = {}
        for tag, cells in ONEKO_CELLS.items():
            self.tags[tag] = [
                NSMakeRect(col * ONEKO_CELL,
                           self.sheet_h - (row + 1) * ONEKO_CELL,
                           ONEKO_CELL, ONEKO_CELL)
                for col, row in cells
            ]

    def resolve(self, action: str, direction: str) -> str:
        if action == "Walk":
            return direction if direction in self.tags else "S"
        return ONEKO_ACTIONS.get(action, "idle")

    def has(self, tag):
        return tag in self.tags

    def frame(self, tag, elapsed):
        seq = self.tags.get(tag) or self.tags["idle"]
        return seq[int(elapsed / ONEKO_FPS) % len(seq)]

    def draw(self, tag, elapsed, dest, alpha=1.0):
        ctx = NSGraphicsContext.currentContext()
        if ctx is not None:
            ctx.setImageInterpolation_(NEAREST)
        self.image.drawInRect_fromRect_operation_fraction_(
            dest, self.frame(tag, elapsed), NSCompositingOperationSourceOver, alpha)


_cache: dict[tuple, SpriteSheet] = {}


def load(name: str, size: int = 48):
    """Sheets come in 16/32/48/64px. Draw a sheet at its own pixel size in
    points and a 2x Retina backing gives an exact 2x upscale - crisp pixels.
    Any other ratio makes some source pixels wider than others."""
    key = (name, size)
    if key not in _cache:
        _cache[key] = (OnekoSheet(name) if name in ONEKO_SHEETS
                       else SpriteSheet(name, size))
    return _cache[key]
