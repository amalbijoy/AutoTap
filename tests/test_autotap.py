import io
import threading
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
            for value in ("0", "-1", "nan", "inf", "-inf"):
                with self.subTest(flag=flag, value=value), self.assertRaises(SystemExit):
                    app.parse_arguments([flag, value])
                with self.subTest(flag=flag, equals_value=value), self.assertRaises(SystemExit):
                    app.parse_arguments([f"{flag}={value}"])
        with self.assertRaises(SystemExit):
            app.parse_arguments(["--cps", "10", "--delay", "0"])
        self.assertEqual(app.AutoClicker(clicks_per_second=5000).delay, 0.001)
        self.assertEqual(app.AutoClicker(delay=0.0001).delay, 0.001)
        self.assertEqual(app.AutoClicker(delay=2, clicks_per_second=4).delay, 0.25)

    def test_rate_overflow_and_max_delay_rejected(self):
        for argv in (
            ["--cps", "1e-320"],
            ["--cps", "1e-300"],
            ["--delay", "1e20"],
            ["--delay", str(app.MAX_DELAY + 1)],
        ):
            with self.subTest(argv=argv), self.assertRaises(SystemExit):
                app.parse_arguments(argv)
        for kwargs in (
            {"clicks_per_second": 1e-320},
            {"clicks_per_second": 1e-300},
            {"clicks_per_second": float("-inf")},
            {"clicks_per_second": True},
            {"delay": app.MAX_DELAY + 1},
            {"delay": float("nan")},
            {"delay": True},
        ):
            with self.subTest(kwargs=kwargs), self.assertRaises(ValueError):
                app.AutoClicker(**kwargs)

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

    def test_pause_clicking_after_exit_is_noop(self):
        clicker = app.AutoClicker()
        clicker.exit_program()
        before = self.out.getvalue()
        clicker.pause_clicking()
        self.assertEqual(self.out.getvalue(), before)
        self.assertFalse(clicker.paused)
        self.assertIsNone(clicker.click_thread)

    def test_toggle_clicking_is_atomic_under_lock(self):
        clicker = app.AutoClicker()
        real_lock = threading.Lock()
        acquisitions = 0

        class CountingLock:
            def __enter__(self):
                nonlocal acquisitions
                real_lock.acquire()
                acquisitions += 1
                return self

            def __exit__(self, exc_type, exc, tb):
                real_lock.release()

        clicker.lock = CountingLock()
        with patch.object(clicker, "_ensure_click_thread"):
            clicker.toggle_clicking()
            self.assertTrue(clicker.running)
            self.assertEqual(acquisitions, 1)

            clicker.toggle_clicking()
            self.assertFalse(clicker.running)
            self.assertEqual(acquisitions, 2)

            # Toggling while paused stops without releasing/reacquiring the lock.
            clicker.toggle_clicking()
            clicker.pause_clicking()
            acquisitions = 0
            clicker.toggle_clicking()
            self.assertFalse(clicker.running)
            self.assertFalse(clicker.paused)
            self.assertEqual(acquisitions, 1)

    def test_restarting_or_resuming_interrupts_the_previous_click_delay(self):
        for pause in (False, True):
            with self.subTest(pause=pause):
                clicker = app.AutoClicker(delay=60)
                clicked = threading.Event()
                clicker.mouse = SimpleNamespace(click=lambda button: clicked.set())
                try:
                    clicker.start_clicking()
                    self.assertTrue(clicked.wait(2))
                    worker = clicker.click_thread
                    if pause:
                        clicker.pause_clicking()
                    else:
                        clicker.stop_clicking()
                    clicked.clear()
                    if pause:
                        clicker.pause_clicking()
                    else:
                        clicker.start_clicking()
                    self.assertTrue(clicked.wait(1), "Still waiting on the previous interval")
                    self.assertIs(clicker.click_thread, worker)
                finally:
                    clicker.exit_program()
                self.assertEqual(clicker.click_count, 2)
                self.assertFalse(worker.is_alive())

    def test_delayed_failure_cannot_stop_a_restart_or_resume(self):
        for pause in (False, True):
            with self.subTest(pause=pause):
                clicker = app.AutoClicker(delay=60)
                started, release, clicked = (threading.Event() for _ in range(3))

                def click(button):
                    if not started.is_set():
                        started.set()
                        release.wait(5)
                        raise RuntimeError("previous session")
                    clicked.set()

                clicker.mouse = SimpleNamespace(click=click)
                try:
                    clicker.start_clicking()
                    self.assertTrue(started.wait(2))
                    if pause:
                        clicker.pause_clicking()
                        clicker.pause_clicking()
                    else:
                        clicker.stop_clicking()
                        clicker.start_clicking()
                    release.set()
                    self.assertTrue(clicked.wait(1))
                    self.assertTrue(clicker.running)
                finally:
                    release.set()
                    clicker.exit_program()
                self.assertEqual(clicker.click_count, 1)

    def test_current_click_failure_stops_and_allows_restart(self):
        clicker = app.AutoClicker(delay=60)
        stopped, clicked = threading.Event(), threading.Event()
        original = clicker._stop_clicking_locked

        def stop():
            original()
            stopped.set()

        def fail(button):
            raise RuntimeError("mouse unavailable")

        clicker.mouse = SimpleNamespace(click=fail)
        try:
            with patch.object(clicker, "_stop_clicking_locked", stop):
                clicker.start_clicking()
                self.assertTrue(stopped.wait(2))
                self.assertFalse(clicker.running)
                self.assertIn("mouse unavailable", self.out.getvalue())
                clicker.mouse.click = lambda button: clicked.set()
                clicker.start_clicking()
                self.assertTrue(clicked.wait(1))
        finally:
            clicker.exit_program()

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

    def test_exit_program_is_idempotent_and_joins_worker(self):
        clicker = app.AutoClicker(delay=60)
        entered = threading.Event()
        release = threading.Event()

        def slow_click(button):
            entered.set()
            release.wait(2)

        clicker.mouse = SimpleNamespace(click=slow_click)
        self.addCleanup(release.set)
        self.addCleanup(clicker.shutdown.set)

        clicker.start_clicking()
        self.assertTrue(entered.wait(2))
        timer = threading.Timer(0.05, release.set)
        timer.start()
        self.addCleanup(timer.cancel)

        clicker.exit_program()
        self.assertFalse(clicker.click_thread.is_alive())
        self.assertEqual(clicker.click_count, 1)
        output_after_first = self.out.getvalue()
        self.assertEqual(output_after_first.count("# Shutting down Auto-Clicker..."), 1)
        self.assertIn("Total Clicks: 1", output_after_first)

        clicker.exit_program()
        self.assertEqual(self.out.getvalue(), output_after_first)

    def test_escape_after_exit_does_not_repeat_emergency_message(self):
        clicker = app.AutoClicker()
        clicker.exit_program()
        before = self.out.getvalue()
        self.assertFalse(clicker.on_key_press(app.Key.esc))
        self.assertEqual(self.out.getvalue(), before)

    def test_exit_program_stops_active_listener_from_other_thread(self):
        clicker = app.AutoClicker()
        joined = threading.Event()
        stopped = threading.Event()

        class FakeListener:
            def __init__(self, on_press):
                self.on_press = on_press

            def __enter__(self):
                return self

            def __exit__(self, exc_type, exc, tb):
                stopped.set()

            def join(self):
                joined.set()
                stopped.wait(2)

            def stop(self):
                stopped.set()

        with patch.object(app, "Listener", FakeListener):
            runner = threading.Thread(target=clicker.run)
            runner.start()
            self.assertTrue(joined.wait(2))
            clicker.exit_program()
            runner.join(2)
            self.assertFalse(runner.is_alive())
            self.assertTrue(stopped.is_set())
            self.assertIsNone(clicker._listener)

    def test_run_finalizes_state_and_joins_worker_on_unexpected_error(self):
        clicker = app.AutoClicker(delay=60)
        clicked = threading.Event()
        clicker.mouse = SimpleNamespace(click=lambda button: clicked.set())
        self.addCleanup(clicker.shutdown.set)

        class FailingListener:
            def __init__(self, on_press):
                self.on_press = on_press

            def __enter__(self):
                return self

            def __exit__(self, exc_type, exc, tb):
                return False

            def join(self):
                clicker.start_clicking()
                if not clicked.wait(2):
                    raise AssertionError("worker did not click")
                raise RuntimeError("boom")

            def stop(self):
                return None

        with patch.object(app, "Listener", FailingListener):
            self.assertEqual(clicker.run(), 1)

        self.assertFalse(clicker.running)
        self.assertFalse(clicker.paused)
        self.assertFalse(clicker.program_running)
        self.assertIsNone(clicker.start_time)
        self.assertTrue(clicker.shutdown.is_set())
        self.assertFalse(clicker.click_thread.is_alive())
        self.assertIn("# Unexpected error: boom", self.out.getvalue())

    def test_listener_startup_failure_exits_nonzero(self):
        buttons = SimpleNamespace(left=app.Button.left, right=None, middle=None)
        with patch.object(app, "Button", buttons), patch.object(app.sys, "argv", ["AutoTap"]), \
                patch.object(app, "Listener", side_effect=RuntimeError("listener unavailable")), \
                self.assertRaises(SystemExit) as exit_status:
            app.main()
        self.assertEqual(exit_status.exception.code, 1)
        self.assertIn("listener unavailable", self.out.getvalue())

    def test_listener_interrupt_is_a_clean_exit(self):
        with patch.object(app, "Listener", side_effect=KeyboardInterrupt):
            self.assertEqual(app.AutoClicker().run(), 0)

    def test_run_skips_listener_if_already_exited(self):
        clicker = app.AutoClicker()
        clicker.exit_program()
        constructed = False

        def fail_if_called(on_press):
            nonlocal constructed
            constructed = True
            raise AssertionError("Listener should not be created after exit")

        with patch.object(app, "Listener", fail_if_called):
            clicker.run()
        self.assertFalse(constructed)

    def test_shutdown_event_alone_stops_click_loop(self):
        clicker = app.AutoClicker(delay=60)
        clicked = threading.Event()
        clicker.mouse = SimpleNamespace(click=lambda button: clicked.set())
        self.addCleanup(clicker.shutdown.set)
        clicker.start_clicking()
        self.assertTrue(clicked.wait(2))
        clicker.shutdown.set()
        clicker.click_thread.join(2)
        self.assertFalse(clicker.click_thread.is_alive())
        self.assertEqual(clicker.click_count, 1)

    def test_on_key_press_guards_none_key_and_missing_key_enum(self):
        clicker = app.AutoClicker()

        class BrokenEq:
            def __eq__(self, other):
                raise TypeError("cannot compare")

        class AttrEq:
            def __eq__(self, other):
                raise AttributeError("missing attr")

        for bad_key in (None, object(), 123, BrokenEq(), AttrEq()):
            self.assertIsNone(clicker.on_key_press(bad_key))
            self.assertTrue(clicker.program_running)

        with patch.object(app, "Key", None):
            self.assertIsNone(clicker.on_key_press(object()))
            self.assertTrue(clicker.program_running)

        with patch.object(app, "Key", SimpleNamespace()):
            self.assertIsNone(clicker.on_key_press(object()))
            self.assertTrue(clicker.program_running)

        clicker.toggle_key = None
        self.assertIsNone(clicker.on_key_press(None))
        self.assertFalse(clicker.running)

        # Action errors must not be silently swallowed as key-attribute errors.
        with patch.object(clicker, "show_statistics", side_effect=AttributeError("bug")):
            with self.assertRaises(AttributeError):
                clicker.on_key_press(clicker.stats_key)
