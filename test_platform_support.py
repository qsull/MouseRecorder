"""Unit tests for cross-platform helpers (no real input devices opened)."""
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

import platform_support as ps


class PlatformSupportTests(unittest.TestCase):
    def test_parse_xrandr_current(self):
        sample = (
            "Screen 0: minimum 16 x 16, current 3840 x 1080, maximum 32767 x 32767\n"
            "DP-1 connected primary 1920x1080+0+0\n"
        )
        self.assertEqual(ps._parse_xrandr_current(sample), (3840, 1080))
        self.assertIsNone(ps._parse_xrandr_current("no dimensions here"))

    def test_single_instance_lock_prevents_second_acquire(self):
        if ps.is_windows():
            self.skipTest("POSIX flock contention test")
        with tempfile.TemporaryDirectory() as folder:
            lock_path = Path(folder) / ".recorder.lock"
            first = ps.SingleInstanceLock(lock_path)
            second = ps.SingleInstanceLock(lock_path)
            self.assertTrue(first.acquire())
            try:
                self.assertFalse(second.acquire())
            finally:
                first.release()
            self.assertTrue(second.acquire())
            second.release()

    def test_evdev_event_batching_and_clamping(self):
        events = []
        listener = ps.EvdevMouseListener(
            on_move=lambda x, y: events.append(("move", x, y)),
            on_click=lambda x, y, btn, pressed: events.append(("click", x, y, btn.name, pressed)),
            on_scroll=lambda x, y, dx, dy: events.append(("scroll", x, y, dx, dy)),
        )
        listener._bounds = (0, 0, 100, 100)
        listener._x = 90
        listener._y = 50
        ecodes = SimpleNamespace(
            EV_REL=2,
            EV_KEY=1,
            EV_SYN=0,
            SYN_REPORT=0,
            REL_X=0,
            REL_Y=1,
            REL_WHEEL=8,
            REL_HWHEEL=6,
            BTN_LEFT=272,
            BTN_RIGHT=273,
            BTN_MIDDLE=274,
            BTN_SIDE=275,
            BTN_EXTRA=276,
        )
        listener._handle_event(SimpleNamespace(type=2, code=0, value=25), ecodes)
        listener._handle_event(SimpleNamespace(type=2, code=1, value=-10), ecodes)
        listener._handle_event(SimpleNamespace(type=2, code=8, value=-1), ecodes)
        listener._handle_event(SimpleNamespace(type=0, code=0, value=0), ecodes)
        listener._handle_event(SimpleNamespace(type=1, code=272, value=1), ecodes)
        listener._handle_event(SimpleNamespace(type=1, code=272, value=0), ecodes)

        self.assertEqual(
            events,
            [
                ("move", 100, 40),
                ("scroll", 100, 40, 0, -1),
                ("click", 100, 40, "left", True),
                ("click", 100, 40, "left", False),
            ],
        )

    def test_open_path_uses_xdg_open_on_linux(self):
        with patch.object(ps, "is_windows", return_value=False), \
             patch.object(ps.shutil, "which", return_value="/usr/bin/xdg-open"), \
             patch.object(ps.subprocess, "Popen") as popen:
            ps.open_path("/tmp/example")
        popen.assert_called_once()
        self.assertEqual(popen.call_args.args[0], ["/usr/bin/xdg-open", "/tmp/example"])


if __name__ == "__main__":
    unittest.main()
