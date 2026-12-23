import io
import unittest
from contextlib import ExitStack, redirect_stderr, redirect_stdout
from types import SimpleNamespace
from unittest.mock import patch

import AutoTap as app


class AutoTapTests(unittest.TestCase):
    def setUp(self):
        resources = ExitStack()
        self.addCleanup(resources.close)
        self.out = resources.enter_context(redirect_stdout(io.StringIO()))
        resources.enter_context(redirect_stderr(io.StringIO()))
        resources.enter_context(patch.multiple(
            app, PYNPUT_IMPORT_ERROR=None, MouseController=lambda: None,
            Button=SimpleNamespace(left=SimpleNamespace(name="left")),
            KeyCode=SimpleNamespace, Key=SimpleNamespace(esc=object()),
        ))

    def test_rate_validation_and_clamp(self):
        for flag in ("--cps", "--delay"):
            for value in ("0", "-1", "nan", "inf"):
                with self.subTest(flag=flag, value=value), self.assertRaises(SystemExit):
                    app.parse_arguments([flag, value])
        self.assertEqual(app.AutoClicker(clicks_per_second=5000).delay, 0.001)
        self.assertEqual(app.AutoClicker(delay=0.0001).delay, 0.001)
        self.assertEqual(app.AutoClicker(delay=2, clicks_per_second=4).delay, 0.25)

    def test_hotkeys_exclude_paused_and_stopped_time(self):
        clicker = app.AutoClicker()
        with patch.object(clicker, "_ensure_click_thread"), \
                patch.object(app.time, "monotonic", side_effect=[10, 13, 20, 22, 30, 31]):
            for key in "12211":
                clicker.on_key_press(SimpleNamespace(char=key))
            self.assertFalse(clicker.on_key_press(clicker.stop_key))
        self.assertEqual(clicker.elapsed_time, 6)
        self.assertFalse(clicker.program_running)
        self.assertIn("Runtime: 6.0s", self.out.getvalue())

    def test_pause_cannot_start_a_stopped_worker(self):
        clicker = app.AutoClicker()
        clicker.pause_clicking()
        self.assertIsNone(clicker.click_thread)
        self.assertFalse(clicker.paused)

    def test_escape_wakes_the_worker_without_a_real_mouse(self):
        clicker = app.AutoClicker(delay=60)
        clicked = app.threading.Event()
        clicker.mouse = SimpleNamespace(click=lambda button: clicked.set())
        self.addCleanup(clicker.shutdown.set)
        clicker.start_clicking()
        self.assertTrue(clicked.wait(2))
        self.assertFalse(clicker.on_key_press(app.Key.esc))
        clicker.click_thread.join(2)
        self.assertFalse(clicker.click_thread.is_alive())
        self.assertEqual(clicker.click_count, 1)
