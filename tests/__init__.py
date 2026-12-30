# SPDX-License-Identifier: MIT
import os

# Set before any test creates a window, so that none of them appear on the screen.
os.environ["QT_QPA_PLATFORM"] = "offscreen"
