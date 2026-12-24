# Changelog

## 0.8.3

- The overlay now stays on over every app, not only fullscreen games. Ctrl+Alt+O hides it until you press it again.
- The FPS line shows only while an app is fullscreen
- AI numbers in the overlay turn orange at 75% and red at 90%
- Notification when a limit that was nearly used up has reset. Turn it off in Settings > Notifications.
- History has a 7-day view: how much of the weekly limit you used each day. It starts counting from this version.
- Click the widget to bring it above other windows. Click anywhere else to send it back.
- Background opacity for the overlay in Settings > Overlay
- The Gemini card reads its limit right after you turn it on

## 0.8.2

- The game overlay shows Gemini too, as soon as its limit can be read. Turn the line off in Settings > Game overlay.

## 0.8.1

- Fixed: the Gemini card showed no limits although the Antigravity CLI was installed and signed in

## 0.8.0

- Game overlay: FPS, CPU, GPU and temperature, VRAM, RAM, Claude and Codex in a corner of the screen. Off by default; turn it on in Settings > Game overlay. It works over borderless and windowed games, not in exclusive fullscreen.
- FPS is read with Intel PresentMon and needs admin approval once

## 0.7.1

- Claude and Codex cards are short while you are not signed in. If only one has limits, the other becomes a thin row.
- No more error in the log when the widget closes

## 0.7.0

- New name: LimitDial (was Monitor Widget). The installer moves your settings and removes the old version.

## 0.6.3

- Slimmer header: PC name on the left, refresh and settings on the right
- Claude and Codex cards match the Gemini card, with a plan label and dividers
- Gemini card shows the Antigravity limit through `agy usage`
- AI cards can be Detailed or Simple (Settings > Appearance)
- Card content stays at the top when a card is made taller
