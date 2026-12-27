#!/usr/bin/env python3

"""
AutoTap v1.0
A feature-rich auto-clicker with customizable settings and improved user interface.
"""

import math
import time
import threading
import argparse
import sys
from typing import Optional

try:
    from pynput.mouse import Button, Controller as MouseController
    from pynput.keyboard import Listener, KeyCode, Key
    PYNPUT_IMPORT_ERROR: Optional[ImportError] = None
except ImportError as exc:
    Button = None
    MouseController = None
    Listener = None
    KeyCode = None
    Key = None
    PYNPUT_IMPORT_ERROR = exc


MIN_DELAY = 0.001
MAX_DELAY = threading.TIMEOUT_MAX


def _validate_positive_finite(value: float, label: str) -> float:
    if isinstance(value, bool) or not math.isfinite(value) or value <= 0:
        raise ValueError(f"{label} must be a finite number greater than 0")
    return float(value)


def _resolve_delay(delay: float, clicks_per_second: Optional[float]) -> float:
    if clicks_per_second is not None:
        cps = _validate_positive_finite(clicks_per_second, "clicks_per_second (--cps)")
        computed_delay = 1.0 / cps
        if not math.isfinite(computed_delay) or computed_delay > MAX_DELAY:
            raise ValueError(
                f"clicks_per_second (--cps) produces a delay exceeding the maximum ({MAX_DELAY:.0f}s)"
            )
        return max(MIN_DELAY, computed_delay)

    validated_delay = _validate_positive_finite(delay, "delay (--delay)")
    if validated_delay > MAX_DELAY:
        raise ValueError(f"delay (--delay) must not exceed the maximum ({MAX_DELAY:.0f}s)")
    return max(MIN_DELAY, validated_delay)


class _ShutdownEvent(threading.Event):
    """Wake the worker on shutdown, even when set directly by a caller."""

    def __init__(self, wake):
        super().__init__()
        self._wake = wake

    def set(self):
        super().set()
        self._wake.set()


class AutoClicker:
    """Auto-Clicker with customizable settings and better error handling."""

    def __init__(self, delay: float = 0.1, button=None,
                 clicks_per_second: Optional[float] = None):
        """
        Initialize the Auto-Clicker.

        Args:
            delay: Delay between clicks in seconds
            button: Mouse button to click (left, right, middle)
            clicks_per_second: Alternative way to set click rate
        """
        if PYNPUT_IMPORT_ERROR is not None:
            raise ImportError("pynput is required to run AutoTap") from PYNPUT_IMPORT_ERROR

        # Validate and compute delay consistently with lower and platform upper bounds
        self.delay = _resolve_delay(delay, clicks_per_second)

        self.mouse = MouseController()
        self.button = Button.left if button is None else button
        self.running = False
        self.paused = False
        self.program_running = True
        self.click_count = 0
        self.start_time: Optional[float] = None
        self.elapsed_time = 0.0

        # Configurable hotkeys
        self.toggle_key = KeyCode(char='1')
        self.stop_key = KeyCode(char='0')
        self.pause_key = KeyCode(char='2')
        self.stats_key = KeyCode(char='3')

        # Threading
        self.click_thread = None
        self._session = 0
        self._listener = None
        self.lock = threading.Lock()
        self._wake = threading.Event()
        self.shutdown = _ShutdownEvent(self._wake)

        self._print_banner()
        self._print_instructions()

    def _print_banner(self):
        """Print the application banner."""
        banner = """

░█████╗░██╗░░░██╗████████╗░█████╗░████████╗░█████╗░██████╗░
██╔══██╗██║░░░██║╚══██╔══╝██╔══██╗╚══██╔══╝██╔══██╗██╔══██╗
███████║██║░░░██║░░░██║░░░██║░░██║░░░██║░░░███████║██████╔╝
██╔══██║██║░░░██║░░░██║░░░██║░░██║░░░██║░░░██╔══██║██╔═══╝░
██║░░██║╚██████╔╝░░░██║░░░╚█████╔╝░░░██║░░░██║░░██║██║░░░░░
╚═╝░░╚═╝░╚═════╝░░░░╚═╝░░░░╚════╝░░░░╚═╝░░░╚═╝░░╚═╝╚═╝░░░░░
        """
        print(banner)

    def _print_instructions(self):
        """Print usage instructions."""
        instructions = f"""
#  Configuration:
   • Click Delay: {self.delay:.3f}s ({1/self.delay:.1f} clicks/second)
   • Mouse Button: {self.button.name.title()}

# Controls:
   • Press '1' - Start/Stop clicking.
   • Press '2' - Pause/Resume clicking.  
   • Press '3' - Show statistics.
   • Press '0' - Exit program.
   • Press 'Esc' - Emergency stop.

>>> Status: Ready - Press '1' to begin.
        """
        print(instructions)

    def _ensure_click_thread(self):
        # Called under the state lock for each start or resume. A click
        # from the previous session may still be inside the mouse driver.
        self._session += 1
        self._wake.set()
        if self.click_thread is None or not self.click_thread.is_alive():
            self.click_thread = threading.Thread(target=self._click_loop, daemon=True)
            self.click_thread.start()

    def _start_clicking_locked(self):
        if self.program_running and not self.running:
            self.running = True
            self.paused = False
            self.start_time = time.monotonic()
            print("# Auto-Clicker STARTED!")
            self._ensure_click_thread()

    def _stop_clicking_locked(self):
        if self.running or self.paused:
            if self.running and self.start_time is not None:
                self.elapsed_time += time.monotonic() - self.start_time
            self.start_time = None
            self.running = False
            self.paused = False
            self._wake.set()
            print("# Auto-Clicker STOPPED.")

    def start_clicking(self):
        """Start the auto-clicking process."""
        with self.lock:
            self._start_clicking_locked()

    def stop_clicking(self):
        """Stop the auto-clicking process."""
        with self.lock:
            self._stop_clicking_locked()

    def pause_clicking(self):
        """Pause or resume the auto-clicking process."""
        with self.lock:
            if not self.program_running:
                return
            if self.running:
                if self.start_time is not None:
                    self.elapsed_time += time.monotonic() - self.start_time
                    self.start_time = None
                self.running = False
                self.paused = True
                self._wake.set()
                print("# Auto-Clicker PAUSED - Press '2' to resume.")
            elif self.paused:
                self.running = True
                self.paused = False
                self.start_time = time.monotonic()
                print("# Auto-Clicker RESUMED!")
                self._ensure_click_thread()
            else:
                print("# Not running - Press '1' to start clicking first.")

    def toggle_clicking(self):
        """Toggle the clicking state."""
        with self.lock:
            if self.running or self.paused:
                self._stop_clicking_locked()
            else:
                self._start_clicking_locked()

    def show_statistics(self):
        """Display clicking statistics."""
        with self.lock:
            elapsed = self.elapsed_time
            if self.running and self.start_time is not None:
                elapsed += time.monotonic() - self.start_time
            clicks = self.click_count
            if self.running:
                status = "Running"
            elif self.paused:
                status = "Paused"
            else:
                status = "Stopped"

        if clicks > 0 or elapsed > 0:
            cps = clicks / elapsed if elapsed > 0 else 0
            print(f"""
# Statistics:
   • Total Clicks: {clicks:,}
   • Runtime: {elapsed:.1f}s
   • Average CPS: {cps:.1f}
   • Status: {status}
            """)
        else:
            print("# No statistics available - Start clicking first!")

    def _click_loop(self):
        """Main clicking loop running in separate thread."""
        while True:
            with self.lock:
                # Consume the change and read the new state together. A change
                # during a click remains signalled for the upcoming wait.
                self._wake.clear()
                if not self.program_running or self.shutdown.is_set():
                    break
                should_click = self.running
                session = self._session

            if should_click:
                try:
                    self.mouse.click(self.button)
                    with self.lock:
                        self.click_count += 1

                    self._wake.wait(self.delay)
                except Exception as e:
                    with self.lock:
                        if self.running and session == self._session:
                            print(f"# Error during clicking: {e}")
                            self._stop_clicking_locked()
                    # Recheck state in this worker. A concurrent restart may
                    # already have observed it alive and reused it.
                    continue
            else:
                self._wake.wait()

    @staticmethod
    def _matches_key(pressed_key, target_key) -> bool:
        if pressed_key is None or target_key is None:
            return False
        try:
            if pressed_key == target_key:
                return True
        except (AttributeError, TypeError):
            pass
        pressed_char = getattr(pressed_key, 'char', None)
        target_char = getattr(target_key, 'char', None)
        return pressed_char is not None and pressed_char == target_char

    def on_key_press(self, key):
        """Handle keyboard input using configured hotkeys."""
        if key is None:
            return None
        if self._matches_key(key, self.toggle_key):
            self.toggle_clicking()
        elif self._matches_key(key, self.pause_key):
            self.pause_clicking()
        elif self._matches_key(key, self.stats_key):
            self.show_statistics()
        elif self._matches_key(key, self.stop_key):
            self.exit_program()
            return False
        else:
            esc_key = getattr(Key, 'esc', None) if Key is not None else None
            if esc_key is not None:
                try:
                    is_esc = key == esc_key
                except (AttributeError, TypeError):
                    is_esc = False
                if is_esc:
                    with self.lock:
                        should_announce = self.program_running
                    if should_announce:
                        print("# Emergency stop!")
                    self.exit_program()
                    return False
        return None

    def _begin_shutdown(self, clear_listener: bool = False):
        with self.lock:
            already_stopped = not self.program_running
            if self.running and self.start_time is not None:
                self.elapsed_time += time.monotonic() - self.start_time
                self.start_time = None
            self.running = False
            self.paused = False
            self.program_running = False
            self.shutdown.set()
            thread = self.click_thread
            listener = self._listener
            if clear_listener:
                self._listener = None
        return already_stopped, thread, listener

    @staticmethod
    def _stop_listener_and_join_thread(listener, thread, timeout: float = 2.0):
        try:
            if listener is not None and listener is not threading.current_thread():
                stop = getattr(listener, "stop", None)
                if callable(stop):
                    stop()
        finally:
            if thread is not None and thread is not threading.current_thread():
                thread.join(timeout=timeout)

    def exit_program(self):
        """Gracefully exit the program."""
        already_stopped, thread, listener = self._begin_shutdown()
        if already_stopped:
            return
        print("\n# Shutting down Auto-Clicker...")
        self._stop_listener_and_join_thread(listener, thread)
        self.show_statistics()
        print("# Exiting...")

    def run(self) -> int:
        """Run the listener and return a process exit status after cleanup."""
        with self.lock:
            if not self.program_running:
                return 0
        print("# Auto-Clicker is ready! Press hotkeys to control.")

        try:
            with Listener(on_press=self.on_key_press) as listener:
                with self.lock:
                    self._listener = listener
                    already_stopped = not self.program_running
                if already_stopped:
                    listener.stop()
                else:
                    listener.join()
        except KeyboardInterrupt:
            self.exit_program()
        except Exception as e:
            print(f"# Unexpected error: {e}")
            return 1
        finally:
            _, thread, _ = self._begin_shutdown(clear_listener=True)
            self._stop_listener_and_join_thread(None, thread)
        return 0


def parse_arguments(argv=None):
    """Parse command line arguments."""
    parser = argparse.ArgumentParser(description='AutoTap v1.0')
    parser.add_argument('--delay', '-d', type=float, default=0.1,
                       help='Delay between clicks in seconds (default: 0.1)')
    parser.add_argument('--cps', '-c', type=float,
                       help='Clicks per second (overrides delay)')
    parser.add_argument('--button', '-b', choices=['left', 'right', 'middle'],
                       default='left', help='Mouse button to click (default: left)')
    args = parser.parse_args(argv)
    try:
        if args.cps is not None:
            _resolve_delay(args.delay, args.cps)
        _resolve_delay(args.delay, None)
    except ValueError as exc:
        parser.error(str(exc))
    return args


def main():
    """Main entry point."""
    args = parse_arguments()

    try:
        if PYNPUT_IMPORT_ERROR is not None:
            raise ImportError(f"pynput is unavailable: {PYNPUT_IMPORT_ERROR}") from PYNPUT_IMPORT_ERROR

        # Convert button string to Button enum
        button_map = {
            'left': Button.left,
            'right': Button.right,
            'middle': Button.middle
        }

        clicker = AutoClicker(
            delay=args.delay,
            button=button_map[args.button],
            clicks_per_second=args.cps
        )
        status = clicker.run()
        if status:
            sys.exit(status)
    except KeyboardInterrupt:
        print("\n# Program interrupted by user.")
    except ImportError as e:
        print(f"# Missing dependency: {e}")
        print("# Check your desktop input permissions and install pynput with pip.")
        sys.exit(1)
    except Exception as e:
        print(f"# Fatal error: {e}")
        sys.exit(1)


if __name__ == "__main__":
    main()
