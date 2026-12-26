"""Promo recording (./Baslat.sh --tanitim): the primary monitor with the
system sound through ffmpeg, and ElFare's own camera preview (with the hand
skeleton and the wheel) as a second video. tanitim/Kurgu.sh joins them.

The camera stays with ElFare, so no second program needs it. Both files carry
wall-clock times to line them up later.
"""
import json
import os
from pathlib import Path
import re
import subprocess
import time

import cairo
import numpy as np

FPS = 30
SIZE = (640, 480)


def monitors():
    """[(width, height, x, y)] of every monitor, primary first."""
    try:
        out = subprocess.run(["xrandr", "--listmonitors"], capture_output=True, text=True,
                             timeout=3).stdout
        found = re.findall(r"\s\+(\*?)\S*\s+(\d+)/\d+x(\d+)/\d+\+(\d+)\+(\d+)", out)
        found.sort(key=lambda f: not f[0])
        return [tuple(int(v) for v in f[1:]) for f in found]
    except (OSError, subprocess.SubprocessError):
        return []


def desktop():
    """(width, height) of the whole X screen, every monitor included."""
    try:
        out = subprocess.run(["xdpyinfo"], capture_output=True, text=True, timeout=3).stdout
        w, h = re.search(r"dimensions:\s+(\d+)x(\d+)", out).groups()
        return int(w), int(h)
    except (OSError, subprocess.SubprocessError, AttributeError):
        w, h, x, y = primary_monitor()
        return x + w, y + h


def primary_monitor():
    """(width, height, x, y) of the primary monitor, else the whole screen."""
    try:
        out = subprocess.run(["xrandr", "--listmonitors"], capture_output=True, text=True,
                             timeout=3).stdout
        found = re.findall(r"\s\+(\*?)\S*\s+(\d+)/\d+x(\d+)/\d+\+(\d+)\+(\d+)", out)
        if found:
            star = [f for f in found if f[0]] or found
            return tuple(int(v) for v in star[0][1:])
        out = subprocess.run(["xdpyinfo"], capture_output=True, text=True, timeout=3).stdout
        w, h = re.search(r"dimensions:\s+(\d+)x(\d+)", out).groups()
        return int(w), int(h), 0, 0
    except (OSError, subprocess.SubprocessError, AttributeError):
        return 1920, 1080, 0, 0


def sound_monitor():
    try:
        sink = subprocess.run(["pactl", "get-default-sink"], capture_output=True, text=True,
                              timeout=3).stdout.strip()
        return sink + ".monitor" if sink else "default"
    except (OSError, subprocess.SubprocessError):
        return "default"


class Recorder:
    def __init__(self, root):
        self.folder = Path(root) / "tanitim" / time.strftime("kayit-%Y%m%d-%H%M%S")
        self.folder.mkdir(parents=True, exist_ok=True)
        # The whole desktop: the game may be on any monitor. kurgu.py crops one.
        w, h = desktop()
        x = y = 0
        w, h = w - w % 2, h - h % 2
        self.monitors = monitors() or [(w, h, 0, 0)]
        display = os.environ.get("DISPLAY", ":0")
        # -copyts keeps x11grab's and PulseAudio's wall-clock time stamps.
        command = ["ffmpeg", "-hide_banner", "-loglevel", "error", "-y",
                   "-thread_queue_size", "1024", "-f", "x11grab", "-framerate", str(FPS),
                   "-video_size", f"{w}x{h}", "-draw_mouse", "1", "-i", f"{display}+{x},{y}",
                   "-thread_queue_size", "1024", "-f", "pulse", "-i", sound_monitor(),
                   "-copyts", "-c:v", "libx264", "-preset", "ultrafast", "-crf", "18",
                   "-pix_fmt", "yuv420p", "-c:a", "aac", "-b:a", "192k",
                   str(self.folder / "ekran.mkv")]
        self.screen = subprocess.Popen(command, stdin=subprocess.PIPE)
        self.writer = None
        self.camera_at = None
        self.count = 0
        print(f"Tanıtım kaydı: {self.folder}", flush=True)

    def frame(self, preview):
        """Render the preview as ElFare shows it and keep 30 fps by the clock."""
        import cv2
        now = time.time()
        if self.writer is None:
            self.writer = cv2.VideoWriter(str(self.folder / "kamera.mp4"),
                                          cv2.VideoWriter_fourcc(*"mp4v"), FPS, SIZE)
            self.camera_at = now
        w, h = SIZE
        surface = cairo.ImageSurface(cairo.FORMAT_RGB24, w, h)
        preview.paint(cairo.Context(surface), w, h, corners=0, clean=True)
        surface.flush()
        image = np.ndarray((h, surface.get_stride()//4, 4), np.uint8, surface.get_data())
        image = np.ascontiguousarray(image[:, :w, :3])
        due = int((now - self.camera_at) * FPS) + 1
        while self.count < due:
            self.writer.write(image)
            self.count += 1

    def close(self):
        if self.writer is not None:
            self.writer.release()
        try:
            self.screen.stdin.write(b"q")
            self.screen.stdin.flush()
            self.screen.wait(timeout=8)
        except (OSError, subprocess.TimeoutExpired):
            self.screen.terminate()
        (self.folder / "zaman.json").write_text(json.dumps(dict(kamera=self.camera_at, ekranlar=self.monitors)))
        print(f"Tanıtım kaydı bitti: {self.folder}", flush=True)
