# Linux Meeting Alarm

A meeting alarm for Linux that is hard to ignore: full-screen alerts and a looping sound before Microsoft Teams meetings, based on your Outlook calendar.

**Status:** in development. The full-screen alarms work, but there is no tray icon, settings window or phone ringing yet, and it has to be started by hand. See [SPEC.md](SPEC.md) for the planned scope.

## Setup

1. Install the required system packages. On Ubuntu:

   ```sh
   sudo apt install python3-pyqt5 python3-pydbus pipewire-bin wireplumber
   ```

2. Set up [LinuxEntraOutlookCalendarMCP](https://github.com/baatochan/LinuxEntraOutlookCalendarMCP), which provides access to the calendar.
3. Create `~/.config/linux-meeting-alarm/config.json` with the path to it:

   ```json
   {
     "calendar_client": "/path/to/LinuxEntraOutlookCalendarMCP/server.py"
   }
   ```

   These settings are optional, and shown with their defaults:

   ```json
   {
     "stages": [
       {"enabled": true, "minutes_before": 10},
       {"enabled": true, "minutes_before": 2},
       {"enabled": true, "minutes_before": 0}
     ],
     "sound_output": null,
     "alarm_sound": "Platinum",
     "alarm_volume": 100
   }
   ```

   - `sound_output` is a PipeWire node name, or `null` for the system default. To find the names, run `wpctl status -n` and look under "Sinks".
   - `alarm_sound` is `Platinum`, `Krypton`, `Scandium`, `Oxygen`, `Helium` or `Beep`.
   - `alarm_volume` is the speaker volume while an alarm rings, in percent, or `null` to leave it alone. Your own volume comes back afterwards. It only works for built-in speakers that you chose as `sound_output`. The system default, headphones, and USB and HDMI outputs are left alone, because a sudden loud alarm could hurt someone who is wearing headphones.

## Usage

Run these from the repository folder, with the system Python.

Ring for the coming meetings, until stopped with Ctrl+C:

```sh
/usr/bin/python3 -m meeting_alarm run
```

Show how an alarm looks and sounds. `--stage` can be 1, 2 or 3:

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

## License

[MIT](LICENSE), except for the alarm sounds (see Credits).
