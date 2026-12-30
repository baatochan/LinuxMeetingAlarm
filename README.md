# Linux Meeting Alarm

A meeting alarm for Linux that is hard to ignore: full-screen alerts and a looping sound before Microsoft Teams meetings, based on your Outlook calendar.

**Status:** in development. It can read the calendar and show which meetings would ring, but there are no alarms yet. See [SPEC.md](SPEC.md) for the planned scope.

## Setup

1. Set up [LinuxEntraOutlookCalendarMCP](https://github.com/baatochan/LinuxEntraOutlookCalendarMCP), which provides access to the calendar.
2. Create `~/.config/linux-meeting-alarm/config.json` with the path to it:

   ```json
   {
     "calendar_client": "/path/to/LinuxEntraOutlookCalendarMCP/server.py"
   }
   ```

## Usage

Run these from the repository folder, with the system Python.

Show the next 7 days and which meetings will ring:

```sh
/usr/bin/python3 -m meeting_alarm list
```

Run the tests:

```sh
/usr/bin/python3 -m unittest
```

## License

[MIT](LICENSE)
