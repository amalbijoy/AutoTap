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

        # Validate and compute delay consistently with lower bound clamp
        if clicks_per_second is not None:
            if not math.isfinite(clicks_per_second) or clicks_per_second <= 0:
                raise ValueError("clicks_per_second (--cps) must be greater than 0")
            self.delay = max(0.001, 1.0 / clicks_per_second)
        else:
            if not math.isfinite(delay) or delay <= 0:
                raise ValueError("delay (--delay) must be greater than 0")
            self.delay = max(0.001, delay)  # Minimum delay to prevent system overload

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
        self.lock = threading.Lock()
        self.shutdown = threading.Event()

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
        if self.click_thread is None or not self.click_thread.is_alive():
            self.click_thread = threading.Thread(target=self._click_loop, daemon=True)
            self.click_thread.start()

    def start_clicking(self):
        """Start the auto-clicking process."""
        with self.lock:
            if self.program_running and not self.running:
                self.running = True
                self.paused = False
                self.start_time = time.monotonic()
                print("# Auto-Clicker STARTED!")
                self._ensure_click_thread()

    def stop_clicking(self):
        """Stop the auto-clicking process."""
        with self.lock:
            if self.running or self.paused:
                if self.running and self.start_time is not None:
                    self.elapsed_time += time.monotonic() - self.start_time
                self.start_time = None
                self.running = False
                self.paused = False
                print("# Auto-Clicker STOPPED.")

    def pause_clicking(self):
        """Pause or resume the auto-clicking process."""
        with self.lock:
            if self.running:
                if self.start_time is not None:
                    self.elapsed_time += time.monotonic() - self.start_time
                    self.start_time = None
                self.running = False
                self.paused = True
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
            active = self.running or self.paused
        if active:
            self.stop_clicking()
        else:
            self.start_clicking()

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
                if not self.program_running:
                    break
                should_click = self.running

            if should_click:
                try:
                    self.mouse.click(self.button)
                    with self.lock:
                        self.click_count += 1

                    self.shutdown.wait(self.delay)
                except Exception as e:
                    print(f"# Error during clicking: {e}")
                    self.stop_clicking()
                    break
            else:
                self.shutdown.wait(0.01)  # Small delay when not clicking

    @staticmethod
    def _matches_key(pressed_key, target_key) -> bool:
        if pressed_key == target_key:
            return True
        pressed_char = getattr(pressed_key, 'char', None)
        target_char = getattr(target_key, 'char', None)
        return pressed_char is not None and pressed_char == target_char

    def on_key_press(self, key):
        """Handle keyboard input using configured hotkeys."""
        try:
            if self._matches_key(key, self.toggle_key):
                self.toggle_clicking()
            elif self._matches_key(key, self.pause_key):
                self.pause_clicking()
            elif self._matches_key(key, self.stats_key):
                self.show_statistics()
            elif self._matches_key(key, self.stop_key):
                self.exit_program()
                return False
            elif key == Key.esc:
                print("# Emergency stop!")
                self.exit_program()
                return False
        except AttributeError:
            pass  # Special keys without char attribute

    def exit_program(self):
        """Gracefully exit the program."""
        print("\n# Shutting down Auto-Clicker...")
        with self.lock:
            if self.running and self.start_time is not None:
                self.elapsed_time += time.monotonic() - self.start_time
                self.start_time = None
            self.running = False
            self.paused = False
            self.program_running = False
            self.shutdown.set()
        self.show_statistics()
        print("# Exiting...")

    def run(self):
        """Start the keyboard listener and main program loop."""
        print("# Auto-Clicker is ready! Press hotkeys to control.")

        try:
            with Listener(on_press=self.on_key_press) as listener:
                listener.join()
        except KeyboardInterrupt:
            self.exit_program()
        except Exception as e:
            print(f"# Unexpected error: {e}")
        finally:
            with self.lock:
                self.running = False
                self.program_running = False
                self.shutdown.set()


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
    if args.cps is not None and (not math.isfinite(args.cps) or args.cps <= 0):
        parser.error("--cps must be greater than 0")
    if not math.isfinite(args.delay) or args.delay <= 0:
        parser.error("--delay must be greater than 0")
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
        clicker.run()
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
