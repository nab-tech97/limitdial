<div align="center">

# LimitDial

**Your AI limits and your PC, in one Windows desktop widget.**
See how much of Claude, Codex and Gemini is left, next to CPU, GPU, RAM, drives and network.

[**Download for Windows**](#install) · [Features](#features) · [Privacy](#privacy) · [Troubleshooting](#troubleshooting)

<img src="docs/desktop.jpg" width="900" alt="LimitDial on the left side of a Windows desktop">

<sub>Illustrated desktop, sample data.</sub>

</div>

## Install

1. Download `LimitDial-Setup.exe` from the [latest release](../../releases/latest).
2. Run it. No admin rights needed.
3. If Windows shows **Windows protected your PC**, click **More info**, then **Run anyway**. The installer is not code-signed yet.

To update, run the new installer over the old one. Your settings and layout are kept.

**Requirements:** Windows 10 or 11, 64-bit. AI cards need the matching tool installed and signed in (see below). The PC cards work without any of them.

## Features

- **AI limits:** 5-hour and weekly usage, reset times, and an estimate of when you will run out
- **PC stats:** CPU, GPU and temperature, RAM, every drive, network name and speed
- **Your layout:** press and hold to drag, resize or remove cards
- **Three positions:** call it with Ctrl+Alt+M, keep it in front, or leave it on the desktop. Click it to bring it above other windows.
- **Alerts** when a limit reaches 75% or 90%, and when it is back
- **History:** PC load over 24 hours, weekly limit used per day, and data use
- **Overlay:** FPS, PC stats and AI limits in a corner of the screen, over any app or game, off by default
- **Tray icon:** hover it for a quick summary
- Light and dark theme, English and Indonesian

<div align="center">

<img src="docs/preview.png" width="420" alt="LimitDial up close in dark mode">

**Up close**

<img src="docs/tray.png" width="560" alt="Tooltip over the tray icon with Claude, Codex, CPU, RAM, GPU and network values">

**Hover the tray icon**

<sub>Illustrated taskbar, sample data.</sub>

<img src="docs/settings.png" width="820" alt="Settings: general, position, appearance, cards, overlay, notifications and data">

**Settings**

</div>

## AI limits

| Card | You need | How it is read |
| --- | --- | --- |
| Claude | Claude Code, signed in | Its sign-in on this PC, sent to `api.anthropic.com` |
| Codex | Codex, signed in | Its sign-in on this PC, sent to `chatgpt.com` |
| Gemini | Antigravity CLI, signed in | The official `agy usage` command |

The Gemini card shows your **Antigravity** limit, not the gemini.google.com chat limit.

> [!WARNING]
> The Claude and Codex cards use **unofficial endpoints** and the sign-in that Claude Code and Codex keep on your PC. They can stop working at any time. Anthropic says this sign-in is meant for [its own apps](https://code.claude.com/docs/en/legal-and-compliance) and may enforce that without notice, so use the Claude card at your own risk. You can turn off any card in Settings > Cards; the widget then stops reading that sign-in.

## Overlay

<div align="center">

<img src="docs/overlay.jpg" width="760" alt="LimitDial overlay in the top left corner of a game">

<sub>Illustrated game scene, sample data.</sub>

</div>

Turn it on in **Settings > Overlay**. It stays in a corner over every app, and Ctrl+Alt+O hides or shows it.

- It works over **borderless and windowed** games. It does not appear in exclusive fullscreen.
- It is a normal click-through window. Nothing is injected into the game.
- The FPS line shows only while an app is fullscreen.
- **FPS** is read with [Intel PresentMon](https://github.com/GameTechDev/PresentMon) and needs admin approval once. The **Allow** button adds your Windows account to the built-in *Performance Log Users* group. Sign out and in once to finish. To undo it, remove your account from that group. The rest of the overlay works without this.

## Privacy

- No account, no server, no telemetry.
- Settings, history and log stay in `%APPDATA%\LimitDial`.
- The Claude and Codex sign-in tokens are read from `%USERPROFILE%\.claude` and `%USERPROFILE%\.codex`. They are sent only to `api.anthropic.com` and `chatgpt.com`, and are never saved or logged by the widget.
- For Gemini the widget only runs `agy usage`. It never reads that sign-in.

## Troubleshooting

| Problem | Try this |
| --- | --- |
| "Not signed in" on an AI card | Open that tool once and sign in, then press refresh |
| Gemini shows only a button | Install the Antigravity CLI and sign in |
| "Can't read agy usage" on the Gemini card | Run `agy usage` in a terminal. If it shows your limits, update the CLI, then press refresh |
| The widget disappeared | Click its icon near the clock, or press Ctrl+Alt+M |
| The overlay does not show in a game | Set the game to borderless or windowed |

## Uninstall

Windows Settings > Apps > LimitDial.

## Build from source

The installer is built on Linux (Ubuntu 24.04 with `nsis`, `gcc-mingw-w64-x86-64` and Python 3.12):

```bash
build/build.sh /tmp/limitdial
```

The result is `dist/LimitDial-Setup.exe`.

## License

[MIT](LICENSE). The installer includes other open-source software, listed in [THIRD_PARTY.md](THIRD_PARTY.md).

Unofficial project. Not affiliated with or endorsed by Anthropic, OpenAI or Google. Product names and logos belong to their owners.
