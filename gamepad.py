"""A virtual Xbox 360 controller through the kernel's uinput device.

Games and streaming apps (GeForce NOW reads controllers with SDL) see a wired
Xbox 360 pad: the left stick steers, the right trigger accelerates and the
left trigger brakes. Only those three axes ever move.
"""
import fcntl
import os
import struct

UINPUT = "/dev/uinput"
NAME = b"Microsoft X-Box 360 pad"
ID = (0x03, 0x045e, 0x028e, 0x0114)          # USB, Microsoft, Xbox 360 pad
EV_SYN, EV_KEY, EV_ABS = 0, 1, 3
ABS_X, ABS_Y, ABS_Z, ABS_RX, ABS_RY, ABS_RZ, ABS_HAT0X, ABS_HAT0Y = 0, 1, 2, 3, 4, 5, 16, 17
# The same buttons and axes as the kernel's xpad driver, so standard
# controller mappings (A, B, ..., LT = ABS_Z, RT = ABS_RZ) apply unchanged.
BUTTONS = (0x130, 0x131, 0x133, 0x134, 0x136, 0x137, 0x13a, 0x13b, 0x13c, 0x13d, 0x13e)
STICK, TRIGGER, HAT = (-32768, 32767, 16, 128), (0, 255, 0, 0), (-1, 1, 0, 0)
AXES = {ABS_X: STICK, ABS_Y: STICK, ABS_Z: TRIGGER, ABS_RX: STICK, ABS_RY: STICK,
        ABS_RZ: TRIGGER, ABS_HAT0X: HAT, ABS_HAT0Y: HAT}
EVENT = struct.Struct("qqHHi")               # struct input_event on 64-bit Linux


def _ioc(write, nr, size):
    return (1 if write else 0) << 30 | size << 16 | ord("U") << 8 | nr


UI_DEV_CREATE = _ioc(False, 1, 0)
UI_DEV_DESTROY = _ioc(False, 2, 0)
UI_DEV_SETUP = _ioc(True, 3, 92)             # struct uinput_setup
UI_ABS_SETUP = _ioc(True, 4, 28)             # struct uinput_abs_setup
UI_SET_EVBIT = _ioc(True, 100, 4)
UI_SET_KEYBIT = _ioc(True, 101, 4)
UI_SET_ABSBIT = _ioc(True, 103, 4)

PERMISSION = ("Sanal kumanda için bir kerelik izin gerekli. ElFare klasöründe "
              "./KumandaIzni.sh çalıştır. Şimdilik yalnızca önizleme.")


class GamepadError(RuntimeError):
    pass


class Gamepad:
    def __init__(self, path=UINPUT):
        try:
            self.fd = self._open(path)
        except PermissionError:
            raise GamepadError(PERMISSION) from None
        except OSError:
            raise GamepadError("Bu sistemde uinput yok; sanal kumanda oluşturulamadı.") from None
        try:
            self._ioctl(UI_SET_EVBIT, EV_KEY)
            for button in BUTTONS:
                self._ioctl(UI_SET_KEYBIT, button)
            self._ioctl(UI_SET_EVBIT, EV_ABS)
            for code, (low, high, fuzz, flat) in AXES.items():
                self._ioctl(UI_SET_ABSBIT, code)
                self._ioctl(UI_ABS_SETUP, struct.pack("Hxx6i", code, 0, low, high, fuzz, flat, 0))
            self._ioctl(UI_DEV_SETUP, struct.pack("4H80sI", *ID, NAME, 0))
            self._ioctl(UI_DEV_CREATE, 0)
        except OSError as e:
            self._close()
            raise GamepadError(f"Sanal kumanda oluşturulamadı: {e.strerror or e}") from None
        self.values = {ABS_X: 0, ABS_Z: 0, ABS_RZ: 0}

    def _open(self, path):
        return os.open(path, os.O_WRONLY | os.O_NONBLOCK | os.O_CLOEXEC)

    def _ioctl(self, request, arg):
        fcntl.ioctl(self.fd, request, arg)

    def _write(self, data):
        os.write(self.fd, data)

    def _close(self):
        os.close(self.fd)

    def send(self, steer=0., gas=0., brake=0.):
        """steer -1 (left) .. 1 (right), gas and brake 0 .. 1."""
        if self.fd is None:
            return
        clamp = lambda v, lo: min(1., max(lo, float(v)))
        target = {ABS_X: round(clamp(steer, -1.)*32767), ABS_RZ: round(clamp(gas, 0.)*255),
                  ABS_Z: round(clamp(brake, 0.)*255)}
        changed = [EVENT.pack(0, 0, EV_ABS, code, value)
                   for code, value in target.items() if self.values.get(code) != value]
        if changed:
            self._write(b"".join(changed) + EVENT.pack(0, 0, EV_SYN, 0, 0))
            self.values.update(target)

    def close(self):
        if self.fd is None:
            return
        try:
            self.send()
            self._ioctl(UI_DEV_DESTROY, 0)
        finally:
            self._close()
            self.fd = None
