#!/usr/bin/env python3
"""
coffeju widget - a native macOS panel that watches for promo codes.

Behaves like Stickies: it sits at normal window level, so other windows cover
it and it stays out of your way. Pin it to keep it above everything. It raises
itself when a code actually arrives, and the menu bar cup summons it any time.

Codes are never left sitting on screen. A new one shows as "NEW CODE"; you
reveal it deliberately, and copying it clears the panel so a redeemed code
isn't still readable over your shoulder.

    python3 widget.py
"""
from __future__ import annotations

import fcntl, json, math, os, queue, random, signal, sys, threading, time, warnings
from datetime import datetime

import objc
warnings.filterwarnings("ignore", category=objc.ObjCPointerWarning)
from AppKit import (
    NSApp, NSApplication, NSPanel, NSView, NSTextField, NSButton, NSColor,
    NSFont, NSSound, NSPasteboard, NSPasteboardTypeString, NSVisualEffectView,
    NSScreen, NSTimer, NSMakeRect, NSImage, NSBezierPath, NSEdgeInsetsMake,
    NSImageResizingModeStretch, NSStatusBar, NSVariableStatusItemLength,
    NSGraphicsContext, NSCompositingOperationSourceOver, NSIntersectsRect,
    NSGradient, NSColorSpace,
    NSKernAttributeName, NSFontAttributeName, NSForegroundColorAttributeName,
    NSAttributedString, NSNormalWindowLevel, NSFloatingWindowLevel,
    NSBezierPath as BP, NSEvent, NSStatusWindowLevel,
    NSParagraphStyleAttributeName, NSMutableParagraphStyle,
    NSApplicationDidChangeScreenParametersNotification,
)
from Foundation import NSObject, NSNotificationCenter

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import coffeju as pw
import sprites

HERE = os.path.dirname(os.path.abspath(__file__))
ASSETS_DIR = os.path.join(HERE, "assets")
CFG = pw.load_config()

BORDERLESS, NONACTIVATING = 0, 1 << 7
MATERIAL = CFG.get("material", 6)
BLEND_BEHIND, STATE_ACTIVE, ACCESSORY = 0, 1, 1
JOIN_ALL_SPACES, STATIONARY = 1 << 0, 1 << 4

# 338pt is a macOS medium widget, measured off a screenshot of the real ones
# (the battery widget in that shot read 342 only because it was hovered, which
# scales a widget up about 1.2%).
W, H, PAD, RADIUS = 338, 128, 15, 19
TINT = float(CFG.get("tint", 0.34))   # black over the material; 0 = raw vibrancy
MENU_BAR_ICON = bool(CFG.get("menu_bar_icon", False))

# Spotlight route: Coffeju.app sends SIGUSR1 to this process. Python only runs
# a signal handler when the interpreter next executes bytecode, which under
# NSApp().run() means the next pulse_ tick - about 50ms. Set a flag there and
# act on it from the timer, where touching AppKit is safe.
_SUMMON = {"flag": False}


def _handle_summon(_signum, _frame):
    _SUMMON["flag"] = True
ACCENT = (1.00, 0.40, 0.12)
GREEN = (0.24, 0.86, 0.52)

IDLE, PENDING, REVEALED = "idle", "pending", "revealed"


def display_fingerprint() -> str:
    """Identifies this exact monitor arrangement. Positions are remembered
    per-layout, so plugging in or unplugging screens doesn't drag the widget
    somewhere unreachable - it just falls back to the default corner."""
    parts = []
    for s in NSScreen.screens():
        f = s.frame()
        parts.append(f"{f.origin.x:.0f},{f.origin.y:.0f},"
                     f"{f.size.width:.0f}x{f.size.height:.0f}")
    return "|".join(sorted(parts))


def save_config():
    """Persist ONLY the keys the app owns, merged into whatever is on disk.

    The widget holds config.json in memory for its whole run, so dumping that
    copy wholesale would silently revert anything changed on disk meanwhile -
    including the pin, if two writers raced. Read, merge, write.
    """
    path = os.path.join(HERE, "config.json")
    try:
        with open(path) as fh:
            on_disk = json.load(fh)
    except Exception:
        on_disk = {}
    for key in ("pinned", "positions"):
        if key in CFG:
            on_disk[key] = CFG[key]
    try:
        with open(path, "w") as fh:
            json.dump(on_disk, fh, indent=2)
    except Exception:
        pass


def rgb(c, a=1.0):
    return NSColor.colorWithSRGBRed_green_blue_alpha_(c[0], c[1], c[2], a)


def rounded_mask(radius: float):
    """Supported way to round an NSVisualEffectView - it clips the material."""
    d = radius * 2 + 1
    img = NSImage.alloc().initWithSize_((d, d))
    img.lockFocus()
    NSColor.blackColor().set()
    NSBezierPath.bezierPathWithRoundedRect_xRadius_yRadius_(
        NSMakeRect(0, 0, d, d), radius, radius).fill()
    img.unlockFocus()
    img.setCapInsets_(NSEdgeInsetsMake(radius, radius, radius, radius))
    img.setResizingMode_(NSImageResizingModeStretch)
    return img


def attributed(text, size, color, weight=0.0, kern=0.0, mono=False, align=None):
    """An attributed string carries no alignment of its own, so setting one on
    an NSTextField is ignored once setAttributedStringValue_ is used. Alignment
    has to ride along in a paragraph style."""
    font = (NSFont.monospacedSystemFontOfSize_weight_(size, weight) if mono
            else NSFont.systemFontOfSize_weight_(size, weight))
    attrs = {
        NSFontAttributeName: font,
        NSForegroundColorAttributeName: color,
        NSKernAttributeName: kern,
    }
    if align is not None:
        ps = NSMutableParagraphStyle.alloc().init()
        ps.setAlignment_(align)          # 0 left, 1 centre, 2 right
        attrs[NSParagraphStyleAttributeName] = ps
    return NSAttributedString.alloc().initWithString_attributes_(text, attrs)


def label(size, color, align=0):
    f = NSTextField.alloc().initWithFrame_(NSMakeRect(0, 0, 10, 10))
    f.setBezeled_(False); f.setDrawsBackground_(False)
    f.setEditable_(False); f.setSelectable_(False)
    f.setFont_(NSFont.systemFontOfSize_(size))
    f.setTextColor_(color)
    f.setAlignment_(align)          # AppKit: 0 left, 1 center, 2 right
    return f


def pill(frame, title, target, action):
    """A small translucent capsule button, Apple-ish and unobtrusive."""
    b = NSButton.alloc().initWithFrame_(frame)
    b.setBordered_(False)
    b.setWantsLayer_(True)
    b.layer().setCornerRadius_(frame.size.height / 2)
    b.layer().setBackgroundColor_(
        NSColor.colorWithWhite_alpha_(1.0, 0.13).CGColor())
    b.setAttributedTitle_(attributed(title, 11.5, NSColor.labelColor(),
                                     weight=0.45, kern=0.2))
    b.setTarget_(target)
    b.setAction_(action)
    return b


def icon_button(frame, symbol, target, action, scale=12.0):
    b = NSButton.alloc().initWithFrame_(frame)
    b.setBordered_(False)
    img = NSImage.imageWithSystemSymbolName_accessibilityDescription_(symbol, None)
    if img:
        img.setTemplate_(True)
        b.setImage_(img)
        b.setImagePosition_(2)       # NSImageOnly
    else:
        b.setTitle_("×")
    b.setContentTintColor_(NSColor.tertiaryLabelColor())
    b.setTarget_(target)
    b.setAction_(action)
    return b


PET_W, PET_H = W, 50        # full card width; critters stay inset
WIDGET_SPRITE = 48          # px sheet to request for Frakassets animals;
                            # oneko ignores this and uses its native 32px
GROUND = 2
ROAM_STOP = 54              # stay this far from the cursor, so clicks pass through
ROAM_SPEED = 210.0          # pt/sec
SLEEP_AFTER = 7.0           # seconds parked before dozing off
REST_AFTER = 20.0           # SECONDS of actual running between breathers.
                            # Time, not distance: distance meant the interval
                            # silently changed whenever a speed changed.
REST_MIN, REST_MAX = 1.2, 1.9
ARRIVE = 9.0                # pt from the slot before it counts as home
HOME_SPEED = 64.0           # pt/sec indoors (was 85)
ENCOUNTER_GAP = 44.0        # pt apart before they notice each other
ALERT_TIME = 0.85           # startle pause
HOP_TIME = 0.75             # vaulting a sleeping friend
HOP_HEIGHT = 17.0
CORNER_ROOM = 38.0          # less space than this behind you = no room to turn

# A hairline for the animals to stand on. A real prop sprite read as
# background clutter at this size; a single faint rule reads as floor.
PET_INSET = 30              # keep the animals clear of the rounded corners
# Raised from 0.42 / 0.07 by the 1.175x the old overlapping-rect draw was
# gaining from double-drawn seams, so dropping the beads does not also dim
# the line by 15%.
FLOOR_ALPHA = 0.49          # peak opacity of the accent, at the orange end
FLOOR_GREY = (0.42, 0.42, 0.47)

# Click feedback
POP_TIME = 0.30
POP_SCALE = 0.26            # how much bigger at the peak of the pop
CLICK_ALERT = 0.45          # seconds of the "!" sprite after a click
HIT_PAD = 10.0              # extra pt around a sprite that still counts as a hit
ROAM_PAD = 9.0              # transparent margin round a loose pet, same reason

# Floor accent: bright under an animal, dim where there isn't one.
FLOOR_DIM = 0.082
FLOOR_SIGMA = 36.0          # how far the glow reaches either side
FLOOR_SEGS = 96

# Roaming overwrites a critter's script, so keep the originals to restore.
HOME_SCRIPTS = {
    "oneko": [
        ("Idle", 3.0), ("Walk", 3.6), ("Happy", 2.4), ("Idle", 2.2),
        ("Walk", 3.0), ("Sleep", 6.0), ("Tired", 1.6),
    ],
    "oneko-dog": [
        ("Walk", 3.2), ("Idle", 2.4), ("Walk", 2.8), ("Happy", 2.2),
        ("Sleep", 5.0), ("Tired", 1.8), ("Walk", 2.4),
    ],
}


class Critter:
    """One animal: a looping script of (action, seconds) and a sprite sheet.

    `action` is an Aseprite tag prefix (Idle / Walk / Happy / Sleep) and `dir`
    one of South / East / North / West, so `tag` indexes the sheet directly.
    """
    def __init__(self, sheet_name, x, script):
        self.sheet = sprites.load(sheet_name, WIDGET_SPRITE)
        self.name = sheet_name
        # Draw each sheet at its own pixel size so Retina gives an exact 2x.
        self.draw_size = float(self.sheet.size)
        self.x = float(x)
        self.dir = "S"
        self.script = script
        self.idx = 0
        self.elapsed = 0.0
        self.anim_t = 0.0
        self.roaming = False
        self.alert_t = 0.0          # frozen, just spotted the other one
        self.hop_t = 0.0            # mid-vault over a sleeping friend
        self.pop_t = 0.0            # click acknowledgement

    @property
    def action(self):
        if self.alert_t > 0:
            return "Alert"
        return self.script[self.idx][0]

    def face_for_current(self):
        """Heading that suits whatever the script says to do right now.

        Walking has to go sideways - the N/S run frames are drawn head-on and
        read as a sprawl in a side-on panel. Everything else faces the viewer.
        """
        self.dir = ("E" if random.random() < 0.5 else "W") \
            if self.script[self.idx][0] == "Walk" else "S"

    @property
    def pop_scale(self):
        """1.0 normally; swells and settles after a click so the tap clearly
        registered."""
        if self.pop_t <= 0:
            return 1.0
        p = 1.0 - (self.pop_t / POP_TIME)
        return 1.0 + math.sin(p * math.pi) * POP_SCALE

    @objc.python_method
    def acknowledge(self):
        """Visible receipt for a click: startle, and a quick swell."""
        self.alert_t = CLICK_ALERT
        self.pop_t = POP_TIME

    @property
    def hop_offset(self):
        """A vertical arc. oneko has no jump frame, so the hop is motion
        rather than art - the walk cycle keeps playing while it rises."""
        if self.hop_t <= 0:
            return 0.0
        p = 1.0 - (self.hop_t / HOP_TIME)
        return math.sin(p * math.pi) * HOP_HEIGHT

    @property
    def tag(self):
        return self.sheet.resolve(self.action, self.dir)

    def advance(self, dt, xmin, xmax):
        if self.pop_t > 0:
            self.pop_t -= dt
        if self.alert_t > 0:              # rooted to the spot, ears up
            self.alert_t -= dt
            self.anim_t += dt
            return
        if self.hop_t > 0:
            self.hop_t -= dt
        self.elapsed += dt
        self.anim_t += dt
        if self.elapsed >= self.script[self.idx][1]:
            self.elapsed = 0.0
            self.anim_t = 0.0
            self.idx = (self.idx + 1) % len(self.script)
            self.face_for_current()

        if self.action == "Walk":
            step = HOME_SPEED * dt * (1 if self.dir == "E" else -1)
            self.x += step
            if self.x < xmin:
                self.x, self.dir = xmin, "E"
            elif self.x > xmax:
                self.x, self.dir = xmax, "W"


class PetView(NSView):
    """The animals at home in the panel. Click one and it leaves to roam."""
    def initWithFrame_(self, frame):
        self = objc.super(PetView, self).initWithFrame_(frame)
        if self is None:
            return None
        self.critters = []
        self.controller = None
        return self

    @objc.python_method
    def setup(self, critters, controller):
        self.critters = critters
        self.controller = controller

    def advance_(self, dt):
        home = [c for c in self.critters if not c.roaming]
        for c in home:
            c.advance(dt, PET_INSET, PET_W - PET_INSET)
        if len(home) == 2:
            self._encounter(home)
        self.setNeedsDisplay_(True)

    @objc.python_method
    def _encounter(self, home):
        """What happens when one walks into the other.

        Walking into someone asleep gets you a startle and then a vault over
        them; walking into someone awake gets you both startled and you turn
        around. Only the one actually moving reacts.
        """
        a, b = sorted(home, key=lambda c: c.x)
        gap = b.x - a.x
        if gap >= ENCOUNTER_GAP:
            return

        for mover, other in ((a, b), (b, a)):
            if mover.hop_t > 0 or mover.alert_t > 0:
                continue                      # already dealing with it
            if mover.action != "Walk":
                continue
            closing = (mover is a and mover.dir == "E") or \
                      (mover is b and mover.dir == "W")
            if not closing:
                continue
            # Turning only helps if there's somewhere to turn TO. Pinned
            # between the other animal and a wall, turning just bounces it
            # straight back into the same encounter next tick - that was the
            # jitter. In that case it goes over instead.
            xmin, xmax = float(PET_INSET), float(PET_W - PET_INSET)
            boxed_in = ((mover.dir == "E" and mover.x < xmin + CORNER_ROOM) or
                        (mover.dir == "W" and mover.x > xmax - CORNER_ROOM))

            if other.action == "Sleep" or boxed_in:
                mover.alert_t = ALERT_TIME * 0.5
                mover.hop_t = HOP_TIME        # vault clear and carry on
            else:
                mover.alert_t = ALERT_TIME
                mover.dir = "W" if mover.dir == "E" else "E"
                if other.alert_t <= 0 and other.action != "Sleep":
                    other.alert_t = ALERT_TIME * 0.6

        # last resort: if nobody is hopping, don't let them overlap
        if a.hop_t <= 0 and b.hop_t <= 0 and gap < 26:
            push = (26 - gap) / 2.0
            a.x = max(PET_INSET, a.x - push)
            b.x = min(PET_W - PET_INSET, b.x + push)

    @objc.python_method
    def rect_for(self, c):
        s = c.draw_size * c.pop_scale
        return NSMakeRect(c.x - s / 2, GROUND + c.hop_offset, s, s)

    def drawRect_(self, _r):
        self._draw_floor()
        for c in self.critters:
            if c.roaming:
                continue
            c.sheet.draw(c.tag, c.anim_t, self.rect_for(c))

    @objc.python_method
    def _draw_floor(self):
        """The accent follows the animals: it warms to orange and brightens
        under whoever is standing there, and falls away to a dim grey where
        nobody is.

        One gradient, not a row of filled rects. The rects used to be stepped
        by segw but drawn segw + 1 wide, so each overlapped its neighbour and
        the shared pixel got the colour twice - 1-(1-a)^2 instead of a, which
        beaded the line with 95 bright dots. A gradient has no seams to get
        wrong, and still re-reads the critter positions every frame.
        """
        home = [c for c in self.critters if not c.roaming]
        colors, locs = [], []
        for i in range(FLOOR_SEGS + 1):
            t = i / float(FLOOR_SEGS)
            x = t * PET_W
            f = (math.exp(-(min(abs(x - c.x) for c in home) / FLOOR_SIGMA) ** 2)
                 if home else 0.0)
            edge = min(1.0, t / 0.10, (1.0 - t) / 0.10)   # never meet the corners
            a = (FLOOR_DIM + (FLOOR_ALPHA - FLOOR_DIM) * f) * max(0.0, edge)
            colors.append(NSColor.colorWithSRGBRed_green_blue_alpha_(
                FLOOR_GREY[0] + (ACCENT[0] - FLOOR_GREY[0]) * f,
                FLOOR_GREY[1] + (ACCENT[1] - FLOOR_GREY[1]) * f,
                FLOOR_GREY[2] + (ACCENT[2] - FLOOR_GREY[2]) * f,
                max(0.0, a)))
            locs.append(t)
        grad = NSGradient.alloc().initWithColors_atLocations_colorSpace_(
            colors, locs, NSColorSpace.sRGBColorSpace())
        if grad:
            grad.drawInRect_angle_(NSMakeRect(0, GROUND, PET_W, 1.0), 0.0)

    @objc.python_method
    def hit_box(self, c):
        """Deliberately bigger than the sprite, and pinned to the floor rather
        than following the hop/pop - a target that moves while you're aiming
        at it is a target you miss."""
        s = c.draw_size
        pad = HIT_PAD
        return NSMakeRect(c.x - s / 2 - pad, GROUND - pad,
                          s + pad * 2, s + pad * 2)

    def mouseDown_(self, ev):
        p = self.convertPoint_fromView_(ev.locationInWindow(), None)
        best, best_d = None, 1e9
        for c in self.critters:
            if c.roaming:
                continue
            r = self.hit_box(c)
            if (r.origin.x <= p.x <= r.origin.x + r.size.width and
                    r.origin.y <= p.y <= r.origin.y + r.size.height):
                d = abs(p.x - c.x)          # nearest centre wins if they overlap
                if d < best_d:
                    best, best_d = c, d
        if best is not None and self.controller is not None:
            self.controller.release(best)


class RoamerView(NSView):
    """Content of a roaming pet's little window. Click sends it home."""
    def initWithFrame_(self, frame):
        self = objc.super(RoamerView, self).initWithFrame_(frame)
        if self is None:
            return None
        self.critter = None
        self.controller = None
        return self

    def drawRect_(self, _r):
        if self.critter is not None:
            c = self.critter
            s = c.draw_size * c.pop_scale
            box = c.draw_size + ROAM_PAD * 2
            off = (box - s) / 2.0                # centred in the padded window
            c.sheet.draw(c.tag, c.anim_t, NSMakeRect(off, off, s, s))

    def acceptsFirstMouse_(self, _ev):
        return True

    def mouseDownCanMoveWindow(self):
        return False

    def mouseDown_(self, _ev):
        if self.controller is not None and self.critter is not None:
            self.controller.toggle_roamer(self.critter)


class Roamer:
    """A pet loose on the desktop, chasing the cursor across every Space.

    The window is only as big as the sprite and the pet deliberately stops
    short of the cursor, so it never sits under your click.
    """
    def __init__(self, critter, origin, controller):
        self.critter = critter
        self.controller = controller
        self.mode = "chase"          # "chase" | "returning"
        self.parked = 0.0
        self.run_t = 0.0            # seconds spent actually running
        self.resting = False
        self.rest_t = 0.0
        sz = critter.draw_size + ROAM_PAD * 2
        self.win = Panel.alloc().initWithContentRect_styleMask_backing_defer_(
            NSMakeRect(origin[0], origin[1], sz, sz),
            BORDERLESS | NONACTIVATING, 2, False)
        self.win.setLevel_(NSStatusWindowLevel)
        self.win.setOpaque_(False)
        self.win.setBackgroundColor_(NSColor.clearColor())
        self.win.setHasShadow_(False)
        self.win.setCollectionBehavior_(JOIN_ALL_SPACES | STATIONARY)
        v = RoamerView.alloc().initWithFrame_(NSMakeRect(0, 0, sz, sz))
        v.critter = critter
        v.controller = controller
        self.win.setContentView_(v)
        self.view = v
        self.win.orderFrontRegardless()

    def close(self):
        self.win.orderOut_(None)
        self.win.close()

    def home_point(self):
        """Screen-space centre of this critter's slot in the panel.

        Recomputed every tick, so dragging the widget mid-journey just moves
        the destination.
        """
        ctl = self.controller
        wf = ctl.win.frame()
        pf = ctl.pet.frame()
        return (wf.origin.x + pf.origin.x + self.critter.x,
                wf.origin.y + pf.origin.y + GROUND + self.critter.draw_size / 2)

    def _face(self, dx, dy):
        """oneko's sheet has all 8 headings; Frakassets only has 4 and folds
        the diagonals down itself in resolve()."""
        c = self.critter
        dist = math.hypot(dx, dy) or 1.0
        nx, ny = dx / dist, dy / dist
        if c.sheet.diagonals:
            d = ("N" if ny > 0.5 else "S" if ny < -0.5 else "")
            d += ("E" if nx > 0.5 else "W" if nx < -0.5 else "")
            c.dir = d or ("E" if nx >= 0 else "W")
        else:
            c.dir = ("E" if dx > 0 else "W") if abs(dx) >= abs(dy) else \
                    ("N" if dy > 0 else "S")

    def _set_action(self, name, facing_south=False):
        c = self.critter
        if c.action != name:
            c.script = [(name, 9e9)]
            c.idx = 0
            c.anim_t = 0.0
            if facing_south:
                c.dir = "S"

    def update(self, dt):
        c = self.critter
        c.anim_t += dt
        if c.pop_t > 0:
            c.pop_t -= dt
        if c.alert_t > 0:
            # just clicked: hold still, show the "!" so the tap reads
            c.alert_t -= dt
            self.view.setNeedsDisplay_(True)
            return
        f = self.win.frame()
        cx = f.origin.x + f.size.width / 2
        cy = f.origin.y + f.size.height / 2

        if self.mode == "returning":
            self._return(dt, f, cx, cy)
        else:
            self._chase(dt, f, cx, cy)
        self.view.setNeedsDisplay_(True)

    def _breather(self, dt):
        """Returns True while the pet is standing still getting its breath
        back. Shared by chasing and going home - a long run is a long run
        either way."""
        if not self.resting:
            return False
        self.rest_t -= dt
        self._set_action("Tired", facing_south=True)
        if self.rest_t <= 0:
            self.resting = False
            self.run_t = 0.0
        return True

    def _clock_run(self, dt):
        self.run_t += dt
        if self.run_t >= REST_AFTER:
            self.resting = True
            self.rest_t = random.uniform(REST_MIN, REST_MAX)

    def _chase(self, dt, f, cx, cy):
        if self._breather(dt):
            return
        m = NSEvent.mouseLocation()
        dx, dy = m.x - cx, m.y - cy
        dist = math.hypot(dx, dy)
        if dist > ROAM_STOP:
            self.parked = 0.0
            self._set_action("Walk")
            self._face(dx, dy)
            step = min(ROAM_SPEED * dt, dist - ROAM_STOP)
            self.win.setFrameOrigin_((f.origin.x + dx / dist * step,
                                      f.origin.y + dy / dist * step))
            self._clock_run(dt)
        else:
            self.parked += dt
            self.run_t = 0.0              # caught up - no longer winded
            self._set_action("Sleep" if self.parked > SLEEP_AFTER else "Idle",
                             facing_south=True)

    def _return(self, dt, f, cx, cy):
        """Walk back to the panel at the ordinary pace, stopping for a breather
        when the trip is a long one - across several displays it really is."""
        tx, ty = self.home_point()
        dx, dy = tx - cx, ty - cy
        dist = math.hypot(dx, dy)

        if dist <= ARRIVE:
            self.controller.arrive_home(self.critter)
            return

        if self._breather(dt):
            return

        self._set_action("Walk")
        self._face(dx, dy)
        step = min(ROAM_SPEED * dt, dist)
        self.win.setFrameOrigin_((f.origin.x + dx / dist * step,
                                  f.origin.y + dy / dist * step))
        self._clock_run(dt)


class Dot(NSView):
    def initWithFrame_(self, frame):
        self = objc.super(Dot, self).initWithFrame_(frame)
        if self is None:
            return None
        self.setWantsLayer_(True)
        self.layer().setCornerRadius_(frame.size.width / 2)
        self._c = ACCENT
        self.layer().setBackgroundColor_(rgb(ACCENT).CGColor())
        return self

    def setColor_(self, c):
        self._c = c
        self.layer().setBackgroundColor_(rgb(c).CGColor())


class Panel(NSPanel):
    def canBecomeKeyWindow(self):
        return True


class Controller(NSObject):
    def init(self):
        self = objc.super(Controller, self).init()
        if self is None:
            return None
        self.q: queue.Queue = queue.Queue()
        self.pending: list[str] = []      # codes waiting to be revealed
        self.current = None
        self.state = IDLE
        self.pinned = bool(CFG.get("pinned", False))
        self.phase = 0.0
        self.running = True
        self.roamers: list = []
        self.critters = [
            Critter("oneko", 58, list(HOME_SCRIPTS["oneko"])),
            Critter("oneko-dog", 150, list(HOME_SCRIPTS["oneko-dog"])),
        ]
        self._build()
        if MENU_BAR_ICON:
            self._build_status_item()
        signal.signal(signal.SIGUSR1, _handle_summon)
        self._render()
        threading.Thread(target=self._worker, daemon=True).start()
        NSTimer.scheduledTimerWithTimeInterval_target_selector_userInfo_repeats_(
            0.15, self, b"drain:", None, True)
        NSTimer.scheduledTimerWithTimeInterval_target_selector_userInfo_repeats_(
            0.05, self, b"pulse:", None, True)
        return self

    # ------------------------------------------------------------- chrome
    def _build(self):
        vis = NSScreen.mainScreen().visibleFrame()
        pos, M = CFG.get("position", "bottom-right"), 24
        x = vis.origin.x + (M if "left" in pos else vis.size.width - W - M)
        y = (vis.origin.y + vis.size.height - H - M if "top" in pos
             else vis.origin.y + M)

        # a position remembered for this exact monitor arrangement wins
        self.fingerprint = display_fingerprint()
        saved = (CFG.get("positions") or {}).get(self.fingerprint)
        if saved and len(saved) == 2:
            x, y = float(saved[0]), float(saved[1])

        self.win = Panel.alloc().initWithContentRect_styleMask_backing_defer_(
            NSMakeRect(x, y, W, H), BORDERLESS | NONACTIVATING, 2, False)
        self.win.setOpaque_(False)
        self.win.setBackgroundColor_(NSColor.clearColor())
        self.win.setHasShadow_(True)
        self.win.setMovableByWindowBackground_(True)
        # Deliberately NOT CanJoinAllSpaces. That flag puts the card on every
        # space including the one a fullscreen app makes for itself, where it
        # floats over the video whatever its window level says. The cost is
        # that the card lives on the space it was opened on.
        self.win.setCollectionBehavior_(STATIONARY)
        # windowDidMove_ is an NSWindowDelegate callback: without this it is
        # never called, and every drag is forgotten.
        self.win.setDelegate_(self)
        NSNotificationCenter.defaultCenter().addObserver_selector_name_object_(
            self, b"screensChanged:",
            NSApplicationDidChangeScreenParametersNotification, None)
        self._apply_level()

        fx = NSVisualEffectView.alloc().initWithFrame_(NSMakeRect(0, 0, W, H))
        fx.setMaterial_(MATERIAL)
        fx.setBlendingMode_(BLEND_BEHIND)
        fx.setState_(STATE_ACTIVE)
        fx.setMaskImage_(rounded_mask(RADIUS))
        fx.setWantsLayer_(True)
        fx.layer().setBorderWidth_(0.5)
        fx.layer().setBorderColor_(
            NSColor.colorWithWhite_alpha_(1.0, 0.10).CGColor())
        self.win.setContentView_(fx)
        self.fx = fx

        # The popover material alone sits about 1.5x brighter than a system
        # widget on the same wallpaper. Shade it to match; the blur still
        # reads through because this only darkens what the material produced.
        if TINT > 0:
            shade = NSView.alloc().initWithFrame_(NSMakeRect(0, 0, W, H))
            shade.setWantsLayer_(True)
            shade.layer().setBackgroundColor_(
                NSColor.colorWithWhite_alpha_(0.0, TINT).CGColor())
            shade.layer().setCornerRadius_(RADIUS)
            shade.layer().setMasksToBounds_(True)
            fx.addSubview_(shade)

        self.dot = Dot.alloc().initWithFrame_(NSMakeRect(PAD, H - PAD - 9, 7, 7))
        fx.addSubview_(self.dot)

        wm = label(9, NSColor.tertiaryLabelColor())
        wm.setAttributedStringValue_(
            attributed("COFFEJU", 8.5, NSColor.tertiaryLabelColor(),
                       weight=0.35, kern=1.5))
        wm.setFrame_(NSMakeRect(PAD + 13, H - PAD - 11, 140, 13))
        fx.addSubview_(wm)

        self.pin_btn = icon_button(NSMakeRect(W - PAD - 36, H - PAD - 14, 16, 16),
                                   "pin", self, b"togglePin:")
        fx.addSubview_(self.pin_btn)
        self.close_btn = icon_button(NSMakeRect(W - PAD - 14, H - PAD - 14, 14, 14),
                                     "xmark", self, b"quit:")
        fx.addSubview_(self.close_btn)

        # y was 23 to clear the old status line; with that gone the floor
        # accent sits a pad's width off the bottom edge, like the side insets.
        self.pet = PetView.alloc().initWithFrame_(
            NSMakeRect((W - PET_W) / 2, 12, PET_W, PET_H))
        self.pet.setup(self.critters, self)
        fx.addSubview_(self.pet)

        # centre: headline + one action button, contents depend on state
        self.headline = label(13, NSColor.tertiaryLabelColor(), align=1)
        self.headline.setFrame_(NSMakeRect(0, 66, W, 24))
        fx.addSubview_(self.headline)

        self.action_btn = pill(NSMakeRect((W - 86) / 2, 34, 86, 24),
                               "Reveal", self, b"primaryAction:")
        fx.addSubview_(self.action_btn)

        self.win.orderFront_(None)

    def _build_status_item(self):
        self.item = NSStatusBar.systemStatusBar().statusItemWithLength_(
            NSVariableStatusItemLength)
        b = self.item.button()
        img = NSImage.imageWithSystemSymbolName_accessibilityDescription_(
            "cup.and.saucer.fill", None)
        if img:
            img.setTemplate_(True)
            b.setImage_(img)
        else:
            b.setTitle_("◉")
        b.setTarget_(self)
        b.setAction_(b"summon:")

    def _apply_level(self):
        self.win.setLevel_(NSFloatingWindowLevel if self.pinned
                           else NSNormalWindowLevel)

    # -------------------------------------------------------------- render
    def _render(self):
        self.pet.setHidden_(self.state != IDLE)
        if self.state == IDLE:
            self.headline.setStringValue_("")
            self.action_btn.setHidden_(True)
            self.dot.setColor_(ACCENT)
        elif self.state == PENDING:
            self.headline.setAttributedStringValue_(
                attributed("NEW CODE", 12.5, rgb(ACCENT), weight=0.6, kern=2.2,
                           align=1))
            self.action_btn.setAttributedTitle_(
                attributed("Reveal", 11.5, NSColor.labelColor(), weight=0.45))
            self.action_btn.setHidden_(False)
            self.dot.setColor_(GREEN)
        elif self.state == REVEALED:
            self.headline.setAttributedStringValue_(
                attributed(self.current or "", 19, rgb(ACCENT),
                           weight=0.6, mono=True, align=1))
            self.action_btn.setAttributedTitle_(
                attributed("Copy", 11.5, NSColor.labelColor(), weight=0.45))
            self.action_btn.setHidden_(False)
            self.dot.setColor_(GREEN)

        pin_img = NSImage.imageWithSystemSymbolName_accessibilityDescription_(
            "pin.fill" if self.pinned else "pin", None)
        if pin_img:
            pin_img.setTemplate_(True)
            self.pin_btn.setImage_(pin_img)
        self.pin_btn.setContentTintColor_(
            rgb(ACCENT) if self.pinned else NSColor.tertiaryLabelColor())

    # ------------------------------------------------------------- actions
    def windowDidMove_(self, _note):
        """A drag fires this continuously, so wait for it to stop before
        writing. Throttling instead would save a point from the middle of the
        drag and drop the one the user actually let go on."""
        if getattr(self, "_pos_timer", None):
            self._pos_timer.invalidate()
        self._pos_timer = (
            NSTimer.scheduledTimerWithTimeInterval_target_selector_userInfo_repeats_(
                0.35, self, b"flushPosition:", None, False))

    def flushPosition_(self, _t):
        self._pos_timer = None
        self.remember_position()

    @objc.python_method
    def remember_position(self):
        f = self.win.frame()
        CFG.setdefault("positions", {})[self.fingerprint] = [
            round(f.origin.x), round(f.origin.y)]
        save_config()

    def screensChanged_(self, _note):
        """launchd starts this at login, which can be before the external
        monitors come up. The widget then places itself for a one-screen
        layout; when the others arrive, move to the spot saved for the
        arrangement we actually ended up with."""
        fp = display_fingerprint()
        if fp == self.fingerprint:
            return
        self.fingerprint = fp
        saved = (CFG.get("positions") or {}).get(fp)
        if saved and len(saved) == 2:
            self.win.setFrameOrigin_((float(saved[0]), float(saved[1])))
        elif not self.on_any_screen():
            self.win.setFrameOrigin_(self.default_origin())

    @objc.python_method
    def on_any_screen(self):
        f = self.win.frame()
        return any(NSIntersectsRect(f, s.visibleFrame()) for s in NSScreen.screens())

    @objc.python_method
    def default_origin(self):
        vis = NSScreen.mainScreen().visibleFrame()
        return (vis.origin.x + vis.size.width - W - 24,
                vis.origin.y + 24)

    def togglePin_(self, _s):
        self.pinned = not self.pinned
        self._apply_level()
        if self.pinned:
            self.win.orderFront_(None)
        self._render()
        CFG["pinned"] = self.pinned
        save_config()

    def summon_(self, _s):
        """Menu bar cup: bring the panel forward wherever it is."""
        self.win.orderFrontRegardless()

    def primaryAction_(self, _s):
        if self.state == PENDING:
            self.current = self.pending.pop(0) if self.pending else self.current
            self.state = REVEALED
            self._render()
        elif self.state == REVEALED:
            pb = NSPasteboard.generalPasteboard()
            pb.clearContents()
            pb.setString_forType_(self.current or "", NSPasteboardTypeString)
            self.current = None
            # another code may have landed while this one was on screen
            self.state = PENDING if self.pending else IDLE
            self._render()

    @objc.python_method
    def release(self, critter):
        """Click in the panel: the pet steps out onto the desktop."""
        if critter.roaming:
            return
        # spawn it exactly where it was standing, in screen coordinates
        wf = self.win.frame()
        pf = self.pet.frame()
        # same sheet and size at home and abroad, so stepping out is seamless
        sx = wf.origin.x + pf.origin.x + critter.x - critter.draw_size / 2 - ROAM_PAD
        sy = wf.origin.y + pf.origin.y + GROUND - ROAM_PAD
        critter.roaming = True
        critter.acknowledge()
        critter.script = [("Walk", 9e9)]
        critter.idx = 0
        critter.anim_t = 0.0
        self.roamers.append(Roamer(critter, (sx, sy), self))
        self.pet.setNeedsDisplay_(True)

    @objc.python_method
    def toggle_roamer(self, critter):
        """Click a loose pet: send it walking home. Click it again while it's
        on the way and it gives up and goes back to chasing the cursor."""
        for r in self.roamers:
            if r.critter is critter:
                r.mode = "chase" if r.mode == "returning" else "returning"
                critter.acknowledge()
                r.run_t = 0.0
                r.resting = False
                r.parked = 0.0
                return

    @objc.python_method
    def arrive_home(self, critter):
        """It walked all the way back - fold it into the panel and let it pick
        its routine up again."""
        for r in list(self.roamers):
            if r.critter is critter:
                r.close()
                self.roamers.remove(r)
        critter.roaming = False
        critter.script = list(HOME_SCRIPTS[critter.name])
        critter.idx = 0
        critter.elapsed = 0.0
        critter.anim_t = 0.0
        # NOT a blind "S": the dog's routine opens with a Walk, and a walk
        # facing the viewer renders as the head-on run frame - a sprawl.
        critter.face_for_current()
        self.pet.setNeedsDisplay_(True)

    def quit_(self, _s):
        self.remember_position()
        self.running = False
        for r in list(self.roamers):
            r.close()
        NSApp().terminate_(None)

    # -------------------------------------------------------------- timers
    def pulse_(self, _t):
        if not self.running:
            return
        if _SUMMON["flag"]:
            _SUMMON["flag"] = False
            self.win.orderFrontRegardless()
        self.phase += 0.08
        self.dot.setAlphaValue_(0.35 + 0.65 * (math.sin(self.phase) + 1) / 2)
        if self.state == IDLE:
            self.pet.advance_(0.05)
        for r in list(self.roamers):
            r.update(0.05)

    def drain_(self, _t):
        try:
            while True:
                kind, payload = self.q.get_nowait()
                now = datetime.now().strftime("%H:%M")
                # The panel shows no status text - poll progress goes to the
                # log so the card stays quiet until there is a code to give.
                if kind == "status":
                    print(f"  {now} {payload}", file=sys.stderr, flush=True)
                elif kind in ("idle", "cold"):
                    total, src = payload[-2:]
                    print(f"  {now} watching · {total} items · {src}",
                          file=sys.stderr, flush=True)
                elif kind == "hit":
                    self.pending.append(payload)
                    if self.state == IDLE:
                        self.state = PENDING
                        self._render()
                    # a code is worth surfacing even when we're buried
                    self.win.orderFrontRegardless()
                    snd = NSSound.soundNamed_(CFG.get("sound", "Glass"))
                    if snd:
                        snd.play()
        except queue.Empty:
            pass

    # ------------------------------------------------------------- polling
    def _worker(self):
        con = pw.db()
        cold = con.execute("SELECT COUNT(*) FROM seen_items").fetchone()[0] == 0
        interval = CFG.get("poll_seconds", 90)
        while self.running:
            self.q.put(("status", "checking…"))
            try:
                items = pw.collect(CFG)
                found = []
                for it in items:
                    blob = f"{it['title']} {it['summary']}"
                    key = it["link"] or blob[:120]
                    if con.execute("SELECT 1 FROM seen_items WHERE key=?",
                                   (key,)).fetchone() is None:
                        con.execute("INSERT OR IGNORE INTO seen_items VALUES (?,?)",
                                    (key, datetime.now().isoformat()))
                    if not pw.matches_brand(blob, CFG):
                        continue
                    for code, conf, _c in pw.extract_codes(blob, CFG):
                        if pw.is_new_code(con, code, it["link"]):
                            found.append((code, conf))
                con.commit()
                if cold:
                    cold = False
                    self.q.put(("cold", (len(found), len(items), "feeds")))
                else:
                    for code, conf in found:
                        if conf == "medium" and not CFG.get("alert_on_medium"):
                            continue
                        self.q.put(("hit", code))
                    self.q.put(("idle", (len(items), "feeds")))
            except Exception as e:
                self.q.put(("status", f"error: {type(e).__name__}"))
            for _ in range(interval * 10):
                if not self.running:
                    return
                time.sleep(0.1)


def single_instance():
    """A launchd copy and a hand-started copy must not both appear - two
    overlapping translucent panels look exactly like a rendering bug."""
    lock = open(os.path.join(HERE, ".widget.lock"), "w")
    try:
        fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
    except OSError:
        print("coffeju is already running.")
        raise SystemExit(0)
    return lock


def main():
    _lock = single_instance()
    app = NSApplication.sharedApplication()
    app.setActivationPolicy_(ACCESSORY)
    ctrl = Controller.alloc().init()
    app.run()


if __name__ == "__main__":
    main()
