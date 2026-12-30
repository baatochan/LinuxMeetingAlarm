# SPDX-License-Identifier: MIT
import os
import sys
import tempfile

# Set before any test creates a window, so that none of them appear on the screen.
os.environ["QT_QPA_PLATFORM"] = "offscreen"

# Tests that need these folders create their own. Any other access is a mistake that
# must not change the real settings of the person who runs the tests.
_empty_folder = tempfile.TemporaryDirectory()
os.environ["XDG_CONFIG_HOME"] = _empty_folder.name
os.environ["XDG_STATE_HOME"] = _empty_folder.name

# Keeps the test icons out of the real tray.
os.environ["DBUS_SESSION_BUS_ADDRESS"] = "unix:path=/nonexistent"

# With its normal error handler, Python stops at an error in a click handler. Ubuntu
# replaces it with one that lets the test pass.
sys.excepthook = sys.__excepthook__
