"""Platform-specific helpers for Windows and Linux (X11 and Wayland)."""
from __future__ import annotations

import logging
import os
import re
import select
import shutil
import subprocess
import sys
import threading
import webbrowser
from pathlib import Path
from types import SimpleNamespace


def is_windows() -> bool:
    return os.name == "nt"


def is_linux() -> bool:
    return sys.platform.startswith("linux")


def is_wayland() -> bool:
    if not is_linux():
        return False
    session = os.environ.get("XDG_SESSION_TYPE", "").lower()
    return session == "wayland" or bool(os.environ.get("WAYLAND_DISPLAY"))


def enable_dpi_awareness() -> None:
    """Keep callback coordinates consistent across mixed-DPI monitors on Windows."""
    if not is_windows():
        return
    import ctypes

    try:
        ctypes.windll.shcore.SetProcessDpiAwareness(2)
    except (AttributeError, OSError):
        ctypes.windll.user32.SetProcessDPIAware()


def _parse_xrandr_current(output: str) -> tuple[int, int] | None:
    match = re.search(r"current\s+(\d+)\s*x\s*(\d+)", output)
    if not match:
        return None
    return int(match.group(1)), int(match.group(2))


def _linux_desktop_bounds() -> dict[str, int | None]:
    if shutil.which("xrandr") and os.environ.get("DISPLAY"):
        try:
            proc = subprocess.run(
                ["xrandr", "--current"],
                capture_output=True,
                text=True,
                timeout=3,
                check=False,
            )
            parsed = _parse_xrandr_current(proc.stdout)
            if parsed is not None:
                return {"x": 0, "y": 0, "width": parsed[0], "height": parsed[1]}
        except (OSError, subprocess.SubprocessError):
            pass

    if os.environ.get("DISPLAY"):
        try:
            from Xlib import display as xdisplay

            dpy = xdisplay.Display()
            try:
                screen = dpy.screen()
                return {
                    "x": 0,
                    "y": 0,
                    "width": int(screen.width_in_pixels),
                    "height": int(screen.height_in_pixels),
                }
            finally:
                dpy.close()
        except Exception:
            pass

    return {"x": 0, "y": 0, "width": None, "height": None}


def _linux_pointer_position() -> tuple[int, int] | None:
    if not os.environ.get("DISPLAY"):
        return None
    try:
        from Xlib import display as xdisplay

        dpy = xdisplay.Display()
        try:
            data = dpy.screen().root.query_pointer()._data
            return int(data["root_x"]), int(data["root_y"])
        finally:
            dpy.close()
    except Exception:
        return None


def desktop_metadata(backend: str = "pynput") -> dict:
    if is_windows():
        import ctypes

        user32 = ctypes.windll.user32
        return {
            "desktop": {
                "x": user32.GetSystemMetrics(76),
                "y": user32.GetSystemMetrics(77),
                "width": user32.GetSystemMetrics(78),
                "height": user32.GetSystemMetrics(79),
            },
            "platform": "Windows",
            "capture": ["move", "click", "scroll"],
            "sampling": "all mouse callbacks delivered by pynput; no artificial resampling",
        }

    meta = {
        "desktop": _linux_desktop_bounds(),
        "platform": "Linux",
        "session_type": "wayland" if is_wayland() else "x11",
        "input_backend": backend,
        "capture": ["move", "click", "scroll"],
        "sampling": (
            "all mouse events delivered by evdev (accumulated relative motion); no artificial resampling"
            if backend == "evdev"
            else "all mouse callbacks delivered by pynput; no artificial resampling"
        ),
    }
    return meta


def open_path(path: str | Path) -> None:
    target = Path(path)
    if is_windows():
        os.startfile(str(target))
        return

    opener = shutil.which("xdg-open")
    if opener:
        subprocess.Popen(
            [opener, str(target)],
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
            start_new_session=True,
        )
        return

    if target.suffix.lower() in {".html", ".htm"}:
        webbrowser.open(target.as_uri())
        return

    raise RuntimeError(
        f"Cannot open {target}: xdg-open was not found. Install xdg-utils or open it manually."
    )


def show_alert(title: str, message: str, error: bool = False) -> None:
    if is_windows():
        import ctypes

        flags = 0x10 if error else 0x40
        ctypes.windll.user32.MessageBoxW(None, message, title, flags)
        return

    print(f"{title}: {message}", file=sys.stderr)

    zenity = shutil.which("zenity")
    if zenity:
        flag = "--error" if error else "--info"
        subprocess.Popen(
            [zenity, flag, f"--title={title}", f"--text={message}"],
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
        )
        return

    kdialog = shutil.which("kdialog")
    if kdialog:
        flag = "--error" if error else "--msgbox"
        subprocess.Popen(
            [kdialog, flag, message, "--title", title],
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
        )
        return

    notify = shutil.which("notify-send")
    if notify:
        urgency = "critical" if error else "normal"
        subprocess.Popen(
            [notify, "-u", urgency, title, message],
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
        )


class SingleInstanceLock:
    """Prevent duplicate tray recorder instances on Windows and POSIX."""

    def __init__(self, lock_path: Path):
        self.lock_path = Path(lock_path)
        self._handle = None
        self._fd = None
        self.acquired = False

    def acquire(self) -> bool:
        if is_windows():
            import ctypes

            kernel32 = ctypes.windll.kernel32
            kernel32.CreateMutexW.restype = ctypes.c_void_p
            handle = kernel32.CreateMutexW(None, False, "Local\\MouseRecorderTray")
            if not handle:
                raise ctypes.WinError()
            self._handle = handle
            if kernel32.GetLastError() == 183:
                return False
            self.acquired = True
            return True

        import fcntl

        self.lock_path.parent.mkdir(parents=True, exist_ok=True)
        fd = self.lock_path.open("a+", encoding="utf-8")
        try:
            fcntl.flock(fd.fileno(), fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError:
            fd.close()
            return False
        self._fd = fd
        self.acquired = True
        return True

    def release(self) -> None:
        if is_windows():
            if self._handle is not None:
                import ctypes

                kernel32 = ctypes.windll.kernel32
                kernel32.CloseHandle.argtypes = [ctypes.c_void_p]
                kernel32.CloseHandle(self._handle)
                self._handle = None
            self.acquired = False
            return

        if self._fd is not None:
            import fcntl

            try:
                fcntl.flock(self._fd.fileno(), fcntl.LOCK_UN)
            except OSError:
                pass
            try:
                self._fd.close()
            except OSError:
                pass
            self._fd = None
        self.acquired = False

    def __enter__(self) -> SingleInstanceLock:
        self.acquire()
        return self

    def __exit__(self, exc_type, exc, tb) -> None:
        self.release()


def _find_evdev_mouse_devices():
    import evdev

    devices = []
    for path in evdev.list_devices():
        try:
            dev = evdev.InputDevice(path)
        except OSError:
            continue
        try:
            caps = dev.capabilities()
            rels = caps.get(evdev.ecodes.EV_REL, [])
            keys = caps.get(evdev.ecodes.EV_KEY, [])
            if (
                evdev.ecodes.REL_X in rels
                and evdev.ecodes.REL_Y in rels
                and evdev.ecodes.BTN_LEFT in keys
            ):
                devices.append(dev)
            else:
                dev.close()
        except OSError:
            dev.close()
    return devices


class EvdevMouseListener:
    """System-wide Linux mouse listener via evdev (works on Wayland and X11).

    evdev reports relative pointer deltas rather than compositor-resolved
    coordinates, so x/y are accumulated from the initial pointer position
    (when available via X11) or (0, 0), and clamped to desktop bounds when known.
    """

    def __init__(self, on_move=None, on_click=None, on_scroll=None, devices=None):
        self.on_move = on_move
        self.on_click = on_click
        self.on_scroll = on_scroll
        self._devices = list(devices) if devices is not None else []
        self._stop_event = threading.Event()
        self._thread: threading.Thread | None = None
        self._wake_r: int | None = None
        self._wake_w: int | None = None
        self._x = 0
        self._y = 0
        self._pending_dx = 0
        self._pending_dy = 0
        self._pending_scroll_x = 0
        self._pending_scroll_y = 0
        self._bounds: tuple[int, int, int, int] | None = None

    def _init_position(self) -> None:
        bounds = _linux_desktop_bounds()
        width = bounds.get("width")
        height = bounds.get("height")
        if isinstance(width, int) and isinstance(height, int) and width > 0 and height > 0:
            x0 = int(bounds.get("x") or 0)
            y0 = int(bounds.get("y") or 0)
            self._bounds = (x0, y0, x0 + width - 1, y0 + height - 1)
            self._x = x0 + width // 2
            self._y = y0 + height // 2

        pos = _linux_pointer_position()
        if pos is not None:
            self._x, self._y = pos

    def _clamp(self, x: int, y: int) -> tuple[int, int]:
        if self._bounds is None:
            return x, y
        min_x, min_y, max_x, max_y = self._bounds
        return max(min_x, min(max_x, x)), max(min_y, min(max_y, y))

    def _handle_event(self, ev, ecodes) -> None:
        if ev.type == ecodes.EV_REL:
            if ev.code == ecodes.REL_X:
                self._pending_dx += int(ev.value)
            elif ev.code == ecodes.REL_Y:
                self._pending_dy += int(ev.value)
            elif ev.code == ecodes.REL_WHEEL:
                self._pending_scroll_y += int(ev.value)
            elif ev.code == ecodes.REL_HWHEEL:
                self._pending_scroll_x += int(ev.value)
        elif ev.type == ecodes.EV_KEY:
            button_map = {
                ecodes.BTN_LEFT: "left",
                ecodes.BTN_RIGHT: "right",
                ecodes.BTN_MIDDLE: "middle",
                ecodes.BTN_SIDE: "x1",
                ecodes.BTN_EXTRA: "x2",
            }
            name = button_map.get(ev.code)
            if name and ev.value in (0, 1):
                if self._pending_dx or self._pending_dy:
                    self._flush_move()
                if self.on_click:
                    self.on_click(
                        self._x,
                        self._y,
                        SimpleNamespace(name=name),
                        bool(ev.value),
                    )
        elif ev.type == ecodes.EV_SYN and ev.code == ecodes.SYN_REPORT:
            if self._pending_dx or self._pending_dy:
                self._flush_move()
            if self._pending_scroll_x or self._pending_scroll_y:
                dx, dy = self._pending_scroll_x, self._pending_scroll_y
                self._pending_scroll_x = 0
                self._pending_scroll_y = 0
                if self.on_scroll:
                    self.on_scroll(self._x, self._y, dx, dy)

    def _flush_move(self) -> None:
        self._x, self._y = self._clamp(
            self._x + self._pending_dx, self._y + self._pending_dy
        )
        self._pending_dx = 0
        self._pending_dy = 0
        if self.on_move:
            self.on_move(self._x, self._y)

    def _run(self) -> None:
        from evdev import ecodes

        devices_by_fd = {dev.fd: dev for dev in self._devices}
        try:
            while not self._stop_event.is_set() and devices_by_fd:
                fds = list(devices_by_fd.keys())
                if self._wake_r is not None:
                    fds.append(self._wake_r)
                readable, _, _ = select.select(fds, [], [], 0.5)
                if self._stop_event.is_set():
                    break
                for fd in readable:
                    if fd == self._wake_r:
                        try:
                            os.read(self._wake_r, 64)
                        except OSError:
                            pass
                        continue
                    dev = devices_by_fd.get(fd)
                    if dev is None:
                        continue
                    try:
                        for ev in dev.read():
                            self._handle_event(ev, ecodes)
                    except OSError:
                        logging.warning("evdev device disconnected: %s", dev.path)
                        devices_by_fd.pop(fd, None)
                        try:
                            dev.close()
                        except OSError:
                            pass
        finally:
            for dev in devices_by_fd.values():
                try:
                    dev.close()
                except OSError:
                    pass
            if self._wake_r is not None:
                try:
                    os.close(self._wake_r)
                except OSError:
                    pass
                self._wake_r = None
            if self._wake_w is not None:
                try:
                    os.close(self._wake_w)
                except OSError:
                    pass
                self._wake_w = None

    def start(self) -> None:
        if self._thread is not None and self._thread.is_alive():
            return
        if not self._devices:
            self._devices = _find_evdev_mouse_devices()
        if not self._devices:
            raise RuntimeError(
                "No readable mouse devices found via evdev. "
                "Add your user to the 'input' group (sudo usermod -aG input $USER) "
                "and log out/in, or run under X11."
            )
        self._init_position()
        self._stop_event.clear()
        self._wake_r, self._wake_w = os.pipe()
        self._thread = threading.Thread(target=self._run, daemon=True)
        self._thread.start()

    def stop(self) -> None:
        self._stop_event.set()
        if self._wake_w is not None:
            try:
                os.write(self._wake_w, b"x")
            except OSError:
                pass
        if self._thread is not None and self._thread is not threading.current_thread():
            self._thread.join(timeout=2.0)

    def is_alive(self) -> bool:
        return self._thread is not None and self._thread.is_alive()


def create_mouse_listener(on_move, on_click, on_scroll):
    """Create the best mouse listener for the current platform/session.

    Returns (listener, backend_name).
    """
    forced = os.environ.get("MOUSE_RECORDER_BACKEND", "").strip().lower()
    if is_linux() and (forced == "evdev" or (forced != "pynput" and is_wayland())):
        try:
            devices = _find_evdev_mouse_devices()
            if devices:
                return (
                    EvdevMouseListener(
                        on_move=on_move,
                        on_click=on_click,
                        on_scroll=on_scroll,
                        devices=devices,
                    ),
                    "evdev",
                )
            if forced == "evdev":
                raise RuntimeError("MOUSE_RECORDER_BACKEND=evdev requested, but no readable mouse devices found.")
            logging.warning(
                "Wayland session detected, but no readable /dev/input/event* mouse devices found. "
                "Falling back to pynput (XWayland windows only). Add your user to the 'input' group "
                "for system-wide capture."
            )
        except ImportError:
            if forced == "evdev":
                raise
            logging.warning(
                "Wayland session detected, but python-evdev is not installed. "
                "Falling back to pynput (XWayland windows only)."
            )

    from pynput import mouse

    return mouse.Listener(on_move=on_move, on_click=on_click, on_scroll=on_scroll), "pynput"


class _ZenityMessageBox:
    def __init__(self, exe: str):
        self._exe = exe

    def _run(self, flag: str, title: str, message: str) -> bool:
        proc = subprocess.run(
            [self._exe, flag, f"--title={title}", f"--text={message}"],
            capture_output=True,
            text=True,
            check=False,
        )
        return proc.returncode == 0

    def showinfo(self, title: str, message: str, parent=None) -> None:
        self._run("--info", title, message)

    def showerror(self, title: str, message: str, parent=None) -> None:
        self._run("--error", title, message)

    def askyesno(self, title: str, message: str, parent=None) -> bool:
        return self._run("--question", title, message)


class _ZenityFileDialog:
    def __init__(self, exe: str):
        self._exe = exe

    def askopenfilename(
        self,
        parent=None,
        title: str = "Select file",
        initialdir: str | None = None,
        filetypes=None,
    ) -> str:
        cmd = [self._exe, "--file-selection", f"--title={title}"]
        if initialdir:
            cmd.append(f"--filename={str(Path(initialdir)) + os.sep}")
        if filetypes:
            for label, pattern in filetypes:
                cmd.append(f"--file-filter={label} | {pattern}")
        proc = subprocess.run(cmd, capture_output=True, text=True, check=False)
        if proc.returncode != 0:
            return ""
        return proc.stdout.strip()


class _ZenitySimpleDialog:
    def __init__(self, exe: str):
        self._exe = exe

    def askstring(self, title: str, prompt: str, parent=None) -> str | None:
        proc = subprocess.run(
            [self._exe, "--entry", f"--title={title}", f"--text={prompt}"],
            capture_output=True,
            text=True,
            check=False,
        )
        if proc.returncode != 0:
            return None
        return proc.stdout.rstrip("\r\n")


def run_dialog_with_backend(body) -> None:
    """Run a dialog callback using tkinter when available, else zenity on Linux."""
    try:
        import tkinter as tk
        from tkinter import filedialog, messagebox, simpledialog
    except ImportError:
        zenity = shutil.which("zenity")
        if not zenity:
            raise RuntimeError(
                "No GUI dialog backend found. Install tkinter (e.g. python-tk / tk) or zenity."
            )
        body(
            None,
            _ZenityMessageBox(zenity),
            _ZenityFileDialog(zenity),
            _ZenitySimpleDialog(zenity),
        )
        return

    root = tk.Tk()
    root.withdraw()
    try:
        body(root, messagebox, filedialog, simpledialog)
    finally:
        root.destroy()
