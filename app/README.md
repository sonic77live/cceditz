# CCEditz (desktop)

A native video editor for Windows and macOS. The interface is Qt (PySide6); **all pictures and sound come from
ffmpeg / ffprobe**. The downloadable app brings its own; when running from source they must be on the PATH
(`winget install Gyan.FFmpeg` on Windows, `brew install ffmpeg` on macOS, or set `CCEDITZ_FFMPEG` to their folder).

## Download

Get the newest build from the repository's **Releases** page (`/releases/latest`). Every push to `main` builds a new
one automatically (`.github/workflows/release.yml`).

* **Windows**: `CCEditz-Windows.zip`: unzip it and double-click `install.bat`.
* **Mac**: `CCEditz-macOS-AppleSilicon.dmg` (M1 and newer) or `CCEditz-macOS-Intel.dmg`: open it and drag CCEditz
  onto *Applications*. The app is not signed by Apple, so the first time: open it, close the warning, then click
  *Open Anyway* in *System Settings → Privacy & Security*.

## Run from source

Windows:

```
setup.bat        (once: creates .venv and installs the libraries)
CCEditz.bat      (starts the editor)
```

macOS / Linux:

```
./setup.sh       (once)
./run.sh         (starts the editor)
```

or `python -m cceditz` inside the environment. Your projects are kept in `%APPDATA%\CCEditz` on Windows and
`~/Library/Application Support/CCEditz` on macOS (shortened to `%APPDATA%\CCEditz` below).

## Build the Mac app yourself

`./build.sh` makes `dist/CCEditz.app` and `dist/CCEditz.dmg` (on a Mac only). Its ffmpeg must be a static build
(set `CCEDITZ_FFMPEG`), because Homebrew's ffmpeg needs Homebrew's libraries and would not run on other Macs.

## Install as a real app (Windows)

```
setup.bat       (once)
build.bat       (builds dist\CCEditz\CCEditz.exe with its own ffmpeg; takes a few minutes, about 850 MB)
install.bat     (installs for the current user: Start menu + desktop shortcut + "Installed apps" entry)
```

The app is installed in `%LOCALAPPDATA%\Programs\CCEditz`; uninstall it from Windows' *Installed apps* (or run
`uninstall.ps1` in that folder, add `-RemoveData` to also delete projects, stills and models). Your projects live in
`%APPDATA%\CCEditz` and survive updates: build and install again to update. The packaged app starts its export workers
from itself (`CCEditz.exe --segment ...`) and finds ffmpeg in its `ffmpeg` folder.

## How it works

| Part | What it does |
|---|---|
| `ffmpeg.py` | Starts ffmpeg / ffprobe: probing files, decoding video frames and audio through pipes, single pictures for scrubbing and thumbnails |
| `player.py` | Preview playback. While playing, every video clip gets its own ffmpeg process; clips that start within 0.6 s are started early, so cuts have no gap. Sound is mixed and played through Qt's audio output; its position is the playback clock, so picture and sound stay together |
| `compositor.py` | Draws a frame: layers with position, scale, rotation, 3D tilt / turn with perspective, opacity, blend modes and fit modes, plus adjustment layers. The preview and the export use the same code |
| `effects.py` | About 30 picture and camera effects (shake, twitch, zoom punch, RGB split, glitch, VHS, glow, blur, color grade, ...). An effect fires all the time, at the start / end of a clip, or on every beat / hit of the music, exactly on the frame. No keyframes needed; everything is deterministic, so preview and export match |
| `textfx.py`, `textstyles.py` | Text engine: per-letter animation, glow, outlines, gradient / chrome fills, 3D extrusion, letter spacing and slant; 14 ready-made looks |
| `fxlooks.py`, `autoedit.py` | One-click effect looks, transitions for cuts, beat packs, and an automatic montage that cuts your footage to the beat |
| `export.py`, `segment.py` | Draws every frame at export size and pipes it to ffmpeg (H.264). Long exports are split into segments that render in parallel worker processes; ffmpeg joins them and mixes the audio (AAC) |
| `edit_ops.py`, `animation.py`, `frames.py`, `history.py` | Editing rules (snapping, no overlaps, splitting), keyframes, the frame grid, undo / redo |
| `remap.py`, `speedaudio.py` | Time remapping: the speed of a clip is a keyframable curve, and its integral says which moment of the file is shown (or a direct After-Effects style time-remap curve, which can also run backwards). Sound of sped-up / slowed-down clips is resampled to match |
| `beats.py` | Beat detection with numpy: onsets, tempo, beat tracking, and a perfectly even beat grid when the tempo is steady |
| `fx.py` | Animation presets (intros, effects on every beat, speed ramps). They only write ordinary keyframes |
| `captions.py` | Speech to text with word timestamps (faster-whisper, local) and turning words into styled text clips |
| `youtube.py` | YouTube search and download with yt-dlp |
| `masks.py`, `shapes.py` | Layer masks (shapes, feather, modes, keyframes) and vector shape layers with trim paths |
| `effects_more.py` | The pro half of the effect catalog: levels, curves, keying, wipes, overlays, stylize |
| `ui/gizmo.py` | The handles in the preview (move, scale, rotate, anchor, masks), snapping, motion path |
| `ui/curve_editor.py` | The visual easing-curve editor |
| `ui/` | Project list, editor window, timeline, media browser, effect controls, dialogs |

Projects are saved automatically as JSON in `%APPDATA%\CCEditz\projects`. They reference your media files
by path (nothing is copied), so keep the files where they are.

## Using it

* **Media**: *Import…* or drop files on the media list; hover a video to scrub through it; drag it onto a lane.
* **Timeline**: drag clips (also between lanes), drag the edges to trim, `S` splits at the playhead, `Del` deletes,
  `←` `→` step one frame, mouse wheel scrolls, `Ctrl` + wheel zooms, `+ Solid` adds a color layer.
  Clips snap to the playhead and to each other and can never overlap.
* **Numbers** (position, scale, opacity, sizes, ...) work like in After Effects: the violet value is dragged sideways to change it,
  without limit (`Shift` ten times faster, `Ctrl` ten times finer; the pointer stays put, so it never hits the screen edge).
  Click without dragging to type: `Enter` keeps, `Esc` cancels, and `+50`, `*2`, `/2` or `960/2+10` work on the value that is
  there. `Up` / `Down` nudge while typing (`Shift` 10, `Ctrl` 0.1), `Ctrl` + wheel steps. A whole drag is one undo step.
* **Still frames**: *Still ▾* in the timeline bar makes a picture of the video at the playhead (a PNG at the video's full size, added to
  your media). *Still frame on top* puts it on the lane above for 2 s; *Freeze the rest of the clip* cuts the video at the
  playhead and fills the rest of the clip with the still. Stills are ordinary pictures: move, trim, animate, add effects.
* **Background removal**: select a picture (a still, or any imported image) and use *Cutout* in the Clip tab. *AI* finds the
  subject with a small segmentation model (*Fast* 5 MB, *Balanced* 43 MB, *Best* 176 MB; downloaded once into
  `%APPDATA%\CCEditz\models` and run on this computer); *Color key* removes a plain background (empty key color = the color
  around the picture's edge). *Cut-off*, *Softness*, *Edge* (grow / shrink) and *Feather* can be changed afterwards and the
  cut-out follows. *Restore original* brings the uncut picture back. For a clean transition: freeze a frame, remove its
  background, and let the cut-out stay on top while the video moves on underneath (animate its Scale / Opacity).
* **Several clips at once**: `Ctrl`- or `Shift`-click adds a clip to the selection (or takes it out), drag a rectangle over empty
  space to select everything it touches, `Ctrl+A` selects all. Drag any selected clip to move them all together (same time,
  same number of lanes, never onto clips that stay). The Clip, FX and Text tabs then change what the clips have in common
  (for example Scale, Opacity, Blend, Volume), `S` splits and `Del` deletes all of them.
* **Clip tab**: click the circle next to a property to animate it; keyframes appear under the lanes. Drag them, `Shift`
  selects several, `F9` toggles easy ease, `J` / `K` jump between keyframes.
* **Layers**: `+ Solid`, `+ Text` and `+ Adjust` (an adjustment layer applies its effects to everything below it).
* `Space` plays and pauses, `Ctrl+Z` / `Ctrl+Shift+Z` undo and redo.

### Control it like After Effects

Everything below writes ordinary properties and keyframes, so it can be undone, keyframed and typed in by number.

* **Handles in the preview**: the selected layer has a box. Drag inside to move (`Shift`: one axis), a corner to scale around the
  anchor, the round handle above the box to rotate (`Shift`: 15° steps). `Alt` + drag the yellow cross-hair moves the **anchor point
  without moving the picture** (pan behind). A click on another layer in the picture selects it. A property that is animated gets
  a keyframe at the playhead. Turn the handles off with *Handles* above the preview.
* **Anchor point**: *Anchor X / Y* in the Clip tab: position, scale, rotation and 3D tilt / turn all act around it. Keyframable.
* **Parenting and null objects**: *+ Null* adds an invisible layer. *Clip → Layer controls → Parent* makes a layer follow the
  position, rotation and scale of another one (chains work, loops are refused), so one null can drive a whole rig or camera move.
* **Track mattes**: *Layer controls → Track matte*: cut a layer out with another layer's shape (alpha) or brightness (luma),
  optionally inverted. The matte layer is hidden itself. Text as an alpha matte shows the video only inside the letters.
* **Motion blur**: *Layer controls → Motion blur* is the shutter angle (180° = the film look). Fast keyframed moves, parented
  moves and camera effects get a real in-between blur (9 sub-frames), in the preview and the export.
* **Layer switches**: your own *Name*, *Visible* (the eye), *Solo*, *Lock* (cannot be moved, trimmed, split or deleted) and *Mute*
  (no sound, also in the export). Hidden layers are dimmed in the timeline and not exported.
* **Easing**: besides *Ease* (F9), *Linear* and *Hold*, *More ▾* in the timeline bar has *Ease in*, *Ease out*, *Snap* (expo),
  *Overshoot*, *Anticipate*, *Bounce*, *Elastic*, edit-friendly bezier presets, and *Custom curve…* (a cubic bezier, like the AE graph
  editor; y may leave 0..1 for overshoot). It applies to the selected keyframes. Round keys are eased, diamonds linear, squares hold.
* **Expressions**: *Clip → Expressions*: **Wiggle** (smooth random movement: size and speed) on any property, and **Loop**
  (cycle, ping-pong, offset) that repeats the keyframes after the last one. Deterministic, so preview and export match.
* **Animated effects**: in the FX tab the *Amount* of every effect has a stopwatch and keyframes like any property.
* **Markers and work area**: `M` adds / removes a marker at the playhead (the timeline snaps to it, `,` and `.` jump between
  markers). `B` / `N` set the start / end of the **work area** (`Shift+B` clears it): playback stops at its end and *Export*
  renders only that part, with its sound. Right-click the timeline for these.
* **Copy, paste, duplicate**: `Ctrl+C` / `Ctrl+V` (at the playhead, links between pasted layers are kept), `Ctrl+D` duplicates
  after the clip, `Ctrl+Shift+V` pastes the effects of the copied clip onto the selection.

### The pro toolbox (masks, shapes, clean type, plugins built in)

**Masks** (Clip tab → *Masks*): rectangle, ellipse, polygon and star masks on any layer, including text, shapes and adjustment layers
(a masked adjustment layer limits its effects to an area). Each mask has a mode (*Add*, *Subtract*, *Intersect*, *Difference*),
*Invert*, *Feather*, *Expansion*, *Opacity*, rounded corners and position / size / rotation, and **every number can be keyframed or
wiggled**. Masks come before effects (as in After Effects) and follow their layer. In the preview the selected mask has orange
handles: drag it, drag a corner to resize (`Shift`: keep proportions), drag a polygon point, double-click an edge to add a point,
`Shift`+click a point to remove it. A click outside the mask goes back to the layer.

**Shape layers** (*+ Shape*): vector rectangles (with rounded corners), ellipses, lines, polygons and stars with fill, stroke and
**trim paths**: keyframe *Trim start / Trim end* and an outline draws itself on. Shapes are sharp at any size and make clean frames,
lower thirds, underlines and bars. *Solids* can be a linear or radial **gradient**.

**Clean typography** (Text tab): the new default text is plain and light, not Impact with an outline. Weights from *Thin* to *Black*,
alignment of several lines, box width (wrapping), word spacing, *Fill opacity* (0 + an outline = hollow letters), thin **rules** above
and below, and a **box behind** the text (subtitle plates). Clean looks come first: *Minimal*, *Editorial*, *Title card*, *Lower third*,
*Subtitle*, *Mono tag*, *Hollow*, *Big light*, *Documentary*; the loud ones (*Phonk*, *Neon*, *Chrome 3D*...) are still there. New
letter animations that are made for edits: **Line reveal** (each line slides up out of an invisible slot), **Wipe** (uncovered from
the left), **Track in** (letters settle together while fading in) and **Fade**.

**Effects you would otherwise buy plugins for** (FX tab, grouped):

| Group | Effects |
|---|---|
| Color | Levels, Curves, Color balance (teal shadows / orange highlights), Vibrance, Fill |
| Blur / Light | Gaussian blur (true), Bloom |
| Stylize | Drop shadow, Outline, Long shadow, Halftone, Scanlines (CRT) |
| Transition | Linear wipe, Radial wipe, Iris wipe: animate the Amount (or use *start* / *end* on a clip) |
| Keying | Color key (with spill removal), **Remove background** (AI, every frame of a video; the model is downloaded once) |
| Overlay | Lens flare, Anamorphic streaks, Dust & scratches, Film burn, Bokeh, Fractal noise, Gradient ramp, Border, Camcorder |
| Glitch | Lens aberration (plus the classic ones) |

*Looks* now start with grades and finishing instead of glitch packs: *Teal & orange*, *Clean grade*, *Film emulation*, *Moody*,
*Bleach bypass*, *Soft diffusion*, *Fog*, *Lens glow*, *Light leaks*, *Camcorder 2004*, *Halftone print*, *Soft frame*. *Transitions* has
*Wipe right / down*, *Iris*, *Clock*, *Blur in* and *Film burn* next to the whip pans. Sizes in effects are meant for a 1920-wide frame
and scale with the preview and the export.

**Every parameter is keyframable**: in the FX tab each number has a stopwatch (and, while animated, previous / key / next), next to
the Amount. **Level** (Clip → Sound) keyframes the audio volume: duck music under a hit; it works in the preview and the export.
**More blend modes**: soft light, hard light, color dodge, color burn, exclusion.

**Curve editor** (*More ▾ → Curve editor…*): drag the two handles of a bezier ease, with a moving dot to feel it and presets
(*Whip*, *Punch*, *Overshoot*, *Anticipate*, ...). It applies to the selected keyframes.

**Viewer tools**: *Grid* (thirds, center lines, fine grid) and **smart snapping**: a layer snaps to the center and the edges of the
frame while you drag it (hold `Ctrl` to move freely, guides show in magenta). A keyframed position (or a wiggle) shows its **motion
path** with yellow keyframe dots. The *Quality* menu above the preview sets the preview resolution (Auto, Full, Half, Third, Quarter);
the export is always full quality.

**Export formats**: H.264 (plays everywhere), H.265 (about half the size) and ProRes 422 HQ (a master for other editors, `.mov`).
Parallel rendering and the work area work with all of them.

### Edit like a TikTok editor

The right-hand tabs are *Clip* (transform, 3D, speed, blend, fit, sound), *Text*, *FX*, *Captions* and *Beats*.

**FX tab**: *+ Effect* adds one of ~30 effects to the selected clip or adjustment layer. Every effect has an *Amount* and a
*When*: all the time, at the start / end of the clip (transitions), or **on every beat / hit** of the analyzed music, lasting
*Lasts* seconds. So “Zoom, on every beat” is a perfectly synced zoom punch for the whole song with no keyframes.

| Group | Effects |
|---|---|
| Camera | Shake, Twitch, Zoom, Spin, Slide, Sway |
| Glitch | RGB split, Glitch, VHS, Film grain, Flicker |
| Light | Glow, Flash, Strobe, Light leak, Vignette, Letterbox |
| Blur | Blur, Zoom blur, Motion blur |
| Distort | Mirror, Wave, Bulge, Shockwave, Pixelate |
| Color | Color grade, Black & white, Invert, Hue shift, Duotone, Posterize, Sharpen |

*Looks* replaces the stack by a ready-made one (*Phonk drift*, *Ronaldo / sports*, *Movie trailer*, *Warm cinematic*, *VHS tape*,
*Glitch hits*, *Neon night*, *Black & white drama*, *Dream*, *Bass drop*). *Transitions* puts a whip, spin, glitch, shake, slide,
flash or shockwave on the start or end of a clip. Usual workflow: `+ Adjust`, then *Looks → Phonk drift*.

**Text tab**: pick a look (*Phonk*, *Red alert*, *Neon glow*, *Chrome 3D*, *Gold 3D*, *Fire*, *Ice*, *Glitch RGB*, *Comic*, *Sticker*,
*Hyper*, *Retro 80s*, *Blood*, *Cinematic*, *Clean*) and change anything: font, solid / gradient / chrome fill, two outlines, glow,
3D depth and direction, letter spacing, slant. **Letter animation** (no keyframes): how letters appear (typewriter, pop, rise, drop,
spin, bounce, zoom out, flip, slide, fade, glitch), per letter / word / line, optionally played backwards at the end; a continuous
motion (wave, jitter, glitch, flicker, float, pulse, shake); and *Kick*, which makes the text pop on every beat or hit.
Tilt or turn text (or any layer) in 3D with *3D tilt* / *3D turn* in the Clip tab.

**Clip tab → Layer**: *Blend* (Add / Screen for light leaks and overlays), *Fit* (fill the frame, or fill a vertical video with a
blurred copy of a wide clip). **Sound**: volume and fades.

**Beats tab → Auto edit**: select videos in the media list (Ctrl-click for several) and *Build montage on the beat*; add a transition on
every cut; or add a whole look over the edit as a *beat pack*.

**Speed of the preview**: the preview draws heavy effect stacks a little smaller while playing to keep up; the export is always full
quality. Long exports use several processes at once (about 3x faster on 8 cores for a 30 s edit).

### YouTube (left tab)

Type a search (or paste a link) and press Enter. Double-click a result, or use *Download video* / *Download audio only*:
the file is saved to `%APPDATA%\CCEditz\downloads` and appears in your media, ready to drag onto the timeline.
Downloads are up to 1080p. Only download what you have the right to use.

### Time remapping (speed)

Select a video or audio clip: *Speed* (100 % = normal) is in the effect controls. Click ⏱ to animate it and you get a
speed ramp: the speed keys appear under the lanes like any other keyframes, and *Ease* gives smooth ramps.
Presets (*Clip → Keyframe presets → Speed ramp*) build the common ones around the playhead: slow-mo dip, fast-slow-fast,
freeze frame, and a slow-mo dip on every beat. The sound follows the speed (faster = higher, like tape).
A clip shortens itself if a higher speed would run past the end of its file. Speed itself cannot go below 0.

**Time remap (like After Effects)**: *Clip → Time remap → Enable time remapping* turns the speed into a curve of *which second
of the file is shown* at each moment of the clip. It starts with two keys that play the clip exactly as before (a speed ramp is
sampled). Then move the playhead, change the *Time remap* value, and a keyframe is set; a key that is lower than the one before
plays **backwards**. *Reverse* mirrors the whole clip, *Freeze frame* turns the key at the playhead into a hold key (the picture
stands still until the next key; click again to undo), *Ease* / *Linear* change the ramps between keys. The sound follows the curve
(reversed sound plays backwards, a frozen picture is silent). While it is on, the *Speed* section is hidden; turning it off plays
the clip at normal speed from where the curve started. Backwards stretches are decoded in small windows, so the preview can lag
a little there; the export is exact.

### Auto captions (right tab *Captions*)

Pick the clip with speech, a speech model (the first use downloads it: 75 MB for *tiny*, ~150 MB for *base*), a look
(*Phonk*, *Red alert*, *Neon*, *Ice*, *Clean*), how many words at a time, an intro animation (*Pop in*, *Bounce in*, *Zoom in*,
*Slide up*, *Spin in*, *Shake in*, *Glitch in*) and optionally an effect on every beat. The result is a row of normal
text clips: click one to fix a word, restyle (the *Apply to all captions* box restyles all of them), or edit its keyframes.
*Rebuild with these settings* re-uses the recognized words, so trying other looks needs no waiting.
Speech recognition runs on this computer; the “Skip parts without speech” filter helps with music, switch it off for rap.

### Beat sync (right tab *Beats*)

1. Choose a song and *Analyze beats* (finds BPM, every beat and the strong hits). Wrong tempo? *÷ 2* / *× 2*.
2. Put the song on the timeline: beats show as yellow lines through all lanes, and clips, edges and the playhead snap to them
   (switch with *Snap to beats*).
3. *Cut selected clip to the beat* splits on every beat (or every 2nd, 4th… beat, or on the *hits*). *Move selected clip's
   start to a beat* snaps a clip. *On every beat* presets (zoom punch, pulse, shake, wobble, bounce) key an effect exactly
   onto the beats, for any clip including captions.
4. Fine tuning: shift all beats by a frame, or put the nearest beat at the playhead where you hear it.
   *Lock music tempo to the frame grid* changes the music clip's speed by a hair (e.g. 98.9 %), so every beat is a whole number
   of frames from the last and each one is exactly on a frame.

   *Cut on* chooses what the cuts follow: **beats** (the even grid of the tempo), **kicks** and **snares** (the drums
   themselves, also where they are off the grid), or **hits** (kicks and snares together; hi-hats are left out). Kicks are
   found by a thump in the low frequencies, snares by a burst in the middle and high ones; they show as red and blue marks
   on the ruler (beats are yellow). Files analyzed by an older version need *Analyze again*.

Beat positions are accurate to about 1 ms on a clean drum track, but everything on a timeline lives on whole frames,
so a cut is at most half a frame from the beat unless you lock the tempo.

## Tests

```
.venv\Scripts\python -m unittest discover -s tests
```

Two tests talk to the internet and are skipped by default: `set CCEDITZ_TEST_NETWORK=1` (YouTube search and download) and
`set CCEDITZ_TEST_WHISPER=1` (speech recognition with Windows text-to-speech; downloads the tiny model).

They use the installed ffmpeg to generate test media, and drive the real interface offscreen.
