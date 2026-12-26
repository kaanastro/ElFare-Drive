"""Phone camera over Wi-Fi: small on-demand pedal pictures or a full camera stream.

The app (android/) asks for ElFare with a UDP broadcast, connects over TCP and
says hello. A phone the user has not allowed yet waits for "İzin ver"; nothing
from it is decoded before. GStreamer's H.264 decoder gives each frame out as
soon as it has arrived; without it an ffmpeg process does, one frame late.

Protocol v1, numbers big-endian (see android/src/local/elfare/kamera/Link.java):
    phone -> PC   "ELFARE-KAMERA 1 <id> <model>\\n"
    PC -> phone   "OK\\n", "BEKLE\\n" (the user is asked first) or "RED\\n"
    phone -> PC   UDP PIECE + up to 1200 bytes of a JPEG, PC -> phone UDP ACK when a
                  picture is whole; only from the connected phone's address. Or over TCP:
    phone -> PC   HEADER + payload: type 1 H.264 config, 2 H.264 frame (Annex-B) or
                  3 JPEG picture; flags (bit0 key
                  frame), rotation (clockwise degrees to upright), width, height,
                  pts in microseconds, payload length
    PC -> phone   b"P" asks for one small pedal JPEG over TCP, b"M" resumes the
                  full camera. Older apps ignore these and continue over UDP.
                  b"K" asks for a key frame on legacy H.264 streams.
"""
from collections import deque
from dataclasses import dataclass
import ipaddress
import json
import os
from pathlib import Path
import select
import socket
import struct
import subprocess
import sys
import threading
import time

import numpy as np

PORT = 47800
HEADER = struct.Struct(">BBHHHqI")
CONFIG, FRAME = 1, 2
JPEG = 3        # one whole picture: for phones whose video encoder stalls
# Pictures over UDP: a lost piece loses one picture, never stalls the stream the way
# TCP's growing retry timer did (15-20 s on a phone whose Wi-Fi drops packets).
PIECE = struct.Struct(">4sIHHHHH")    # magic, picture number, index, count, rotation, w, h
PIECE_MAGIC, PIECE_DATA = b"EFP1", 1200
ACK = struct.Struct(">4sI")            # the whole picture arrived: the phone sends the next
ACK_MAGIC = b"EFA1"
NACK = struct.Struct(">4sIH")          # + that many >H piece indexes still missing
NACK_MAGIC = b"EFN1"
NACK_AFTER = .02                       # quiet this long after a piece: ask for the rest
NACK_TRIES = 6
# Access unit delimiter after each frame: the h264 parser then knows the frame
# is complete and does not wait for the next one.
AUD = b"\0\0\0\1\x09\xf0"
MAGIC = "ELFARE-KAMERA"
MAX_PAYLOAD = 4 << 20
ASK_TIMEOUT = 120.
FIRST_FRAME_TIMEOUT = 6.   # allow time for Android to open the camera
STREAM_TIMEOUT = 1.25      # replace a silent connection even if TCP still looks open
STALE_AFTER = .25          # a frozen picture must not look live


@dataclass(frozen=True)
class Hello:
    version: int
    id: str
    model: str


def parse_hello(line):
    try:
        parts = line.decode("utf-8").strip().split(" ", 3)
    except UnicodeDecodeError:
        return None
    if len(parts) < 3 or parts[0] != MAGIC or parts[1] != "1":
        return None
    ident = parts[2].lower()
    if not 8 <= len(ident) <= 32 or any(c not in "0123456789abcdef" for c in ident):
        return None
    model = " ".join(parts[3].split())[:60] if len(parts) > 3 else ""
    return Hello(1, ident, model or "Telefon")


def allowed(address):
    """Only devices on the local network may talk to ElFare."""
    try:
        ip = ipaddress.ip_address(address)
    except ValueError:
        return False
    if isinstance(ip, ipaddress.IPv6Address) and ip.ipv4_mapped:
        ip = ip.ipv4_mapped
    return ip.is_private or ip.is_link_local or ip.is_loopback


def rotate(image, degrees):
    """Turn image clockwise by a multiple of 90 degrees."""
    return np.ascontiguousarray(np.rot90(image, -(degrees//90) % 4)) if degrees % 360 else image


def settings_file():
    return Path(os.environ.get("XDG_CONFIG_HOME", Path.home()/".config")) / "elfare" / "telefon.json"


def load_settings(file=None):
    try:
        saved = json.loads((file or settings_file()).read_text())
        return saved if isinstance(saved, dict) else {}
    except (OSError, ValueError):
        return {}


_saving = threading.Lock()


def save_settings(changes, file=None):
    """Merge changes into the settings file; other keys stay. The window and
    the link thread both write it, one at a time."""
    file = file or settings_file()
    with _saving:
        data = load_settings(file)
        data.update(changes)
        file.parent.mkdir(parents=True, exist_ok=True)
        tmp = file.with_suffix(".tmp")
        tmp.write_text(json.dumps(data, ensure_ascii=False))
        tmp.replace(file)


def local_address():
    """This computer's address on the local network, as the phone sees it."""
    with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as probe:
        try:
            probe.connect(("192.168.0.1", 9))     # no packet is sent
            return probe.getsockname()[0]
        except OSError:
            return ""


def _gst():
    import gi
    gi.require_version("Gst", "1.0")
    from gi.repository import Gst
    Gst.init(None)
    return Gst


class GstDecoder:
    """H.264 Annex-B in, BGR frames out, through GStreamer: each frame comes out
    as soon as it is in, with no frame held back."""

    PIPELINE = ("appsrc name=src is-live=true format=time do-timestamp=true "
                "caps=video/x-h264,stream-format=byte-stream,alignment=au ! "
                "h264parse ! avdec_h264 max-threads=1 ! videoconvert ! video/x-raw,format=BGR ! "
                "appsink name=sink sync=false max-buffers=2 drop=true")
    ELEMENTS = ("appsrc", "h264parse", "avdec_h264", "videoconvert", "appsink")

    @classmethod
    def available(cls):
        try:
            Gst = _gst()
        except (ImportError, ValueError):
            return False
        return all(Gst.ElementFactory.find(name) for name in cls.ELEMENTS)

    def __init__(self):
        self.Gst = Gst = _gst()
        self.pipeline = Gst.parse_launch(self.PIPELINE)
        self.src = self.pipeline.get_by_name("src")
        self.sink = self.pipeline.get_by_name("sink")
        self.config = b""
        self.closed = False
        self.pipeline.set_state(Gst.State.PLAYING)

    def feed(self, payload, frame=True):
        # Each buffer must be one whole access unit, so SPS and PPS go in with the next frame.
        if not frame:
            self.config = payload
            return
        data, self.config = self.config + payload, b""
        self.src.emit("push-buffer", self.Gst.Buffer.new_wrapped(data))

    def read(self):
        """The next decoded frame; None once the decoder has ended."""
        Gst = self.Gst
        while not self.closed:
            sample = self.sink.emit("try-pull-sample", Gst.SECOND // 2)
            if sample is None:
                if self.closed or self.sink.get_property("eos") or \
                        self.pipeline.get_bus().pop_filtered(Gst.MessageType.ERROR):
                    return None
                continue
            shape = sample.get_caps().get_structure(0)
            width, height = shape.get_value("width"), shape.get_value("height")
            buffer = sample.get_buffer()
            ok, info = buffer.map(Gst.MapFlags.READ)
            if not ok:
                continue
            try:
                data = np.frombuffer(info.data, np.uint8)
                stride = data.size // height
                return data[:stride*height].reshape(height, stride)[:, :width*3] \
                    .reshape(height, width, 3).copy()
            finally:
                buffer.unmap(info)
        return None

    def close(self):
        if self.closed:
            return
        self.closed = True
        self.src.emit("end-of-stream")
        self.pipeline.set_state(self.Gst.State.NULL)


class FfmpegDecoder:
    """The same through one ffmpeg process, for computers without GStreamer's
    H.264 decoder. ffmpeg holds one frame back until the next one arrives."""

    def __init__(self, width, height):
        self.width, self.height = width, height
        self.size = width*height*3
        self.process = subprocess.Popen(
            ["ffmpeg", "-hide_banner", "-loglevel", "error",
             "-threads", "1", "-flags", "low_delay",
             "-probesize", "32", "-analyzeduration", "0", "-f", "h264", "-i", "pipe:0",
             "-fps_mode", "passthrough", "-f", "rawvideo", "-pix_fmt", "bgr24",
             "-flush_packets", "1", "pipe:1"],
            stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL, bufsize=0)
        self.closed = False

    def feed(self, payload, frame=True):
        self.process.stdin.write(payload + AUD if frame else payload)

    def read(self):
        """The next decoded frame; None once the decoder has ended."""
        buffer = bytearray(self.size)
        view, got = memoryview(buffer), 0
        try:
            while got < self.size:
                n = self.process.stdout.readinto(view[got:])
                if not n:
                    return None
                got += n
        except (OSError, ValueError):
            return None
        return np.frombuffer(buffer, np.uint8).reshape(self.height, self.width, 3)

    def close(self):
        self.closed = True
        for pipe in (self.process.stdin, self.process.stdout):
            try:
                pipe.close()
            except OSError:
                pass
        try:
            self.process.wait(1)
        except subprocess.TimeoutExpired:
            self.process.kill()
            self.process.wait()


def Decoder(width, height):
    """The decoder with the least delay on this computer."""
    return GstDecoder() if GstDecoder.available() else FfmpegDecoder(width, height)


def _exact(sock, size):
    data = bytearray()
    while len(data) < size:
        chunk = sock.recv(size - len(data))
        if not chunk:
            raise ConnectionError("telefon bağlantıyı kapattı")
        data += chunk
    return bytes(data)


def _line(sock, limit=200):
    data = bytearray()
    while not data.endswith(b"\n"):
        if len(data) >= limit:
            raise ConnectionError("hatalı karşılama")
        chunk = sock.recv(1)
        if not chunk:
            raise ConnectionError("telefon bağlantıyı kapattı")
        data += chunk
    return bytes(data)


class PhoneLink(threading.Thread):
    """Listens while ElFare wants the phone camera; keeps only the newest frame."""

    def __init__(self, port=PORT, settings=None, pedal=False):
        super().__init__(daemon=True, name="telefon")
        self.port = port
        self.settings = settings
        self.ready = threading.Event()
        self.halt = threading.Event()
        self.changed = threading.Condition()
        self.state = "off"          # off, waiting, pending, connected
        self.error = ""
        self.model = ""
        self.fps = 0.
        self.pending = None         # Hello of a phone waiting for the user's answer
        self._answer = None
        self._denied = set()
        self._client = None
        self._pedal = pedal
        self._connected_at = 0.
        self._requested_at = 0.
        self._frame = None          # (bgr, monotonic time, sequence number)
        self._seq = 0
        self._parts, self._done = {}, 0    # UDP pictures being put together, last whole one
        self._asking = None                  # [picture, phone, last piece time, NACKs sent]
        self.report = ""                    # the phone's last camera report
        self._times = deque(maxlen=31)

    # ---- For the window ----

    def latest(self):
        with self.changed:
            return self._frame

    def wait(self, after, timeout):
        """The newest frame once its number is above after, else None after timeout."""
        end = time.monotonic() + timeout
        with self.changed:
            while not self.halt.is_set() and (self._frame is None or self._frame[2] <= after):
                left = end - time.monotonic()
                if left <= 0:
                    return None
                self.changed.wait(left)
            return self._frame if self._frame and self._frame[2] > after else None

    def allow(self):
        with self.changed:
            self._answer = True
            self.changed.notify_all()

    def deny(self):
        with self.changed:
            self._answer = False
            self.changed.notify_all()

    def set_pedal(self, pedal):
        """Switch the current connection too, without another pairing or discovery."""
        with self.changed:
            if self._pedal == pedal:
                return
            self._pedal = pedal
            if self._client:
                try:
                    self._requested_at = time.monotonic()
                    self._client.sendall(b"P" if pedal else b"M")
                except OSError:
                    self._disconnect(self._client)

    def request_key(self):
        client = self._client
        if client:
            try:
                client.send(b"K")
            except OSError:
                pass

    def address(self):
        return local_address()

    def stop(self):
        self.halt.set()
        client = self._client
        if client:
            self._disconnect(client)
        with self.changed:
            self.changed.notify_all()

    # ---- Network ----

    @staticmethod
    def _disconnect(conn):
        try:
            conn.shutdown(socket.SHUT_RDWR)
        except OSError:
            pass

    def _check_stream(self):
        # A phone can lose the entire picture channel with its TCP handshake
        # still open. End that session so even older APKs will reconnect.
        with self.changed:
            if self._client is None:
                return
            now = time.monotonic()
            if self._times:
                silence = now - self._times[-1]
                if silence > STALE_AFTER:
                    self._frame, self.fps = None, 0.
                if silence <= STREAM_TIMEOUT:
                    return
            elif now - self._connected_at <= FIRST_FRAME_TIMEOUT:
                return
            self._disconnect(self._client)

    def run(self):
        try:
            tcp, udp = self._bind()
        except OSError as e:
            self.error = f"{self.port} numaralı bağlantı noktası açılamadı: {e.strerror or e}"
            self.state = "off"
            self.ready.set()
            return
        self.state = "waiting"
        self.ready.set()
        name = socket.gethostname().encode()[:60]
        try:
            while not self.halt.is_set():
                readable, _, _ = select.select([tcp, udp], [], [], .01 if self._asking else .2)
                if udp in readable:
                    try:
                        data, sender = udp.recvfrom(2048)
                        if data.startswith(PIECE_MAGIC):
                            self._piece(data, sender, udp)
                        elif data.startswith(b"EFS1"):
                            self._report(data[4:], sender)
                        elif data.strip() == b"ELFARE?" and allowed(sender[0]):
                            udp.sendto(b"ELFARE %d %s" % (self.port, name), sender)
                    except OSError:
                        pass
                self._ask_missing(udp)
                self._check_stream()
                if tcp in readable:
                    try:
                        conn, sender = tcp.accept()
                    except OSError:
                        continue
                    if not allowed(sender[0]):
                        conn.close()
                        continue
                    threading.Thread(target=self._serve, args=(conn,), daemon=True).start()
        finally:
            tcp.close()
            udp.close()
            self.state = "off"

    def _piece(self, data, sender, udp):
        """One UDP piece of a picture from the connected phone; a whole picture is
        acknowledged at once and shown. Older unfinished pictures are dropped."""
        conn = self._client
        if conn is None or len(data) <= PIECE.size:
            return
        try:
            if sender[0] != conn.getpeername()[0]:
                return
        except OSError:
            return
        _, number, index, count, turn, _, _ = PIECE.unpack_from(data)
        if not (0 < count <= 4096 and index < count) or number <= self._done:
            return
        parts = self._parts.setdefault(number, [None] * count)
        if len(parts) != count:
            return
        parts[index] = data[PIECE.size:]
        if any(part is None for part in parts):
            while len(self._parts) > 4:
                del self._parts[min(self._parts)]
            # Asked for once the pieces stop coming: the phone resends only those.
            self._asking = [number, sender, time.monotonic(), 0]
            return
        self._asking = None
        self._done = number
        for old in [n for n in self._parts if n <= number]:
            del self._parts[old]
        self._reply(udp, ACK.pack(ACK_MAGIC, number), sender)
        import cv2
        image = cv2.imdecode(np.frombuffer(b"".join(parts), np.uint8), cv2.IMREAD_COLOR)
        if image is not None:
            self._show(image, turn % 360, conn)

    def _report(self, text, sender):
        """The phone's camera counters, once a second, into ElFare's log."""
        conn = self._client
        try:
            if conn is None or sender[0] != conn.getpeername()[0]:
                return
        except OSError:
            return
        line = text[:400].decode("utf-8", "replace").replace("\n", " ")
        self.report = line
        print(f"telefon: {line} pc_kare={self._seq}", file=sys.stderr, flush=True)

    def _ask_missing(self, udp):
        asking = self._asking
        if not asking or time.monotonic() - asking[2] < NACK_AFTER * (1 + .5 * asking[3]):
            return
        number, sender, _, tries = asking
        parts = self._parts.get(number)
        if parts is None or tries >= NACK_TRIES:
            self._asking = None
            return
        missing = [i for i, part in enumerate(parts) if part is None][:500]
        self._reply(udp, NACK.pack(NACK_MAGIC, number, len(missing)) +
                    struct.pack(f">{len(missing)}H", *missing), sender)
        asking[3] += 1

    def _reply(self, udp, data, address):
        try:
            udp.sendto(data, address)
        except OSError:
            pass

    def _bind(self):
        tcp = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
        tcp.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
        try:
            tcp.bind(("", self.port))
            tcp.listen(4)
            self.port = tcp.getsockname()[1]
            udp = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
            udp.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
            try:
                udp.bind(("", self.port))
            except OSError:
                udp.close()
                raise
        except OSError:
            tcp.close()
            raise
        return tcp, udp

    def _trusted(self):
        saved = load_settings(self.settings).get("trusted", [])
        return {p.get("id") for p in saved if isinstance(p, dict)}

    def _trust(self, hello):
        saved = [p for p in load_settings(self.settings).get("trusted", [])
                 if isinstance(p, dict) and p.get("id") != hello.id]
        save_settings({"trusted": saved + [{"id": hello.id, "model": hello.model}]}, self.settings)

    def _ask(self, conn, hello):
        """The user's answer to a new phone: True, False or None (no answer)."""
        with self.changed:
            if self.pending is not None:
                return None
            self.pending, self._answer = hello, None
            self.state = "pending"
            self.changed.notify_all()
        try:
            conn.sendall(b"BEKLE\n")
            end = time.monotonic() + ASK_TIMEOUT
            with self.changed:
                while self._answer is None and not self.halt.is_set() and time.monotonic() < end:
                    self.changed.wait(.2)
                return self._answer
        finally:
            with self.changed:
                self.pending = None
                if self.state == "pending":
                    self.state = "connected" if self._client else "waiting"
                self.changed.notify_all()

    def _serve(self, conn):
        decoder = None
        try:
            conn.settimeout(10)
            conn.setsockopt(socket.IPPROTO_TCP, socket.TCP_NODELAY, 1)
            hello = parse_hello(_line(conn))
            if hello is None:
                return
            if hello.id in self._denied:
                conn.sendall(b"RED\n")
                return
            if hello.id not in self._trusted():
                answer = self._ask(conn, hello)
                if answer is not True:
                    if answer is False:
                        self._denied.add(hello.id)
                    conn.sendall(b"RED\n")
                    return
                self._trust(hello)
            with self.changed:
                if self.halt.is_set():
                    return
                conn.sendall(b"OK\nP" if self._pedal else b"OK\nM")
                self._parts, self._done, self._asking = {}, 0, None
                old, self._client = self._client, conn
                self._connected_at = self._requested_at = time.monotonic()
                self._frame, self.fps, self.report = None, 0., ""
                self._times.clear()
                self.model, self.state = hello.model, "connected"
            if old:
                self._disconnect(old)
            conn.settimeout(None)
            config, rotation, need_key, size = b"", [0], False, None
            while not self.halt.is_set():
                kind, flags, turn, width, height, _, length = HEADER.unpack(_exact(conn, HEADER.size))
                if length > MAX_PAYLOAD or not (16 <= width <= 4096 and 16 <= height <= 4096):
                    break
                payload = _exact(conn, length)
                rotation[0] = turn % 360
                if kind == JPEG:
                    # One request in flight. A slow Wi-Fi link cannot build a
                    # queue of old pedal positions. Serialize P with role changes.
                    with self.changed:
                        if self._client is not conn:
                            break
                        if self._pedal:
                            now = time.monotonic()
                            late = now - self._requested_at > STALE_AFTER
                            self._requested_at = now
                            conn.sendall(b"P")
                            if late:
                                # A delayed press must not restart the gas.
                                continue
                    import cv2
                    if not payload:
                        continue
                    image = cv2.imdecode(np.frombuffer(payload, np.uint8), cv2.IMREAD_COLOR)
                    if image is not None:
                        self._show(image, rotation[0], conn)
                    continue
                if decoder and size != (width, height):
                    decoder.close()
                    decoder = None
                if decoder is None:
                    decoder, size = Decoder(width, height), (width, height)
                    threading.Thread(target=self._decode, args=(decoder, rotation, conn),
                                     daemon=True).start()
                    need_key = True
                    if config:
                        decoder.feed(config, frame=False)
                if kind == CONFIG:
                    config = payload
                    decoder.feed(config, frame=False)
                elif kind == FRAME:
                    if need_key and not flags & 1:
                        continue
                    need_key = False
                    decoder.feed(payload)
        except (OSError, ConnectionError, struct.error):
            pass
        finally:
            if decoder:
                decoder.close()
            try:
                conn.close()
            except OSError:
                pass
            with self.changed:
                if self._client is conn:
                    self._client = None
                    self.model, self.fps, self._frame = "", 0., None
                    if self.state == "connected":
                        self.state = "waiting"
                self.changed.notify_all()

    def _decode(self, decoder, rotation, conn):
        self._read_frames(decoder, rotation, conn)
        if not decoder.closed:
            # The decoder stopped by itself: drop the connection, the phone connects again.
            try:
                conn.shutdown(socket.SHUT_RDWR)
            except OSError:
                pass

    def _read_frames(self, decoder, rotation, conn):
        while (frame := decoder.read()) is not None:
            self._show(frame, rotation[0], conn)

    def _show(self, frame, degrees, conn):
        image = rotate(frame, degrees)
        with self.changed:
            if self._client is not conn:
                return
            now = time.monotonic()
            if self._times and now - self._times[-1] > STALE_AFTER:
                self._times.clear()
                self.fps = 0.
            self._times.append(now)
            if len(self._times) > 1:
                self.fps = (len(self._times)-1) / max(1e-6, now-self._times[0])
            self._seq += 1
            self._frame = (image, now, self._seq)
            self.changed.notify_all()
