#!/usr/bin/env python3
"""桌面番茄钟 - Desktop Pomodoro Timer

A clean, feature-rich Pomodoro timer built with tkinter.
- 25 min work / 5 min short break / 15 min long break
- Visual countdown with progress ring
- Desktop notifications & sound alerts
- Session tracking
- Always-on-top support
- Customizable durations
"""

from __future__ import annotations

import math
import os
import sys
import time
from enum import Enum, auto
from pathlib import Path
from threading import Thread
from tkinter import Tk, Toplevel, Frame, Canvas, Label, Button, StringVar, IntVar, BooleanVar, DoubleVar
from tkinter import messagebox, font as tkfont
from tkinter import ttk
from typing import Callable

# ---- Platform helpers ----

IS_WINDOWS: bool = sys.platform == "win32"
IS_MAC: bool = sys.platform == "darwin"

if IS_WINDOWS:
    import winsound

    def play_sound() -> None:
        """Play a system notification sound on Windows."""
        winsound.MessageBeep(winsound.MB_ICONEXCLAMATION)
        # Also play a pleasant chime
        try:
            winsound.PlaySound("SystemExclamation", winsound.SND_ALIAS)
        except Exception:
            pass

elif IS_MAC:
    import subprocess

    def play_sound() -> None:
        subprocess.run(["afplay", "/System/Library/Sounds/Glass.aiff"], check=False)
else:
    def play_sound() -> None:
        # Linux — try paplay or aplay
        try:
            import subprocess
            subprocess.run(["paplay", "/usr/share/sounds/freedesktop/stereo/complete.oga"],
                           check=False, stderr=subprocess.DEVNULL)
        except Exception:
            pass


def show_notification(title: str, message: str) -> None:
    """Show a desktop notification using platform-native methods."""
    if IS_WINDOWS:
        try:
            from win10toast import ToastNotifier  # type: ignore
            ToastNotifier().show_toast(title, message, duration=5, threaded=True)
        except ImportError:
            pass
    elif IS_MAC:
        try:
            import subprocess
            script = f'display notification "{message}" with title "{title}"'
            subprocess.run(["osascript", "-e", script], check=False)
        except Exception:
            pass
    # On Linux, fall through to a simple messagebox or nothing


# ---- Constants ----

# Durations in seconds
WORK_DURATION: int = 25 * 60          # 25 minutes
SHORT_BREAK_DURATION: int = 5 * 60    # 5 minutes
LONG_BREAK_DURATION: int = 15 * 60    # 15 minutes
SESSIONS_BEFORE_LONG_BREAK: int = 4

# Colors
COLOR_BG: str = "#1a1a2e"
COLOR_BG_LIGHTER: str = "#16213e"
COLOR_BG_CARD: str = "#0f3460"
COLOR_WORK: str = "#e94560"           # Red for work
COLOR_BREAK: str = "#25d366"          # Green for break
COLOR_SHORT_BREAK: str = "#25d366"
COLOR_LONG_BREAK: str = "#4dabf7"     # Blue for long break
COLOR_TEXT: str = "#ffffff"
COLOR_TEXT_DIM: str = "#a0a0b0"
COLOR_ACCENT: str = "#e94560"
COLOR_PROGRESS_BG: str = "#2a2a4a"
COLOR_BUTTON_BG: str = "#16213e"
COLOR_BUTTON_HOVER: str = "#0f3460"
COLOR_BUTTON_ACTIVE: str = "#e94560"

# UI dimensions
WINDOW_WIDTH: int = 420
WINDOW_HEIGHT: int = 620
PROGRESS_RADIUS: int = 130
PROGRESS_WIDTH: int = 8


# ---- State Machine ----

class TimerMode(Enum):
    WORK = auto()
    SHORT_BREAK = auto()
    LONG_BREAK = auto()


class TimerState(Enum):
    IDLE = auto()
    RUNNING = auto()
    PAUSED = auto()


# ---- Main Application ----

class PomodoroApp:
    """Main Pomodoro timer application."""

    def __init__(self) -> None:
        self.root = Tk()
        self.root.title("番茄钟 — Pomodoro Timer")
        self.root.geometry(f"{WINDOW_WIDTH}x{WINDOW_HEIGHT}")
        self.root.resizable(False, False)
        self.root.configure(bg=COLOR_BG)

        # Try to set app icon (best-effort)
        try:
            icon_path = Path(__file__).parent / "icon.ico"
            if icon_path.exists():
                self.root.iconbitmap(str(icon_path))
        except Exception:
            pass

        # ---- State ----
        self._timer_mode: TimerMode = TimerMode.WORK
        self._timer_state: TimerState = TimerState.IDLE
        self._remaining_seconds: int = WORK_DURATION
        self._total_seconds: int = WORK_DURATION
        self._session_count: int = 0
        self._after_id: str | None = None
        self._work_duration: int = WORK_DURATION
        self._short_break_duration: int = SHORT_BREAK_DURATION
        self._long_break_duration: int = LONG_BREAK_DURATION
        self._sessions_before_long: int = SESSIONS_BEFORE_LONG_BREAK
        self._always_on_top: BooleanVar = BooleanVar(value=False)
        self._auto_start_breaks: BooleanVar = BooleanVar(value=True)
        self._auto_start_work: BooleanVar = BooleanVar(value=False)

        # ---- Build UI ----
        self._build_ui()

        # ---- Key bindings ----
        self.root.bind("<space>", lambda _: self.toggle_pause())
        self.root.bind("<Escape>", lambda _: self.reset_timer())

        # ---- Always-on-top binding ----
        self._always_on_top.trace_add("write", lambda *_: self._sync_always_on_top())

        # ---- Handle close ----
        self.root.protocol("WM_DELETE_WINDOW", self._on_close)

    # ---- UI Construction ----

    def _build_ui(self) -> None:
        """Build the complete user interface."""
        # Main container
        main_frame = Frame(self.root, bg=COLOR_BG)
        main_frame.pack(fill="both", expand=True, padx=20, pady=15)

        # --- Top bar: settings & always-on-top ---
        top_bar = Frame(main_frame, bg=COLOR_BG)
        top_bar.pack(fill="x", pady=(0, 5))

        # Always-on-top toggle
        pin_frame = Frame(top_bar, bg=COLOR_BG)
        pin_frame.pack(side="left")
        pin_btn = ttk.Checkbutton(
            pin_frame, text="📌 置顶", variable=self._always_on_top,
        )
        pin_btn.pack(side="left")

        # Settings button
        settings_btn = Button(
            top_bar, text="⚙ 设置",
            bg=COLOR_BG, fg=COLOR_TEXT_DIM, font=("Microsoft YaHei UI", 10),
            bd=0, activebackground=COLOR_BG, activeforeground=COLOR_TEXT,
            cursor="hand2", command=self._open_settings,
        )
        settings_btn.pack(side="right")

        # --- Mode indicator ---
        self._mode_label = Label(
            main_frame, text="🍅 专注工作",
            font=("Microsoft YaHei UI", 14, "bold"),
            bg=COLOR_BG, fg=COLOR_WORK,
        )
        self._mode_label.pack(pady=(15, 10))

        # --- Progress ring + timer display ---
        self._canvas = Canvas(
            main_frame, width=PROGRESS_RADIUS * 2 + 20,
            height=PROGRESS_RADIUS * 2 + 20,
            bg=COLOR_BG, highlightthickness=0,
        )
        self._canvas.pack()

        # Timer text (centered in the ring)
        self._timer_text = self._canvas.create_text(
            PROGRESS_RADIUS + 10, PROGRESS_RADIUS + 10,
            text=self._format_time(self._remaining_seconds),
            font=("Consolas", 40, "bold"),
            fill=COLOR_TEXT,
        )

        # Draw initial progress ring
        self._draw_progress_ring(1.0)

        # --- Session counter ---
        self._session_label = Label(
            main_frame,
            text=f"已完成: {self._session_count} 个番茄",
            font=("Microsoft YaHei UI", 11),
            bg=COLOR_BG, fg=COLOR_TEXT_DIM,
        )
        self._session_label.pack(pady=(15, 10))

        # --- Control buttons ---
        btn_frame = Frame(main_frame, bg=COLOR_BG)
        btn_frame.pack(pady=10)

        # Start/Pause button
        self._start_btn = Button(
            btn_frame, text="▶  开始",
            font=("Microsoft YaHei UI", 13, "bold"),
            bg=COLOR_WORK, fg=COLOR_TEXT,
            activebackground="#c0392b", activeforeground=COLOR_TEXT,
            bd=0, padx=30, pady=10, cursor="hand2",
            command=self.toggle_pause,
        )
        self._start_btn.pack(side="left", padx=(0, 8))

        # Reset button
        self._reset_btn = Button(
            btn_frame, text="↺  重置",
            font=("Microsoft YaHei UI", 13),
            bg=COLOR_BG_CARD, fg=COLOR_TEXT_DIM,
            activebackground=COLOR_PROGRESS_BG, activeforeground=COLOR_TEXT,
            bd=0, padx=20, pady=10, cursor="hand2",
            command=self.reset_timer,
        )
        self._reset_btn.pack(side="left", padx=(8, 0))

        # --- Skip button ---
        self._skip_btn = Button(
            main_frame, text="⏭  跳过",
            font=("Microsoft YaHei UI", 11),
            bg=COLOR_BG_LIGHTER, fg=COLOR_TEXT_DIM,
            activebackground=COLOR_PROGRESS_BG, activeforeground=COLOR_TEXT,
            bd=0, padx=25, pady=8, cursor="hand2",
            command=self.skip_session,
        )
        self._skip_btn.pack(pady=8)

        # --- Separator ---
        ttk.Separator(main_frame, orient="horizontal").pack(fill="x", pady=10)

        # --- Info section ---
        info_frame = Frame(main_frame, bg=COLOR_BG)
        info_frame.pack(fill="x", pady=5)

        info_items = [
            ("⏱ 工作时间", f"25 分钟"),
            ("☕ 短休息", f"5 分钟"),
            ("🌴 长休息", f"15 分钟"),
        ]
        for label_text, value_text in info_items:
            row = Frame(info_frame, bg=COLOR_BG)
            row.pack(fill="x", pady=2)
            Label(
                row, text=label_text,
                font=("Microsoft YaHei UI", 10),
                bg=COLOR_BG, fg=COLOR_TEXT_DIM,
            ).pack(side="left")
            Label(
                row, text=value_text,
                font=("Microsoft YaHei UI", 10, "bold"),
                bg=COLOR_BG, fg=COLOR_TEXT,
            ).pack(side="right")

        # --- Hotkey hints ---
        hint_frame = Frame(main_frame, bg=COLOR_BG)
        hint_frame.pack(fill="x", pady=(15, 0))
        Label(
            hint_frame,
            text="空格键 开始/暂停    Esc 重置",
            font=("Microsoft YaHei UI", 9),
            bg=COLOR_BG, fg=COLOR_TEXT_DIM,
        ).pack()

    def _draw_progress_ring(self, fraction: float) -> None:
        """Draw the circular progress indicator."""
        self._canvas.delete("progress")
        cx = PROGRESS_RADIUS + 10
        cy = PROGRESS_RADIUS + 10
        r = PROGRESS_RADIUS

        # Background ring
        self._canvas.create_oval(
            cx - r, cy - r, cx + r, cy + r,
            outline=COLOR_PROGRESS_BG, width=PROGRESS_WIDTH,
            tags="progress",
        )

        if fraction <= 0:
            return

        # Active progress arc
        angle = 360 * fraction
        # Canvas arcs go counterclockwise from 3 o'clock; -90 starts at 12 o'clock
        self._canvas.create_arc(
            cx - r, cy - r, cx + r, cy + r,
            start=90, extent=-angle,
            outline=self._current_color(),
            width=PROGRESS_WIDTH,
            style="arc",
            tags="progress",
        )

    def _current_color(self) -> str:
        """Get the accent color for the current mode."""
        if self._timer_mode == TimerMode.WORK:
            return COLOR_WORK
        elif self._timer_mode == TimerMode.LONG_BREAK:
            return COLOR_LONG_BREAK
        else:
            return COLOR_SHORT_BREAK

    def _format_time(self, seconds: int) -> str:
        """Format seconds as MM:SS."""
        m = seconds // 60
        s = seconds % 60
        return f"{m:02d}:{s:02d}"

    def _format_time_cn(self, seconds: int) -> str:
        """Format seconds as Chinese-friendly display."""
        m = seconds // 60
        s = seconds % 60
        if m > 0 and s > 0:
            return f"{m} 分 {s} 秒"
        elif m > 0:
            return f"{m} 分钟"
        else:
            return f"{s} 秒"

    # ---- Timer Logic ----

    def toggle_pause(self) -> None:
        """Start or pause the timer."""
        if self._timer_state == TimerState.RUNNING:
            self._pause()
        elif self._timer_state in (TimerState.IDLE, TimerState.PAUSED):
            self._start()

    def _start(self) -> None:
        """Start or resume the timer."""
        if self._timer_state == TimerState.IDLE:
            self._remaining_seconds = self._total_duration()
            self._total_seconds = self._remaining_seconds

        self._timer_state = TimerState.RUNNING
        self._update_ui()
        self._tick()

    def _pause(self) -> None:
        """Pause the timer."""
        self._timer_state = TimerState.PAUSED
        if self._after_id is not None:
            self.root.after_cancel(self._after_id)
            self._after_id = None
        self._update_ui()

    def reset_timer(self) -> None:
        """Reset the timer to its initial state."""
        if self._after_id is not None:
            self.root.after_cancel(self._after_id)
            self._after_id = None

        self._timer_state = TimerState.IDLE
        self._remaining_seconds = self._total_duration()
        self._total_seconds = self._remaining_seconds
        self._update_ui()

    def skip_session(self) -> None:
        """Skip the current work/break session."""
        if self._timer_state == TimerState.RUNNING:
            if self._after_id is not None:
                self.root.after_cancel(self._after_id)
                self._after_id = None

        self._timer_completed()

    def _tick(self) -> None:
        """Called every second to update the countdown."""
        if self._timer_state != TimerState.RUNNING:
            return

        if self._remaining_seconds > 0:
            self._remaining_seconds -= 1
            self._update_progress()
            self._canvas.itemconfig(
                self._timer_text,
                text=self._format_time(self._remaining_seconds),
            )
            self._after_id = self.root.after(1000, self._tick)
        else:
            self._timer_completed()

    def _timer_completed(self) -> None:
        """Handle timer completion."""
        self._timer_state = TimerState.IDLE
        if self._after_id is not None:
            self.root.after_cancel(self._after_id)
            self._after_id = None

        # Play sound
        try:
            Thread(target=play_sound, daemon=True).start()
        except Exception:
            pass

        # If work just finished, increment session count
        if self._timer_mode == TimerMode.WORK:
            self._session_count += 1
            self._session_label.config(text=f"已完成: {self._session_count} 个番茄")

        # Show notification
        if self._timer_mode == TimerMode.WORK:
            title = "🍅 番茄钟 — 工作完成！"
            msg = f"第 {self._session_count} 个番茄完成，休息一下吧！"
        else:
            title = "☕ 休息结束"
            msg = "休息时间结束，准备开始新的番茄！"

        try:
            Thread(target=lambda: show_notification(title, msg), daemon=True).start()
        except Exception:
            pass

        # Switch mode
        self._switch_to_next_mode()

        # Auto-start if enabled
        if self._timer_mode == TimerMode.WORK and self._auto_start_work.get():
            self._remaining_seconds = self._total_duration()
            self._total_seconds = self._remaining_seconds
            self._timer_state = TimerState.RUNNING
            self._update_ui()
            self._tick()
        elif self._timer_mode != TimerMode.WORK and self._auto_start_breaks.get():
            self._remaining_seconds = self._total_duration()
            self._total_seconds = self._remaining_seconds
            self._timer_state = TimerState.RUNNING
            self._update_ui()
            self._tick()
        else:
            self._remaining_seconds = self._total_duration()
            self._total_seconds = self._remaining_seconds
            self._update_ui()

            # Flash the window to get attention
            try:
                self.root.lift()
                self.root.attributes("-topmost", True)
                self.root.after(500, lambda: self.root.attributes(
                    "-topmost", self._always_on_top.get()))
            except Exception:
                pass

    def _switch_to_next_mode(self) -> None:
        """Switch to the next timer mode."""
        if self._timer_mode == TimerMode.WORK:
            # After work, determine break type
            if self._session_count > 0 and self._session_count % self._sessions_before_long == 0:
                self._timer_mode = TimerMode.LONG_BREAK
            else:
                self._timer_mode = TimerMode.SHORT_BREAK
        else:
            # After break, go back to work
            self._timer_mode = TimerMode.WORK

    def _total_duration(self) -> int:
        """Get the total duration for the current mode."""
        if self._timer_mode == TimerMode.WORK:
            return self._work_duration
        elif self._timer_mode == TimerMode.LONG_BREAK:
            return self._long_break_duration
        else:
            return self._short_break_duration

    def _update_progress(self) -> None:
        """Update the progress ring and timer text."""
        fraction = self._remaining_seconds / self._total_seconds if self._total_seconds > 0 else 0
        self._draw_progress_ring(fraction)

    def _update_ui(self) -> None:
        """Update all UI elements to reflect current state."""
        # Update progress ring
        fraction = self._remaining_seconds / self._total_seconds if self._total_seconds > 0 else 0
        self._draw_progress_ring(fraction)

        # Update timer text
        self._canvas.itemconfig(self._timer_text, text=self._format_time(self._remaining_seconds))

        # Update mode label
        color = self._current_color()
        if self._timer_mode == TimerMode.WORK:
            self._mode_label.config(text="🍅 专注工作", fg=color)
            rem = self._format_time_cn(self._remaining_seconds)
        elif self._timer_mode == TimerMode.LONG_BREAK:
            self._mode_label.config(text="🌴 长休息", fg=color)
        else:
            self._mode_label.config(text="☕ 短休息", fg=color)

        # Update start button
        if self._timer_state == TimerState.RUNNING:
            self._start_btn.config(text="⏸  暂停", bg="#c0392b")
        elif self._timer_state == TimerState.PAUSED:
            self._start_btn.config(text="▶  继续", bg=color)
        else:
            self._start_btn.config(text="▶  开始", bg=color)

    def _sync_always_on_top(self) -> None:
        """Sync the always-on-top window attribute."""
        self.root.attributes("-topmost", self._always_on_top.get())

    # ---- Settings ----

    def _open_settings(self) -> None:
        """Open the settings dialog."""
        dialog = Toplevel(self.root)
        dialog.title("设置 — Settings")
        dialog.geometry("380x420")
        dialog.resizable(False, False)
        dialog.configure(bg=COLOR_BG_LIGHTER)
        dialog.transient(self.root)
        dialog.grab_set()

        # Center the dialog
        dialog.update_idletasks()
        x = self.root.winfo_x() + (self.root.winfo_width() - dialog.winfo_width()) // 2
        y = self.root.winfo_y() + (self.root.winfo_height() - dialog.winfo_height()) // 2
        dialog.geometry(f"+{x}+{y}")

        title_label = Label(
            dialog, text="⏱ 计时设置",
            font=("Microsoft YaHei UI", 16, "bold"),
            bg=COLOR_BG_LIGHTER, fg=COLOR_TEXT,
        )
        title_label.pack(pady=(20, 15))

        # Work duration
        self._add_setting_row(dialog, "工作时间 (分钟)", self._work_duration // 60,
                              lambda v: setattr(self, "_work_duration", int(v) * 60))

        # Short break duration
        self._add_setting_row(dialog, "短休息 (分钟)", self._short_break_duration // 60,
                              lambda v: setattr(self, "_short_break_duration", int(v) * 60))

        # Long break duration
        self._add_setting_row(dialog, "长休息 (分钟)", self._long_break_duration // 60,
                              lambda v: setattr(self, "_long_break_duration", int(v) * 60))

        # Sessions before long break
        self._add_setting_row(dialog, "长休息间隔 (次)", self._sessions_before_long,
                              lambda v: setattr(self, "_sessions_before_long", int(v)),
                              is_int=True, min_val=1, max_val=10)

        # Separator
        ttk.Separator(dialog, orient="horizontal").pack(fill="x", padx=30, pady=15)

        # Auto-start options
        auto_frame = Frame(dialog, bg=COLOR_BG_LIGHTER)
        auto_frame.pack(fill="x", padx=30, pady=5)

        Label(
            auto_frame, text="🤖 自动开始",
            font=("Microsoft YaHei UI", 12, "bold"),
            bg=COLOR_BG_LIGHTER, fg=COLOR_TEXT,
        ).pack(anchor="w", pady=(0, 8))

        ttk.Checkbutton(
            auto_frame, text="休息结束后自动开始工作",
            variable=self._auto_start_work,
        ).pack(anchor="w", pady=2)

        ttk.Checkbutton(
            auto_frame, text="工作结束后自动开始休息",
            variable=self._auto_start_breaks,
        ).pack(anchor="w", pady=2)

        # Close button
        close_btn = Button(
            dialog, text="关闭",
            font=("Microsoft YaHei UI", 11),
            bg=COLOR_WORK, fg=COLOR_TEXT,
            activebackground="#c0392b", activeforeground=COLOR_TEXT,
            bd=0, padx=30, pady=8, cursor="hand2",
            command=dialog.destroy,
        )
        close_btn.pack(pady=(15, 20))

    def _add_setting_row(
        self, parent: Frame, label_text: str, initial_value: int,
        callback: Callable[[int], None],
        is_int: bool = False, min_val: int = 1, max_val: int = 120,
    ) -> None:
        """Add a settings row with +/- buttons."""
        row = Frame(parent, bg=COLOR_BG_LIGHTER)
        row.pack(fill="x", padx=30, pady=5)

        Label(
            row, text=label_text,
            font=("Microsoft YaHei UI", 11),
            bg=COLOR_BG_LIGHTER, fg=COLOR_TEXT_DIM,
        ).pack(side="left")

        btn_frame = Frame(row, bg=COLOR_BG_LIGHTER)
        btn_frame.pack(side="right")

        value_var = IntVar(value=initial_value)

        def _decr() -> None:
            if value_var.get() > min_val:
                value_var.set(value_var.get() - 1)
                callback(value_var.get())

        def _incr() -> None:
            if value_var.get() < max_val:
                value_var.set(value_var.get() + 1)
                callback(value_var.get())

        btn_style = {
            "font": ("Microsoft YaHei UI", 12, "bold"),
            "bg": COLOR_BG_CARD, "fg": COLOR_TEXT,
            "activebackground": COLOR_WORK, "activeforeground": COLOR_TEXT,
            "bd": 0, "padx": 10, "pady": 2, "cursor": "hand2",
        }

        minus_btn = Button(btn_frame, text="−", command=_decr, **btn_style)
        minus_btn.pack(side="left")

        value_label = Label(
            btn_frame, textvariable=value_var,
            font=("Consolas", 13, "bold"),
            bg=COLOR_BG_LIGHTER, fg=COLOR_TEXT,
            width=4,
        )
        value_label.pack(side="left", padx=10)

        plus_btn = Button(btn_frame, text="+", command=_incr, **btn_style)
        plus_btn.pack(side="left")

    # ---- Lifecycle ----

    def _on_close(self) -> None:
        """Handle window close."""
        if self._timer_state == TimerState.RUNNING:
            confirm = messagebox.askyesno(
                "确认退出", "计时器正在运行中，确定要退出吗？",
                parent=self.root,
            )
            if not confirm:
                return
        if self._after_id is not None:
            self.root.after_cancel(self._after_id)
        self.root.destroy()

    def run(self) -> None:
        """Start the application main loop."""
        self.root.mainloop()


# ---- Entry Point ----

def main() -> None:
    app = PomodoroApp()
    app.run()


if __name__ == "__main__":
    main()
