# coffeju

Watches public RSS feeds for freshly-dropped promo codes and dings you.
A native macOS panel sits on your desktop; a CLI does the same thing headless.

Python 3 + `requests` + `pyobjc` (both already on this machine). No API keys,
no logins, no scraping.

## The widget

```bash
python3 widget.py
```

338x128, frosted glass, bottom-right. It's a real `NSVisualEffectView`, so the
blur is the system's own and it follows light/dark mode automatically.

**It sits in the background.** Normal window level, like Stickies - other
windows cover it and it stays out of your way. It surfaces itself only when a
code actually arrives.

| | |
|---|---|
| **⌘Space → "coffeju"** | brings it forward any time |
| **pin icon** | keeps it above everything; turns orange when on. The choice is remembered. |
| **drag anywhere** | moves it |
| **x** | quits |

### How a code reaches you

Codes are never left sitting on screen where someone could read one over your
shoulder, or where a stale code outlives its promo.

1. **Idle** - the pets have the panel to themselves.
2. **A code lands** - the panel raises itself, dings, and says **NEW CODE**
   with a *Reveal* button. The dot goes green. It does not show the code yet.
3. **You click Reveal** - the code appears with a *Copy* button. It stays there
   indefinitely; nothing times out or clears behind your back.
4. **You click Copy** - the code goes to the clipboard, the panel goes blank
   again, and the pets come back.

If a second code arrives while one is on screen it queues, and the panel
returns to **NEW CODE** after you copy the first.

## The pets

A **cat** and a **dog** live in the panel while nothing else is
happening. Each runs its own loop of Idle / Walk / Happy / Sleep on a different
cycle length, so they drift out of sync and never look choreographed. They keep
their distance from each other automatically.

Both are oneko sprites - the classic 1980s desktop pet - so both have all 8
headings plus `idle`, `alert`, `tired`, `sleeping` and `scratchSelf`.

Any sheet in oneko's 256x128 / 8x4 layout drops straight in. oneko-swift ships
27 of them (fox, bunny, calico, eevee, tora, sakura...): put the `.png` in
`assets/`, add it to `ONEKO_SHEETS` in `sprites.py`, and name it in
`HOME_SCRIPTS` and the `Critter(...)` lines in `widget.py`. The loader keeps a
separate path for Aseprite-JSON sheets like the Frakassets pack, so both
formats work side by side.

Clicking a pet always acknowledges itself: it plays oneko's `alert` sprite and
swells ~26% for a moment (`POP_TIME`, `POP_SCALE`, `CLICK_ALERT`), so you can
see the tap landed before anything else happens. Same feedback in both
directions - sending one out and calling it back.

**Click a pet and it leaves the widget.** It gets its own small transparent
window, follows your cursor across every Space and display, and dozes off if
you leave it alone for seven seconds.

**Click it again and it walks home.** No teleporting - it turns around and
physically makes its way back to its slot in the panel at its ordinary pace,
and only folds back into the widget once it actually arrives. Across a
multi-display setup that genuinely takes a while, which is the point.

It tires on any long run - chasing the cursor across three displays counts
just as much as the walk home. After **20 seconds of actual running** it stops
for a 1-2 second breather on oneko's own `tired` sprite, then carries on.
Catching up to the cursor clears the fatigue counter, so short hops never
trigger it. Click a pet mid-journey home and it gives up and goes back to
chasing.

That interval is measured in seconds of running, not distance covered. It was
distance at first, which meant every speed change silently moved the rest
interval too.

The destination is recomputed every tick, so dragging the widget while a pet
is on its way just moves where it's headed.

The roaming window is only as big as the sprite, and while chasing, the pet
deliberately stops ~54pt short of your cursor so it never sits under your
click. Everything behind it stays clickable.

### The floor

A hairline across the full width of the card that **follows the animals**: it
brightens and warms to the accent orange directly under whoever is standing
there, and falls away to a dim grey where nobody is. Both ends fade to
transparent so it never collides with the rounded corners.

It's drawn as ~96 short segments rather than a fixed gradient, because the
bright points move every frame. Each segment's colour and opacity come from a
Gaussian falloff on the distance to the nearest animal
(`FLOOR_DIM`, `FLOOR_ALPHA`, `FLOOR_SIGMA`).

An actual prop sprite was tried here first and read as background clutter at
this size - a rule reads as floor, an object competes with the animals.

### Why the accent is one gradient

It used to be 96 filled rects, each stepped by `segw` but drawn `segw + 1`
wide. Every rect overlapped its neighbour, and a translucent fill drawn
twice gives `1-(1-a)^2` rather than `a` - so the shared pixel came out
about 1.6x too bright and the line was beaded with 95 dots. Widening the
card to 338 spread them out enough to notice.

A gradient has no seams to get wrong. Measured offscreen, the worst jump
between neighbouring samples went from 0.139 to 0.004. `FLOOR_ALPHA` and
`FLOOR_DIM` went up by the 1.175x the old draw was gaining from those
double-drawn seams, so losing the beads did not also dim the line 15%.

### Why clicks land

Three things had to be true before a single click worked reliably:

- **`acceptsFirstMouse_` returns True** on both views. A non-activating panel
  otherwise swallows the click that makes it key, so the first click does
  nothing and only the second registers.
- **`mouseDownCanMoveWindow` returns False**, or the panel treats a click on
  an animal as the start of a window drag.
- **The hit box is bigger than the sprite** (`HIT_PAD`) and is pinned to the
  floor rather than following the hop and pop - a target that moves while
  you're aiming at it is a target you miss. A loose pet's window carries a
  matching transparent margin (`ROAM_PAD`).

### Getting unstuck

Two animals meeting normally resolves by one turning around. That fails when
one is pinned between the other and a wall: it turns, immediately hits the
wall, turns back into the same encounter, and jitters on the spot. So if there
is less than `CORNER_ROOM` behind an animal when it would turn, it vaults over
instead and carries on - the same hop it uses to clear a sleeping friend.

### Artwork credit

The cat is **`oneko.gif` from [oneko.js](https://github.com/adryd325/oneko.js) by adryd** (MIT).
The dog is **`dog.png` from [oneko-swift](https://github.com/oneko-swift/oneko-swift)**,
generated from the original oneko XBM bitmaps, so it shares the cat's lineage.

Neither project licenses the *artwork*: oneko-swift states plainly that sprite
art in `Resources/` "is not covered by the MIT license - it belongs to its
original creators". That art traces to the X11 oneko by Masayuki Koba and the
oneko-sakura fork. Fine for a personal desktop pet; revisit before
distributing.

The Frakassets sheets are still in `assets/` if you want the shiba back -
**"Free Pets Pack" by [Frakassets](https://frakassets.itch.io/free-pets-pack)**,
[CC BY 4.0](https://creativecommons.org/licenses/by/4.0/), unmodified.

See `assets/CREDITS.txt`.

To swap in a different animal: the pack ships ten (bunny, cat, duckling, fox,
frog, hamster, hedgehog, piglet, puppy, turtle). Drop its `_48px_scroller` and
`_64px_scroller` PNG+JSON pairs into `assets/` and change the names in
`HOME_SCRIPTS` and the `Critter(...)` lines in `widget.py`.

## Setting it up on another Mac

```
git clone <your repo url> coffeju
cd coffeju
python3 -m pip install --user pyobjc-core pyobjc-framework-Cocoa requests
./install.sh
```

`install.sh` writes the LaunchAgent with paths derived from wherever you
cloned, so nothing needs editing by hand.

`config.json` is gitignored - it holds a private ntfy topic and per-monitor
window positions, neither of which should travel between machines. The first
run copies `config.example.json` into place; set `ntfy_topic` there if you
want phone pushes (see below). The widget finds its own corner on a new
display setup and remembers it from then on.

## Bringing it forward

⌘Space, type `coffeju`, Return.

`install.sh` builds `~/Applications/Coffeju.app` for this. Spotlight indexes
app bundles, not loose scripts, so the bundle is the whole trick - it carries
no interface of its own (`LSUIElement`), signals the running card with
SIGUSR1 and exits. If the card isn't running it asks launchd to start it.

Python only runs a signal handler when the interpreter next executes
bytecode, which under `NSApp().run()` means the next timer tick, so the
handler just sets a flag and `pulse_` acts on it ~50ms later. Touching
AppKit from the handler itself would not be safe.

There is no menu bar icon by default. Set `menu_bar_icon` to `true` for the
cup back. A Control Center item is not possible from here: macOS 26 does
support third-party controls, but only through a WidgetKit extension in a
signed app bundle.

## Sizing it like a system widget

338x128. The width was measured off a screenshot of real desktop widgets
rather than guessed: a clean (unhovered) medium widget came out at 338pt.
A second widget in the same shot measured 342 only because it was hovered,
which scales a widget up about 1.2% - worth knowing before you measure one.

The popover material on its own renders about 1.5x brighter than a system
widget over the same wallpaper, so `tint` lays black over it (0.34 by
default, from the same measurement). The blur still reads through; this
only darkens what the material already produced.

Changing `W` moves the right edge, since a saved position is a bottom-LEFT
origin. The 264 -> 338 change shifted every saved position 74pt left to
hold the right edge still, then clamped any that fell off their screen.

## Dragging and layering

Drag it anywhere, freely - there is no snapping.

Where you drop it is saved per monitor arrangement, and restored when those
monitors come back - including when they attach *after* login, which is the
normal case when launchd starts this at boot.

Unpinned it sits at normal window level and the collection behaviour is
`Stationary` only, deliberately **not** `CanJoinAllSpaces`. That flag puts
the card on every space including the one a fullscreen app makes for itself,
where it floats over the video whatever its level says. The trade is that
the card lives on the space it was opened on.

Pinned (the pin icon) it floats above everything on purpose.

Note that a pet you have sent roaming is a separate window at status level
and *does* join all spaces, so it can still cross a fullscreen video. Click
it to send it home.

## Autostart

Installed and running as a LaunchAgent:

```
~/Library/LaunchAgents/com.coffeju.widget.plist
```

macOS showed an "App Background Activity" notice when it registered - that's
expected. It appears in **System Settings -> General -> Login Items & Extensions**
under *Allow in the Background* as "Python Software Foundation".

```bash
launchctl kickstart -k gui/$(id -u)/com.coffeju.widget   # restart it
```

```bash
launchctl bootout gui/$(id -u)/com.coffeju.widget        # stop until next login
```

```bash
rm ~/Library/LaunchAgents/com.coffeju.widget.plist        # remove autostart for good
```

Quitting with the x does **not** make it come back - `KeepAlive` only restarts
on a crash, not a clean exit.

## Phone notifications (optional)

The CLI can also push to your phone. Install **ntfy** (iOS/Android, free),
then put a long random topic string in `config.json`:

```bash
python3 -c "import secrets; print('coffeju-' + secrets.token_hex(8))"
```

Subscribe to that same string in the ntfy app. Treat it as a password: ntfy
topics have no auth, so anyone who knows the string can read your alerts and
send you fake ones. That is why `config.json` is gitignored - never paste
your real topic into a README, an issue, or a screenshot.

## CLI

```bash
python3 coffeju.py --once     # one pass, print findings
python3 coffeju.py            # poll forever
python3 coffeju.py --reset    # forget seen history
```

First run is a **cold start**: it indexes everything already in the feeds and
alerts on none of it. Everything after that is genuinely new.

## Why it ignores most of the feed

The deal blogs in `feeds` post about every retailer there is, so an item has
to mention one of `brand_terms` before its codes count. Without that gate a
Walmart code fires a Dunkin alert - which is exactly what happened before
this existed.

`brand_terms` does two jobs: it is also folded into the stopword list, so a
brand name is never mistaken for a code. Keep the terms specific. `donuts`
was in there originally and let Krispy Kreme posts through; `STOPWORDS`
already covers `DONUTS`, so taking it out of `brand_terms` cost nothing.

Set `brand_filter` to `false` to catch every code on the feeds instead.

## How it decides something is a code

- **high** - a token introduced by the literal word *code* (`use code SHARETHEJOY`).
  This is what alerts.
- **medium** - a shouty `ALLCAPS` token in an item that already has 2+ promo
  keywords. Muted; set `alert_on_medium` to see them.

A stoplist kills the obvious noise (USA, TODAY, FREE, NOVEMBER...). Measured on
190 live items: 5 codes found, all real, zero false positives.

## config.json

| key | what it does |
|---|---|
| `position` | `bottom-right` (default), `top-right`, `bottom-left`, `top-left` |
| `menu_bar_icon` | show the cup in the menu bar (default `false`) |
| `pinned` | start pinned above other windows; the pin icon writes this back |
| `material` | vibrancy material: 6 popover (default), 13 HUD, 5 menu |
| `tint` | black laid over the material, 0-1 (default 0.34); `0` for raw vibrancy |
| `poll_seconds` | default 90 |
| `sound` | any name from `/System/Library/Sounds` |
| `alert_on_medium` | surface lower-confidence hits |
| `brand_terms`, `news_queries`, `feeds` | what to watch - nothing is Dunkin-specific |
| `brand_filter` | only alert on items that mention a `brand_term` (default `true`) |
| `ntfy_topic` | private - keep it out of git; empty means no phone push |
| `positions` | written by the widget, keyed by monitor layout; machine-specific |

## Sources

| Source | Latency | Notes |
|---|---|---|
| Google News RSS | ~1-5 min | Carries brand press releases *and* every outlet. Best single source. |
| Slickdeals RSS | ~1-10 min | Community often posts before the news picks it up. |
| Deal blogs RSS | ~5-30 min | Slower, high signal. |

**Reddit is absent on purpose** - its JSON and RSS endpoints both 403
unauthenticated clients now, so including it would mean registering an OAuth app.

**Gmail was removed** - no Dunkin mail ever arrived, so it was a dependency and
an OAuth dance for nothing.

## Notes from building it

- Google News returns **429** on bursts. Requests to one host are spaced 1.5s
  apart with exponential backoff, up to 3 retries.
- `NSVisualEffectView` ignores `masksToBounds`. `setMaskImage_` is the supported
  way to round it - and don't *also* set layer `cornerRadius`, or you get two
  curves.
- AppKit's `NSTextAlignment` is left=0, **center=1, right=2** - not the order
  you'd guess from UIKit habits.
- A `.widget.lock` flock keeps a launchd copy and a hand-started copy from both
  appearing. Two overlapping translucent panels look exactly like a rendering bug.
- An attributed string carries no alignment of its own, so `setAlignment_` on an
  NSTextField is silently discarded the moment you call
  `setAttributedStringValue_`. Alignment has to ride in an `NSParagraphStyle`
  attribute instead.
- PyObjC maps every method on an NSObject subclass to an ObjC selector, so a
  helper named `_foo` must take zero arguments unless you mark it
  `@objc.python_method`.
- Aseprite JSON gives frame rects with the origin at the sheet's TOP-left;
  `drawInRect_fromRect_` wants them from the BOTTOM-left. Flip with
  `sheet_h - y - h`.
- oneko's N and S run frames are drawn head-on, so they read as a sprawl in a
  side-on panel. An animal that walks must face E or W. Any code that resets
  a script to index 0 has to set the heading to match that first segment -
  `arrive_home` used to blindly set "S", and since the dog's routine opens
  with a Walk, a recalled dog ran at the viewer for three seconds.
- Draw a pixel-art sheet at its own pixel size in points. On a 2x Retina
  backing that's an exact 2x upscale; any other ratio makes some source pixels
  physically wider than others and the art looks subtly wrong.
