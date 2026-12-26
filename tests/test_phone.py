"""Phone camera link: pairing, pedal requests, stream recovery and decoding."""
import json
from pathlib import Path
import queue
import socket
import statistics
import subprocess
from tempfile import TemporaryDirectory
import threading
import time
import unittest

import numpy as np

import phone

ID = "0123456789abcdef"


def encoded(frames=30, size="640x480"):
    """Access units of a baseline H.264 test picture, one slice per frame."""
    data = subprocess.run(
        ["ffmpeg", "-hide_banner", "-loglevel", "error", "-f", "lavfi",
         "-i", f"testsrc2=size={size}:rate=30", "-frames:v", str(frames),
         "-c:v", "libx264", "-profile:v", "baseline", "-tune", "zerolatency",
         "-x264-params", "threads=1:sliced-threads=0", "-bf", "0", "-g", "30",
         "-f", "h264", "pipe:1"], check=True, capture_output=True).stdout
    starts = []
    i = data.find(b"\0\0\1")
    while i >= 0:
        starts.append(i - 1 if i > 0 and data[i-1] == 0 else i)
        i = data.find(b"\0\0\1", i + 3)
    nals = [data[a:b] for a, b in zip(starts, starts[1:] + [len(data)])]
    config, units, unit = b"", [], b""
    for nal in nals:
        kind = nal[nal.index(b"\0\0\1") + 3] & 0x1f
        if kind in (7, 8) and not units and not unit:
            config += nal
            continue
        unit += nal
        if kind in (1, 5):
            units.append((unit, kind == 5))
            unit = b""
    return config, units


class FakePhone:
    def __init__(self, port, ident=ID, model="Test Telefon"):
        self.sock = socket.create_connection(("127.0.0.1", port), timeout=5)
        self.sock.sendall(f"ELFARE-KAMERA 1 {ident} {model}\n".encode())
        self.file = self.sock.makefile("rb")

    def reply(self):
        return self.file.readline().decode().strip()

    def send(self, kind, payload, key=False, rotation=0, width=640, height=480, pts=0):
        self.sock.sendall(phone.HEADER.pack(kind, int(key), rotation, width, height, pts, len(payload))
                          + payload)

    def close(self):
        self.file.close()
        self.sock.close()


class Parts(unittest.TestCase):
    def test_parse_hello(self):
        hello = phone.parse_hello(f"ELFARE-KAMERA 1 {ID} samsung SM-A546B\n".encode())
        self.assertEqual(hello, phone.Hello(1, ID, "samsung SM-A546B"))
        self.assertIsNone(phone.parse_hello(f"HELLO 1 {ID} x\n".encode()))
        self.assertIsNone(phone.parse_hello(f"ELFARE-KAMERA 2 {ID} x\n".encode()))
        self.assertIsNone(phone.parse_hello(b"ELFARE-KAMERA 1 not-hex x\n"))
        self.assertIsNone(phone.parse_hello(b"\xff\xfe\n"))

    def test_allowed(self):
        for address in ("192.168.1.5", "10.0.0.2", "172.16.4.1", "127.0.0.1", "169.254.1.1", "::ffff:192.168.0.7"):
            self.assertTrue(phone.allowed(address), address)
        for address in ("8.8.8.8", "1.1.1.1", "nonsense"):
            self.assertFalse(phone.allowed(address), address)

    def test_rotate(self):
        image = np.arange(6, dtype=np.uint8).reshape(2, 3)
        self.assertTrue(np.array_equal(phone.rotate(image, 0), image))
        self.assertTrue(np.array_equal(phone.rotate(image, 90), np.rot90(image, -1)))
        self.assertTrue(np.array_equal(phone.rotate(image, 180), np.rot90(image, 2)))
        self.assertTrue(np.array_equal(phone.rotate(image, 270), np.rot90(image, 1)))


class Decoding(unittest.TestCase):
    def lag(self, decoder):
        """Frames still inside the decoder after each feed, and the median time to come out."""
        config, units = encoded()
        frames = queue.Queue()

        def read():
            while (frame := decoder.read()) is not None:
                frames.put((frame, time.monotonic()))

        threading.Thread(target=read, daemon=True).start()
        try:
            behind, delays = [], []
            decoder.feed(config, frame=False)
            for fed, (unit, _) in enumerate(units, 1):
                sent = time.monotonic()
                decoder.feed(unit)
                time.sleep(.04)
                while not frames.empty():
                    frame, at = frames.get()
                    self.assertEqual(frame.shape, (480, 640, 3))
                    delays.append(at - sent)
                behind.append(fed - len(delays))
            return max(behind), statistics.median(delays)
        finally:
            decoder.close()

    @unittest.skipUnless(phone.GstDecoder.available(), "GStreamer yok")
    def test_gstreamer_gives_each_frame_before_the_next_goes_in(self):
        behind, delay = self.lag(phone.GstDecoder())
        self.assertEqual(behind, 0)
        self.assertLess(delay, .03)

    def test_ffmpeg_fallback_keeps_at_most_one_frame(self):
        behind, _ = self.lag(phone.FfmpegDecoder(640, 480))
        self.assertLessEqual(behind, 1)

    def test_best_decoder_is_chosen(self):
        decoder = phone.Decoder(640, 480)
        try:
            expected = phone.GstDecoder if phone.GstDecoder.available() else phone.FfmpegDecoder
            self.assertIsInstance(decoder, expected)
        finally:
            decoder.close()


class Link(unittest.TestCase):
    def setUp(self):
        self.folder = TemporaryDirectory()
        self.settings = Path(self.folder.name) / "telefon.json"
        self.link = phone.PhoneLink(port=0, settings=self.settings)
        self.link.start()
        self.assertTrue(self.link.ready.wait(3))

    def tearDown(self):
        self.link.stop()
        self.link.join(3)
        self.folder.cleanup()

    def wait_for(self, check, timeout=3.):
        end = time.monotonic() + timeout
        while time.monotonic() < end:
            if check():
                return True
            time.sleep(.01)
        return False

    def stream(self, fake, rotation=0, frames=10):
        config, units = encoded(frames)
        fake.send(phone.CONFIG, config, rotation=rotation)
        for unit, key in units:
            fake.send(phone.FRAME, unit, key=key, rotation=rotation)

    def test_discovery_reply(self):
        with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as udp:
            udp.settimeout(2)
            udp.sendto(b"ELFARE?", ("127.0.0.1", self.link.port))
            reply, _ = udp.recvfrom(256)
        self.assertTrue(reply.decode().startswith(f"ELFARE {self.link.port} "))

    def test_unknown_phone_waits_for_the_users_ok(self):
        fake = FakePhone(self.link.port)
        try:
            self.assertEqual(fake.reply(), "BEKLE")
            self.assertTrue(self.wait_for(lambda: self.link.state == "pending"))
            self.assertEqual(self.link.pending.model, "Test Telefon")
            self.assertIsNone(self.link.latest())
            self.link.allow()
            self.assertEqual(fake.reply(), "OK")
            self.stream(fake)
            frame = self.link.wait(0, 3.)
            self.assertIsNotNone(frame)
            self.assertEqual(frame[0].shape, (480, 640, 3))
            self.assertEqual(self.link.state, "connected")
            self.assertEqual(self.link.model, "Test Telefon")
        finally:
            fake.close()
        saved = json.loads(self.settings.read_text())
        self.assertEqual(saved["trusted"], [{"id": ID, "model": "Test Telefon"}])
        again = FakePhone(self.link.port)
        try:
            self.assertEqual(again.reply(), "OK")
        finally:
            again.close()

    def test_denied_phone_is_refused(self):
        fake = FakePhone(self.link.port)
        try:
            self.assertEqual(fake.reply(), "BEKLE")
            self.assertTrue(self.wait_for(lambda: self.link.state == "pending"))
            self.link.deny()
            self.assertEqual(fake.reply(), "RED")
        finally:
            fake.close()
        self.assertTrue(self.wait_for(lambda: self.link.state == "waiting"))
        self.assertIsNone(self.link.pending)

    def test_rotation_from_the_header(self):
        self.settings.write_text(json.dumps({"trusted": [{"id": ID, "model": "x"}]}))
        fake = FakePhone(self.link.port)
        try:
            self.assertEqual(fake.reply(), "OK")
            self.stream(fake, rotation=90)
            frame = self.link.wait(0, 3.)
            self.assertEqual(frame[0].shape, (640, 480, 3))
        finally:
            fake.close()

    def test_jpeg_frames_each_come_out_at_once(self):
        import cv2
        import numpy as np
        self.settings.write_text(json.dumps({"trusted": [{"id": ID, "model": "x"}]}))
        fake = FakePhone(self.link.port)
        try:
            self.assertEqual(fake.reply(), "OK")
            picture = np.zeros((480, 640, 3), np.uint8)
            picture[:, 320:] = (0, 0, 255)
            for n in range(1, 4):
                ok, jpeg = cv2.imencode(".jpg", picture, [cv2.IMWRITE_JPEG_QUALITY, 70])
                fake.send(phone.JPEG, jpeg.tobytes(), key=True, rotation=90)
                frame = self.link.wait(n-1, 2.)
                self.assertIsNotNone(frame)
                self.assertEqual(frame[2], n)
            image = frame[0]
            self.assertEqual(image.shape, (640, 480, 3))
            # Turned a quarter clockwise: the red right half is now the bottom half.
            self.assertGreater(image[600, 240, 2], 200)
            self.assertLess(image[40, 240, 2], 50)
        finally:
            fake.close()

    def test_pedal_requests_start_after_approval_and_follow_the_role(self):
        import cv2
        self.link.set_pedal(True)
        fake = FakePhone(self.link.port)
        self.addCleanup(fake.close)
        self.assertEqual(fake.reply(), "BEKLE")
        self.link.allow()
        self.assertEqual(fake.reply(), "OK")
        self.assertEqual(fake.file.read(1), b"P")
        for n in range(1, 6):
            picture = np.full((120, 160, 3), n * 30, np.uint8)
            fake.send(phone.JPEG, cv2.imencode(".jpg", picture)[1].tobytes(), width=160, height=120)
            self.assertEqual(fake.file.read(1), b"P")
            image, _, seq = self.link.wait(n-1, 1.)
            self.assertEqual(seq, n)
            self.assertEqual(image.shape, picture.shape)
            self.assertEqual(image[0, 0, 0], n * 30)
        self.link.set_pedal(False)
        self.assertEqual(fake.file.read(1), b"M")
        self.link.set_pedal(True)
        self.assertEqual(fake.file.read(1), b"P")

    def test_late_pedal_reply_is_not_replayed_after_a_stall(self):
        import cv2
        self.settings.write_text(json.dumps({"trusted": [{"id": ID}]}))
        self.link.set_pedal(True)
        fake = FakePhone(self.link.port)
        self.addCleanup(fake.close)
        self.assertEqual(fake.reply(), "OK")

        def respond(value):
            self.assertEqual(fake.file.read(1), b"P")
            picture = np.full((120, 160, 3), value, np.uint8)
            fake.send(phone.JPEG, cv2.imencode(".jpg", picture)[1].tobytes(), width=160, height=120)

        respond(30)
        self.assertIsNotNone(self.link.wait(0, 1.))
        self.assertTrue(self.wait_for(lambda: self.link.latest() is None, timeout=1.))
        self.assertEqual(self.link.fps, 0.)
        respond(180)  # Old gas press held up in TCP.
        respond(60)   # Current pedal position.
        image, _, seq = self.link.wait(1, 1.)
        self.assertEqual(seq, 2)
        self.assertEqual(image[0, 0, 0], 60)

    def test_silent_udp_session_is_closed_and_can_reconnect(self):
        import cv2
        self.settings.write_text(json.dumps({"trusted": [{"id": ID}]}))
        self.link.set_pedal(True)
        fake = FakePhone(self.link.port)
        self.addCleanup(fake.close)
        self.assertEqual(fake.reply(), "OK")
        self.assertEqual(fake.file.read(1), b"P")  # Old APK ignores the command.
        jpeg = cv2.imencode(".jpg", np.zeros((120, 160, 3), np.uint8))[1].tobytes()
        with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as udp:
            udp.sendto(phone.PIECE.pack(phone.PIECE_MAGIC, 1, 0, 1, 0, 160, 120) + jpeg,
                       ("127.0.0.1", self.link.port))
            self.assertIsNotNone(self.link.wait(0, 1.))
        self.assertEqual(fake.file.read(1), b"")
        self.assertTrue(self.wait_for(lambda: self.link.state == "waiting"))
        self.assertIsNone(self.link.latest())
        again = FakePhone(self.link.port)
        self.addCleanup(again.close)
        self.assertEqual(again.reply(), "OK")
        self.assertEqual(again.file.read(1), b"P")
        again.send(phone.JPEG, jpeg, width=160, height=120)
        self.assertEqual(self.link.wait(1, 1.)[2], 2)

    def test_udp_pictures_are_acknowledged_and_shown(self):
        import cv2
        import numpy as np
        self.settings.write_text(json.dumps({"trusted": [{"id": ID, "model": "x"}]}))
        fake = FakePhone(self.link.port)
        udp = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
        udp.settimeout(2)
        try:
            self.assertEqual(fake.reply(), "OK")
            self.assertTrue(self.wait_for(lambda: self.link.state == "connected"))
            picture = np.random.default_rng(1).integers(0, 255, (480, 640, 3), np.uint8)
            ok, jpeg = cv2.imencode(".jpg", picture, [cv2.IMWRITE_JPEG_QUALITY, 70])
            data = jpeg.tobytes()
            pieces = [data[i:i+phone.PIECE_DATA] for i in range(0, len(data), phone.PIECE_DATA)]
            self.assertGreater(len(pieces), 3)
            for frame in (1, 2):
                # Out of order, and the first picture loses a piece: it is never shown.
                for index in reversed(range(len(pieces))):
                    if frame == 1 and index == 1:
                        continue
                    udp.sendto(phone.PIECE.pack(phone.PIECE_MAGIC, frame, index, len(pieces), 90, 640, 480)
                               + pieces[index], ("127.0.0.1", self.link.port))
            ack, _ = udp.recvfrom(64)
            self.assertEqual(ack, phone.ACK.pack(phone.ACK_MAGIC, 2))
            udp.sendto(b"EFS1kamera_resim=12 yeniden_acma=0", ("127.0.0.1", self.link.port))
            self.assertTrue(self.wait_for(lambda: self.link.report.startswith("kamera_resim=12")))
            shown = self.link.wait(0, 2.)
            self.assertEqual(shown[2], 1)
            self.assertEqual(shown[0].shape, (640, 480, 3))
        finally:
            udp.close()
            fake.close()

    def test_disconnect_returns_to_waiting(self):
        self.settings.write_text(json.dumps({"trusted": [{"id": ID, "model": "x"}]}))
        fake = FakePhone(self.link.port)
        self.assertEqual(fake.reply(), "OK")
        self.stream(fake, frames=3)
        self.assertIsNotNone(self.link.wait(0, 3.))
        fake.close()
        self.assertTrue(self.wait_for(lambda: self.link.state == "waiting"))


if __name__ == "__main__":
    unittest.main()
