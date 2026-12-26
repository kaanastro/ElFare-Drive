"""Read only XI2 raw pointer motion/button events, excluding the XTEST pointer."""
import ctypes as c


class Cookie(c.Structure):
    _fields_ = [('type', c.c_int), ('serial', c.c_ulong), ('sent', c.c_int),
                ('display', c.c_void_p), ('extension', c.c_int), ('evtype', c.c_int),
                ('cookie', c.c_uint), ('data', c.c_void_p)]


class Raw(c.Structure):
    _fields_ = Cookie._fields_[:6] + [('time', c.c_ulong), ('deviceid', c.c_int),
                                     ('sourceid', c.c_int), ('detail', c.c_int)]


class Mask(c.Structure):
    _fields_ = [('deviceid', c.c_int), ('length', c.c_int), ('mask', c.c_void_p)]


class Device(c.Structure):
    _fields_ = [('id', c.c_int), ('name', c.c_char_p), ('use', c.c_int),
                ('attachment', c.c_int), ('enabled', c.c_int), ('count', c.c_int),
                ('classes', c.c_void_p)]


class MouseActivity:
    def __init__(self, display, root):
        self.display = c.c_void_p(display)
        self.x = c.CDLL('libX11.so.6')
        xi = c.CDLL('libXi.so.6')
        self.op = c.c_int()
        major, minor = c.c_int(2), c.c_int(1)
        if not self.x.XQueryExtension(self.display, b'XInputExtension', c.byref(self.op),
                                       c.byref(c.c_int()), c.byref(c.c_int())) or (
            xi.XIQueryVersion(self.display, c.byref(major), c.byref(minor)) != 0 or
            (major.value, minor.value) < (2, 1)):
            raise RuntimeError("Fiziksel fare takibi için XInput 2.1 gerekli.")
        count = c.c_int()
        xi.XIQueryDevice.restype = c.POINTER(Device)
        devices = xi.XIQueryDevice(self.display, 0, c.byref(count))
        self.virtual = {d.id for d in devices[:count.value] if b'XTEST pointer' in d.name}
        xi.XIFreeDeviceInfo(devices)
        # XIAllMasterDevices, XI_RawButtonPress, XI_RawButtonRelease, XI_RawMotion
        bits = c.c_uint((1 << 15) | (1 << 16) | (1 << 17))
        mask = Mask(1, c.sizeof(bits), c.addressof(bits))
        if xi.XISelectEvents(self.display, c.c_ulong(root), c.byref(mask), 1) != 0:
            raise RuntimeError("Fiziksel fare takibi başlatılamadı.")
        self.x.XFlush(self.display)
        self.buttons = set()
        self.until = -1.

    def observe(self, source, kind, button, now):
        if source in self.virtual:
            return
        key = (source, button)
        if kind == 15:
            self.buttons.add(key)
        elif kind == 16:
            self.buttons.discard(key)
        self.until = now + 1.25

    def active(self, now):
        event = (c.c_long * 24)()
        while self.x.XPending(self.display):
            self.x.XNextEvent(self.display, event)
            cookie = Cookie.from_buffer(event)
            if (cookie.type != 35 or cookie.extension != self.op.value
                    or cookie.evtype not in (15, 16, 17)):
                continue
            if self.x.XGetEventData(self.display, c.byref(cookie)):
                try:
                    raw = Raw.from_address(cookie.data)
                    self.observe(raw.sourceid, raw.evtype, raw.detail, now)
                finally:
                    self.x.XFreeEventData(self.display, c.byref(cookie))
        return bool(self.buttons) or now < self.until
