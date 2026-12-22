# Lightwright: Liquid Glass redesign

Status: phase 0 shipped. Phases 1 to 4 are built, in dark and light. Written 22 December 2026 against `96dfaf5` (v1.3.0).

Built differently from the plan below:

- Settings opens as a list on phones and as two columns on wide screens.
- "3 of 5 on" is not shown. The bridge cannot ask a light whether it is on or how bright it is, so the app shows only what it has set or is playing.
- The song energy graph and the sequence preview house are not built. The bridge does not send the data for the first.
- "Between shows" offers Steady light and Gentle loop. Off means a calm colour, never dark.
- The guest page carries its own copy of the tokens. It is one standalone file on purpose, and a test holds it to that.

Screens: https://claude.ai/artifact/7juLM2FTyRZ5fQi8EMHNMV
Style guide: https://claude.ai/artifact/9PZExVMjRdhom2DzvoTxKw
Code: `static/lightwright.css`, `static/lightwright-ui.js` (delivered with this file)

## 1. The idea

**The light is the content. The glass is the control.** The only saturated colour on a screen is colour a fixture is producing. Everything a person operates is neutral glass or neutral ink, plus one amber action.

Apple reserves Liquid Glass for a layer of controls and navigation above the content, and advises against using it in the content itself [1]. That suits this app: its content is literally coloured light, so today's violet accent, violet-to-cyan gradients and emoji compete with it.

## 2. What was wrong in 1.3.0

Measured in the repo. Contrast is WCAG 2; normal text needs 4.5:1.

| # | Finding | Evidence | Fix |
|---|---|---|---|
| 1 | **Offline support never installs.** The service worker precaches `static/guest.html`, which returns 404. `cache.addAll` rejects if any file fails, so the whole install fails. | `static/sw.js` `SHELL_ASSETS`; the other nine paths return 200 | Change it to `/guest.html` |
| 2 | Brightness is missing from light cards on phones | `static/index.html:458` hides `.light .row` | Level strip on every card |
| 3 | White text on the violet button is 4.35:1; on the red stop button 3.24:1 | `--accent`, `--danger` | New fills with paired text tokens |
| 4 | Faint text is 3.09:1 on cards | `--faint` | `ink-3`, at least 4.5:1 |
| 5 | 118 emoji and symbol characters used as icons. They look different on every device and screen readers read many of them aloud. | `static/index.html` | One SVG icon set |
| 6 | All text is in fixed px, in 12 sizes from 10 to 17px | stylesheet | 11 text styles in `rem` |
| 7 | Many buttons are 28 to 30px high | `.btn.sm`, `.scene-foot .btn` | 44px touch targets |
| 8 | Reduce Motion in the main app is a manual switch only | `initReduceMotion()` | Read the system setting too |
| 9 | No light theme, no higher-contrast version, no solid fallback for blur | stylesheet | Four themes, solid mode |
| 10 | Clickable `div`s that a keyboard cannot reach | `index.html:1142`, `:1228` | Real buttons |
| 11 | The stop button takes about 40% of the phone header | screenshot 08 | Moves beside the tab bar |
| 12 | Tonight shows the state five ways, and Start and Stop have equal weight | screenshot 05 | One state, one main action |

What already works and stays: the list-and-panel layout, the workflow order, the bottom sheet, opt-in strobe with a text warning, stopping onto a warm steady light, and no cloud calls.

## 3. Apple's guidance and what we do with it

| Apple | Lightwright |
|---|---|
| Glass is for controls and navigation; use it sparingly [1] | Tab bar, toolbar groups, now-playing capsule, sidebar, sheet, inspector. Nothing else. |
| Regular glass where legibility matters; clear glass only over rich media [1] | Regular and thick only. Tested over white, black and four saturated colours: `ink` always passes 4.5:1, `ink-2` does not, so secondary text needs thick glass. |
| Colour a control's background only for the main action [2] | One amber button per view |
| Prefer one-colour bars over colourful content [2][3] | Tab bar is `ink` only |
| Fewer tabs are easier; include labels; prefer filled icons [3] | Six tabs become four |
| Tab bars are for navigation, not actions [3] | Stop sits outside the tab capsule |
| An accessory can sit above the tab bar, like a mini player [3] | One now-playing capsule replaces two floating bars |
| Tab bars can become sidebars; use an inspector [4] | Sidebar and inspector at 900px and wider |
| Section headers in title case, not capitals; roomier rows; concentric corners [4] | No capital-letter labels, 56px rows, 34/22/10px radii |
| Provide light, dark and higher-contrast colours [2] | Dark and Light, and a higher-contrast version of each |
| 17pt default text, 11pt minimum on iOS [5] | `body` 17px, tab labels 11px |
| Icons from solid, overlapping, translucent shapes; the system adds the effects [4] | New five-bulb icon with no baked glow |

One deliberate difference: section headers use sentence case rather than title case, to match the app's existing voice.

## 4. What a browser can do

Apple's version bends light at the edges. On the web that needs an SVG filter inside `backdrop-filter`.

- **Safari does not support it.** WebKit bug 245510 was still open when last read, with patches in review [6]. Firefox lacks it too [7]. Every browser on an iPhone that uses WebKit is affected.
- **Safari and Firefox do not report Reduce Transparency to web pages** [8]. A media query alone leaves iPhone users without a way out.

So the material has three levels:

1. **Solid**: the default in CSS, and what Increase Contrast, Reduce Transparency and the in-app "Solid" setting give.
2. **Frosted**: blur, saturation and a lit rim. This is what iPhone and most people see, and what the screens show.
3. **Refraction**: optional, Chromium only, on the tab capsule while it moves. Leave it until everything else ships.

Budget: at most four blurred surfaces on screen. Default to Solid on wall displays and other slow devices.

Known trap, already noted in the current CSS: a parent with `backdrop-filter` captures `position: fixed` children. Mount the dock as a direct child of `<body>`.

## 5. Structure

| Today | New |
|---|---|
| Lights, Scenes, Music, Shows, Map, Settings | **Lights, Scenes, Music, Shows** |
| Map tab | A view of Lights: list or map, from the toolbar. The live house is the header. |
| Settings tab | Gear on phones, bottom of the sidebar on desktop |
| Emergency stop in the header | Red Stop beside the tab bar; "Stop all lights" top right on desktop |
| `#nowplaying` and `#musicbar` | One capsule; details open in a sheet |
| Spotify sync and Auto-choreography cards | One screen with a choice: "Beat and patterns" or "Colours only" |
| Off / Attract / Show, plus Start and Stop | "Start show now", and "Between shows: Lights off / Gentle loop" |

### Stop

**One tap stops everything, always.** Decided by Mike, 22 December 2026. No arming step, no confirmation.

- Stop sits 10px clear of the tabs, in its own shape and colour.
- The result shows on whatever screen you are on. Today it only appears under Shows, Tonight. The now-playing capsule changes to "All lights stopped, schedule is paused" with a "Turn back on" button, which calls the existing `rearmSchedule()`. That restores the schedule only. A show that was cut off by a stray tap has to be started again from Shows.
- If the request fails, say so on the same screen and leave Stop ready to tap again.

In code: point `#estop-btn` at `emergencyStop()`, then delete `emergencyStopTap()`, `estopArmed`, `estopArmTimer` and the `.armed` styles. Keep the part of `estopDisarm()` that resets the button, because the failure path uses it. The server side does not change.

### Theme

Dark is the default for everyone. Settings offers **Auto, Light and Dark**; Auto follows the device. Decided by Mike, 22 December 2026. In code the themes are `night` and `day`, so "light" is not confused with the light product line. `LW.set("theme", "auto" | "day" | "night")` saves the choice.

### The level strip

The signature control, and the piece that carries over to sound and home products. Each segment is one real light in its live colour. Tall segments are inside the level, short ones above it. Dragging anywhere dims. A native range input on top handles touch, mouse, keyboard and screen readers.

### Words

| Now | New |
|---|---|
| Build a scene — pick a palette and a pattern, no JSON | New scene |
| Disarmed / held | Schedule is paused |
| Re-arm schedule | Turn schedule back on |
| Shows API unavailable — the show endpoints are not responding yet | Shows are not loading. Check that Lightwright is running, then try again. |
| Enable strobe (opt-in; capped at 4 Hz, 8 Hz hard) | Allow flashing. Keep the full warning and limits underneath. |

The strobe labels are checked word for word by `tests/test_guest.py` (lines 170 to 174). Update the test in the same commit, and do not weaken the warning.

## 6. 21st.dev components

21st.dev is React and Tailwind. Lightwright is one HTML file with no build step, and that is worth keeping: it is why the app installs with one Docker command. So these are **references for behaviour**, rebuilt in plain CSS and JavaScript with our tokens. I read the source of the first two; the rest I judged from their previews and descriptions.

| Component | Use for | Take | Leave |
|---|---|---|---|
| [Liquid Glass Tab Bar](https://21st.dev/@pedro21062014/components/liquid-glass-tab-bar) (source read) | Tab bar | Spring (stiffness 280, damping 20.5), arrow, Home and End keys, reduced-motion check | Focus on the bar instead of the tabs, blue tint |
| [Quick Panel](https://21st.dev/@louisstudios/components/quick-panel) (source read) | Switches, sliders | Knob turns to glass only while held; keyboard steps; pauses off screen | SVG-drawn controls, demo tour |
| [Hovira smart home dashboard](https://21st.dev/@codeandchill/components/glass-smart-home-dashboard) | Light cards | Brightness as a wide bar on the card | Glass cards, which break rule 1 |
| [Drawer](https://21st.dev/@wensity/components/drawer) | Light detail sheet | Snap points, drag to dismiss | |
| [Now Playing Card](https://21st.dev/@kokonutd/components/kokonut-liquid-glass-card) | Expanded now playing | Scrub and transport layout | Vinyl disc |
| [Color Picker](https://21st.dev/@wensity/components/color-picker) | Colour tab | Colour field plus typed value | Alpha, eyedropper |
| [Clip Trimmer](https://21st.dev/@kokonutd/components/kokonut-clip-trimmer) | Sequence steps | Wide edge handles that snap, playhead | |
| [Segmented Tabs](https://21st.dev/@emiralbayrak038/components/segmented-tabs) | Colour / Effects / Paint | Sliding thumb | |
| [Hold To Delete](https://21st.dev/@sona-ui/components/sona-hold-to-delete-button) | Deleting scenes and shows | Hold with keyboard support and cancel | Do not use for Stop |

Check each component's licence on its page before copying any code rather than behaviour.

## 7. Build order

Each phase ships on its own.

**Phase 0. Fix.** Correct the service worker path and bump `SHELL_CACHE`. Read the system Reduce Motion setting. Make Stop one tap (section 5).
Done when: the service worker activates, the app shell loads with the network off, and one tap on Stop halts a running show.

**Phase 1. Foundation.** Add `lightwright.css` and `lightwright-ui.js` to `static/` and to `SHELL_ASSETS`. Put `data-line="light"` on `<html>` and `class="lw"` on `<body>`. Point the old variables at the new tokens so nothing breaks:

```css
:root { --bg: var(--ground); --card: var(--surface); --card2: var(--surface-2); --card3: var(--surface-3);
  --border: var(--line); --border2: var(--line-control); --text: var(--ink); --muted: var(--ink-2); --faint: var(--ink-3);
  --accent: var(--tint-fill); --accent2: var(--focus); --ok: var(--live); --warn: var(--ink); --danger: var(--stop-ink); }
.btn.primary, .state-btn.sel, .playbtn { background: var(--tint-fill); color: var(--on-tint); }
.bigbtn.stop, #np-stop, #mb-stop, #estop-btn:hover { background: var(--stop-fill); color: var(--on-stop); }
```

I tried this on a copy of the real page. It loads without script errors and all six tabs hold together in Dark. **Light does not work yet:** the old header, tab bar and Start button have dark colours written into their rules. Add the Theme setting (Auto, Light, Dark) in phase 4, once those rules are gone.

Class names `.btn`, `.card`, `.row`, `.chip`, `.switch` and `.scene` exist in both stylesheets. Load the new file after the old block and delete each old rule as its component moves.
Done when: every tab works in Dark, and no text is under 4.5:1.

**Phase 2. Shell.** Dock, sidebar, toolbar groups, Stop, SVG icons, now-playing capsule, Settings behind the gear.
Done when: Stop is reachable on every screen, including with a sheet open, and the keyboard reaches everything.

**Phase 3. Lights.** Live house header, light cards with level strips, detail sheet and inspector, map as a view.
Done when: a 120-light fixture updates smoothly on a phone, and brightness works from the card.

**Phase 4. Scenes, Music, Shows.** Pattern art on scene cards, merged music screen, Tonight, sequence editor.
Done when: every action in the old interface has a place in the new one (section 8 is the checklist), the old style block is gone, and the Theme setting works with all three choices.

**Phase 5. Finish.** New icons from `make_favicon.py`, guest page and docs site on the same tokens, README screenshots, then optional refraction.

## 8. Rules for whoever builds this

- Keep every existing element `id` and every `/api` call. About 230 ids are wired into the script. Move the elements; do not rename them.
- No build step, no npm at runtime, no web fonts, no CDN. The app must work with no internet.
- Any new file in `static/` goes into `SHELL_ASSETS`, and `SHELL_CACHE` gets bumped.
- `tests/test_guest.py` reads `index.html` as text. Run `python3 -m unittest discover -s tests -v` after every phase.
- Status updates must not move a slider while a finger is on it. `LW.levelStrip` already handles this.
- `/api/emergency-stop` behaviour does not change.
- Everything must have a home: discovery, manual add, light layout and Identify, rooms and zones, scene builder, presets, auto-choreography, Plexamp, library scan, shows, sequences with import and export, schedule with blackout dates and overrides, guest link, map zones and photo.

## 9. Prompt for Claude Code

> Read `docs/LIQUID-GLASS-REDESIGN.md` in full. Implement phase N only. Follow section 8 without exception. Take markup from the style guide's component previews and values from `static/lightwright.css`; do not invent colours, sizes or radii. Run the test suite, then check 390×844 and 1440×900 in Dark and Solid glass, plus Light and Auto from phase 4, with Reduce Motion on, and using the keyboard alone. List anything from section 8's last bullet that you could not place.

## 10. Decisions

Settled on 22 December 2026:

- Stop takes one tap, always.
- Dark is the default, with Auto and Light in Settings.

Still open:

1. **Sister products.** Lightwright and Marquee fit the light line, and Lumitunes the sound line. The sound and home icons are proposals.
2. **Spelling.** The app says "colour" throughout, and the new screens keep it. Changing to US spelling is easiest during this work.

## 11. Not checked

Nothing here has run on a real iPhone, wall display or your bridge. The screens use sample data and were checked in Chromium only. Safari, VoiceOver, very large text and frame rate need a device pass in phases 2 and 3.

## Sources

1. [Apple HIG: Materials](https://developer.apple.com/design/human-interface-guidelines/materials)
2. [Apple HIG: Color](https://developer.apple.com/design/human-interface-guidelines/color)
3. [Apple HIG: Tab bars](https://developer.apple.com/design/human-interface-guidelines/tab-bars)
4. [Apple: Adopting Liquid Glass](https://developer.apple.com/documentation/technologyoverviews/adopting-liquid-glass), from [Liquid Glass](https://developer.apple.com/documentation/technologyoverviews/liquid-glass)
5. [Apple HIG: Typography](https://developer.apple.com/design/human-interface-guidelines/typography)
6. [WebKit bug 245510](https://bugs.webkit.org/show_bug.cgi?id=245510)
7. [Mozilla Connect: SVG filters in backdrop-filter](https://connect.mozilla.org/t5/ideas/support-svg-filters-in-backdrop-filter-for-advanced-glass/idc-p/98505)
8. [Can I use: prefers-reduced-transparency](https://caniuse.com/mdn-css_at-rules_media_prefers-reduced-transparency)
9. [Phosphor Icons](https://phosphoricons.com), MIT licence
