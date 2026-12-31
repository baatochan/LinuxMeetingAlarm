# Linux Meeting Alarm - scope

## Goal

Normal notifications are easy to overlook or dismiss. This app escalates until the user clearly reacts, so that Teams meetings are not missed.

## Environment

- Ubuntu 24.04, KDE Plasma 5.27, X11, PipeWire. Teams runs as an Edge PWA. Other browsers can be chosen in Settings.
- System Python (`/usr/bin/python3`), where `gi` and `pydbus` are available.
- Settings and machine-specific values (including the path to the calendar client) live in a local config file outside the repo.

## Calendar source

- Import `GraphClient` from a local checkout of [LinuxEntraOutlookCalendarMCP](https://github.com/baatochan/LinuxEntraOutlookCalendarMCP) (`server.py`). Do not copy it.
- Call `GET /me/calendarView` through `GraphClient.request()` to get JSON. `tool_list_events` only returns formatted text, but shows the query, fields and paging.
- The app only reads the calendar, never writes.
- Poll every 2 minutes for the next 7 days. Keep a local copy so alarms work offline.
- Skipped occurrences must stay skipped if the meeting is moved. Check whether event IDs stay stable, or use Graph immutable IDs. `request()` already sets a `Prefer` header for the timezone, so the values must be combined.

## What rings

- Default: ring if `showAs` is `busy` or `tentative`. Do not ring for any other status, or for declined, cancelled or all-day events.
- Meetings answered with "Follow" in Outlook appear as `free`, so they stay silent.
- Cancelled and all-day events never ring, even with "Always ring".
- Local choices, highest priority first:
  1. One event or occurrence: "Skip this one" or "Always ring"
  2. Series (`seriesMasterId`): "Mute series"
  3. The default rule

## Alarm

- Up to three stages, by default 10 minutes before, 2 minutes before, and at the start. Times are configurable, and each stage can be turned off (see Settings).
- **Last alarm:** rings once more after the start, by default 2 minutes, if the browser is not using the microphone then. Any call at that moment cancels it for this meeting, even one from an overlapping or previous meeting. A call that has already ended by then does not. It only rings for meetings with a link that have not ended yet. "Got it" at an earlier stage and "Join" do not stop it, because neither means that the user has really joined.
- Each stage opens a full-screen window on the primary screen, on top of everything, with the title and time always shown, and loops a sound until the user reacts.
- The sound plays on the output chosen in Settings, for example the laptop speakers while a headset stays the system default. The app never changes the system default.
- No reaction for 30 seconds: if phone ringing is on, also ring the chosen phone through KDE Connect and send it the meeting title. This happens once per alarm, because KDE Connect cannot stop the ringing again. If it fails, the alarm window says so and the app tries again every 30 seconds.
- Buttons:
  - **Got it:** silences this stage only; later stages still ring
  - **Join:** opens the Teams link, in the Teams app if it is installed from the chosen browser, and stops the remaining stages before the start. After an early click, the alarm at the start still rings if there is no call by then, because the user may have left again; within the last minute it does not, to give Teams time to open. The last alarm still rings, unless it was the one that was answered; hidden if there is no link
  - **Skip this meeting:** no more alarms for this occurrence
  - **Mute series:** only for recurring meetings
- Being in a call also stops the alarm: the browser chosen in Settings has a `Stream/Input/Audio` stream in `pw-dump`. This only counts for a meeting that has started, and not if the user was already in that call beforehand (back-to-back meetings). An interruption of up to 3 seconds, such as switching to another headset, is still the same call. If several meetings have started, joining a call stops the alarms of all of them.
- Overlapping meetings are shown one at a time, starting with the one that starts first. Handling one reveals the next, and the window says how many are waiting. The sound plays only once at a time and continues until every open alarm is handled.
- A new stage for a meeting replaces its previous window if that one is still open.
- If several stages have already passed, for example because the meeting was added late or the PC was asleep, only the latest one rings.
- An alarm that nobody reacted to stops when the meeting ends.
- If a meeting is moved, its alarms ring again for the new time, unless it is skipped.

## Tray icon

- Lists the next 7 days, with Skip this one, Mute series and Always ring for each meeting.
- Skipped and muted meetings stay visible but greyed out, and can be undone.
- Opens the settings window.

## Settings

A settings window, opened from the tray icon. Changes apply without a restart.

- **Alarm stages:** each of the three stages has an on/off switch and a time in minutes before the start (0 = at the start, at most 90). Defaults: 10, 2 and 0, all on. Any or all of them can be turned off.
- **Last alarm:** an on/off switch and a time in minutes after the start (1 to 60). Defaults: on, 2.
- **Browser:** where Teams runs: Edge (default), Chrome, Chromium or Firefox. Used to notice calls and to open links.
- If all alarms are off, nothing rings, not even "Always ring" meetings, and the tray icon shows that alarms are off.
- **Sound output:** "System default" (the default setting) or a specific device from the list of connected outputs.
  - Store the PipeWire node name, because numeric IDs can change.
  - If the chosen device is not connected, keep the choice, play on the system default and show a warning.
  - A test button plays the alarm sound on the selected device.
- **Alarm sound:** a choice of several included sounds.
- **Alarm volume:** the volume of the chosen output while an alarm rings, 100% by default, or unchanged. The old volume comes back afterwards, also after a crash. If the chosen output is not connected and the alarm plays on the system default instead, that keeps its own volume.
- **Phone ringing:** on/off, off by default, with a choice of paired KDE Connect devices.
  - Store the device ID and show the device name. Show which devices are currently reachable.
  - A test button rings the selected phone.

## GUI

Toolkit: PyQt5 (system package). Sound is played with `pw-play`, because it can target a PipeWire output directly by the node name stored in Settings. If it proves unreliable for looping, Qt's audio module (`python3-pyqt5.qtmultimedia`) can be added as a dependency instead. Exact sizes, spacing and colours are decided during the build, using the test alarm.

**Alarm window**

```text
                 STARTS IN 2 MIN

              Team planning meeting
                  10:15 - 10:45

               [      Join      ]
               [     Got it     ]

        Skip this meeting  ·  Mute series
```

- Dark background, large text and a live countdown. The accent colour gets stronger with each stage: blue, orange, red. The last alarm is pink and says that the user is not in a call.
- Hard to dismiss by accident: it only reacts to mouse clicks on its buttons, and ignores them for the first second. Enter, Space, Esc and closing the window do nothing.

**Tray icon**

- The icon shows the state: normal, meeting soon, alarms off, or problem. The tooltip shows the next meeting, or that all alarms are off, and any problems, such as an outdated calendar, a missing or muted sound output, or a file that cannot be saved.
- Left click opens a small window with meetings grouped by day. Each has a status (Rings, Skipped, Muted or Silent) and a menu to change it.
- Right click opens a menu with Settings, Test alarm and Quit.

**Settings window**

- One window that follows the desktop theme, with three sections: Alarm times, Sound and Phone.

## Reliability

- systemd user service: starts at login, restarts on crash with a notification, single instance. After 5 crashes in 10 minutes it gives up.
- Clear warning if the calendar data is stale or the phone ring fails. Never fail silently.
- Known limit: the PC must be awake.

## Out of scope

Calendar editing, multiple accounts, other platforms, hiding titles during screen sharing.

## Build order

1. Read, filter and store meetings
2. Config file, scheduler, full-screen alarm and sound, with a command to trigger a test alarm
3. Tray list with skip / mute / always ring, and the settings window (alarm stages and sound output)
4. Call detection
5. Phone ring and its settings
6. systemd service

The filtering, priority, scheduling and settings rules need automated tests.
