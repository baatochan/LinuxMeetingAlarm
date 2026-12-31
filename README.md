# Linux Meeting Alarm

A meeting alarm for Linux that is hard to ignore: full-screen alerts and a looping sound before Microsoft Teams meetings, based on your Outlook calendar.

See [SPEC.md](SPEC.md) for the exact behaviour.

## Setup

1. Install the required system packages. On Ubuntu:

   ```sh
   sudo apt install python3-pyqt5 libqt5svg5 python3-pydbus pipewire-bin wireplumber libnotify-bin
   ```

2. Set up [LinuxEntraOutlookCalendarMCP](https://github.com/baatochan/LinuxEntraOutlookCalendarMCP), which provides access to the calendar.
3. Create `~/.config/linux-meeting-alarm/config.json` with the path to it:

   ```json
   {
     "calendar_client": "/path/to/LinuxEntraOutlookCalendarMCP/server.py"
   }
   ```

   Everything else can be changed in the settings window. It is saved in the same file, shown here with the defaults:

   ```json
   {
     "stages": [
       {"enabled": true, "minutes_before": 10},
       {"enabled": true, "minutes_before": 2},
       {"enabled": true, "minutes_before": 0}
     ],
     "last_alarm": {"enabled": true, "minutes_after": 2},
     "teams_browser": "Edge",
     "sound_output": null,
     "alarm_sound": "Platinum",
     "alarm_volume": 100,
     "phone": {"enabled": false, "device_id": null}
   }
   ```

   - `minutes_before` is at most 90, and `minutes_after` is from 1 to 60.
   - `teams_browser` is where you use Teams: `Edge`, `Chrome`, `Chromium` or `Firefox`.
   - `sound_output` is a PipeWire node name, or `null` for the system default. To find the names, run `wpctl status -n` and look under "Sinks".
   - `alarm_sound` is `Platinum`, `Krypton`, `Scandium`, `Oxygen`, `Helium` or `Beep`.
   - `alarm_volume` is the volume of the chosen output while an alarm rings, in percent, or `null` to leave it alone. Your own volume comes back afterwards. The app cannot tell headphones from speakers, so choose a lower volume if you may be wearing headphones on that output. Headphones in a laptop's own jack usually share the output with its speakers.

## Usage

Run these from the repository folder, with the system Python.

Start the app now and at every login:

```sh
/usr/bin/python3 -m meeting_alarm autostart on
```

`autostart off` undoes this. The app is started again after a crash, with a notification, but stays off after 5 crashes in 10 minutes. "Quit" in the tray menu stops it until the next login. To start it again earlier, in both cases, quit any other copy and run `autostart on` again. If you move the repository folder, run `autostart on` again. The messages of the app are in `journalctl --user -u linux-meeting-alarm`.

Or start it by hand, until it is stopped with Ctrl+C or "Quit":

```sh
/usr/bin/python3 -m meeting_alarm run
```

The tray icon shows the state of the app: a blue bell is normal, an orange one means that a meeting starts within 15 minutes, a grey one that all alarms are off, and a red triangle that there is a problem. The tooltip and the list explain the problem.

- **Left click:** the meetings of the next 7 days, with a menu for each one to skip it, always ring, or mute its series.
- **Right click:** settings, test alarm and quit.

Choose in the settings which browser you use Teams in. "Join" opens the meeting in the Teams app if it is installed from that browser, and in a browser tab otherwise. The first time, the browser asks whether Teams may open these links. Allow it and let the browser remember the choice, or the question appears for every meeting.

An alarm also stops when you join a call after the meeting has started. The app notices this when the chosen browser starts using a microphone, so other calls in that browser count too. This was tested with real Teams calls in Edge, Chrome and Firefox, but not in Chromium. The page where you choose your microphone before joining already counts, but if you do not really join, the last alarm still rings. A call that was already running when the meeting starts does not count, because it is probably your previous meeting taking longer. So if you join early, use "Join" in the alarm window. The alarm at the start then only rings if you have left the call again. If several meetings have started, joining a call stops the alarms of all of them.

If you are not in any call 2 minutes after the start, a last alarm rings, even if you clicked "Got it" or "Join" before. It only rings for meetings with a link that are still running, so not at all if its time is longer than the meeting.

If you do not react to an alarm for 30 seconds, the app can also ring your phone and send it the meeting title. This needs [KDE Connect](https://kdeconnect.kde.org/) on the PC and on a paired phone, and is off until you turn it on in the settings. The ringing can only be stopped on the phone, because KDE Connect cannot do that from the PC.

On Android 14 and newer, the phone may only vibrate while its screen is off. To make it ring, allow full-screen notifications for KDE Connect on the phone, under Settings > Apps > Special app access > Full screen notifications. The app cannot notice if this is missing, so test it once with the screen off.

Show how an alarm looks and sounds. `--stage` can be 1, 2, 3, or 4 for the last alarm:

```sh
/usr/bin/python3 -m meeting_alarm test-alarm --stage 3
```

Show the next 7 days and which meetings will ring:

```sh
/usr/bin/python3 -m meeting_alarm list
```

Run the tests:

```sh
/usr/bin/python3 -m unittest
```

## Credits

- Alarm sounds (`meeting_alarm/assets/sounds`): from the [Android Open Source Project](https://github.com/aosp-mirror/platform_frameworks_base/tree/main/data/sounds), Copyright 2005-2008 The Android Open Source Project, under the [Apache License 2.0](meeting_alarm/assets/sounds/LICENSE-Apache-2.0.txt). The files are unchanged, but `Beep.ogg` is called `Alarm_Beep_01.ogg` there.
- Tray icons (`meeting_alarm/assets/icons`): from [Tabler Icons](https://github.com/tabler/tabler-icons), Copyright 2020-2026 Paweł Kuna, under the [MIT License](meeting_alarm/assets/icons/LICENSE-MIT.txt).

## License

[MIT](LICENSE), except for the alarm sounds (see Credits).
