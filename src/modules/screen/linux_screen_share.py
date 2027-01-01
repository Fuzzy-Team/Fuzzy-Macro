"""Linux, Wayland: share the screen once and keep its newest frame in shared memory (see linux_screen.py).

usage: python3 linux_screen_share.py FRAME_FILE TOKEN_FILE

Runs with the system's Python, which has GStreamer's bindings, so it imports nothing from the macro except
the memory layout. Reports {"state": "ready"} or {"state": "failed", "reason": ...} on stdout and ends when
stdin closes, which happens however the app exits.
"""
import importlib.util
import json
import mmap
import os
import sys
import threading
import time

# Loaded by path: this script runs isolated from the macro's folders.
_spec = importlib.util.spec_from_file_location(
    "linux_screen", os.path.join(os.path.dirname(os.path.abspath(__file__)), "linux_screen.py"))
layout = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(layout)

PORTAL, PORTAL_PATH = "org.freedesktop.portal.Desktop", "/org/freedesktop/portal/desktop"
SCREENCAST = "org.freedesktop.portal.ScreenCast"
MONITOR, HIDDEN_CURSOR, UNTIL_REVOKED = 1, 1, 2
# Screens can refresh far more often than the macro looks at them.
FRAME_SECONDS = 1 / 60


class ShareFailed(Exception):
    def __init__(self, reason, detail=""):
        super().__init__(detail or reason)
        self.reason, self.detail = reason, detail


def report(state, **values):
    print(json.dumps({"state": state, **values}), flush=True)


class FrameWriter:
    def __init__(self, path):
        self.path = path
        descriptor = os.open(path, os.O_RDWR | os.O_CREAT | os.O_EXCL, 0o600)
        try:
            os.ftruncate(descriptor, layout.SHARE_BYTES)  # sparse: only the parts frames use take memory
            self.memory = mmap.mmap(descriptor, layout.SHARE_BYTES)
        finally:
            os.close(descriptor)
        self.lock = threading.Lock()
        self.sequence, self.slot, self.size = 0, 0, (0, 0)

    def _write_header(self):
        # Not pack_into: it blanks the whole header first, and a reader can catch it blank.
        header = layout.HEADER.pack(layout.MAGIC, self.sequence + 1, *self.size, self.slot, time.monotonic())
        self.memory[layout.SEQUENCE] = header[layout.SEQUENCE]  # odd while the rest changes
        self.memory[:len(header)] = header
        self.sequence += 2
        self.memory[layout.SEQUENCE] = self.sequence.to_bytes(8, "little")

    def write(self, data, width, height, stride):
        row = width * 4
        if row * height > layout.SLOT_BYTES:
            raise ShareFailed("error", f"A {width}x{height} screen is larger than Fuzzy Macro supports.")
        with self.lock:
            slot = (self.slot + 1) % layout.SLOTS
            start = layout.HEADER_SIZE + slot * layout.SLOT_BYTES
            if stride == row:
                self.memory[start:start + row * height] = data[:row * height]
            else:
                for y in range(height):
                    self.memory[start + y * row:start + (y + 1) * row] = data[y * stride:y * stride + row]
            self.slot, self.size = slot, (width, height)
            self._write_header()

    def still_alive(self):
        """A still screen sends no frames, so say separately that the last one is current."""
        with self.lock:
            self._write_header()

    def remove(self):
        try:
            os.unlink(self.path)
        except OSError:
            pass


def read_token(path):
    try:
        with open(path, encoding="utf-8") as file:
            return file.read().strip()
    except OSError:
        return ""


def save_token(path, token):
    """The desktop gives a new permission for every share, and each works once."""
    try:
        os.makedirs(os.path.dirname(path), mode=0o700, exist_ok=True)
        with open(os.open(path, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600), "w", encoding="utf-8") as file:
            file.write(token)
    except OSError as error:
        print(f"Could not save the screen share permission: {error}", file=sys.stderr)


class Portal:
    """Asks the desktop to share a screen."""

    def __init__(self, Gio, GLib):
        self.Gio, self.GLib = Gio, GLib
        self.bus = Gio.bus_get_sync(Gio.BusType.SESSION, None)
        self.sender = self.bus.get_unique_name()[1:].replace(".", "_")
        self.requests = 0
        self.session = None

    def version(self):
        try:
            found = self.bus.call_sync(PORTAL, PORTAL_PATH, "org.freedesktop.DBus.Properties", "Get",
                                       self.GLib.Variant("(ss)", (SCREENCAST, "version")), None,
                                       self.Gio.DBusCallFlags.NONE, 30000, None)
        except self.GLib.Error as error:
            raise ShareFailed("portal", error.message)
        return found.unpack()[0]

    def request(self, method, arguments, options):
        """Call a portal method and wait for the user's or the desktop's answer."""
        Gio, GLib = self.Gio, self.GLib
        self.requests += 1
        token = f"fuzzy{self.requests}"
        path = f"{PORTAL_PATH}/request/{self.sender}/{token}"
        loop, answer = GLib.MainLoop(), []

        def on_response(_bus, _sender, _path, _interface, _signal, parameters):
            answer.extend(parameters.unpack())
            loop.quit()

        # Subscribed before the call, so a quick answer isn't missed.
        listener = self.bus.signal_subscribe(PORTAL, "org.freedesktop.portal.Request", "Response", path, None,
                                             Gio.DBusSignalFlags.NONE, on_response)
        signature, values = arguments
        options = dict(options, handle_token=GLib.Variant("s", token))
        try:
            self.bus.call_sync(PORTAL, PORTAL_PATH, SCREENCAST, method,
                               GLib.Variant(f"({signature}a{{sv}})", (*values, options)), None,
                               Gio.DBusCallFlags.NONE, 30000, None)
            loop.run()
        except GLib.Error as error:
            raise ShareFailed("portal", error.message)
        finally:
            self.bus.signal_unsubscribe(listener)
        code, results = answer
        if code:
            raise ShareFailed("declined" if code == 1 else "portal", f"{method} ended with code {code}")
        return results

    def share(self, token):
        """Returns the PipeWire connection, the screen's node and the permission for the next start."""
        Gio, GLib = self.Gio, self.GLib
        version = self.version()
        self.session = self.request("CreateSession", ("", ()),
                                    {"session_handle_token": GLib.Variant("s", "fuzzy")})["session_handle"]
        options = {"types": GLib.Variant("u", MONITOR), "multiple": GLib.Variant("b", False)}
        if version >= 2:
            options["cursor_mode"] = GLib.Variant("u", HIDDEN_CURSOR)
        if version >= 4:
            options["persist_mode"] = GLib.Variant("u", UNTIL_REVOKED)
            if token:
                options["restore_token"] = GLib.Variant("s", token)
        self.request("SelectSources", ("o", (self.session,)), options)
        started = self.request("Start", ("os", (self.session, "")), {})
        streams = started.get("streams")
        if not streams:
            raise ShareFailed("declined")
        answer, descriptors = self.bus.call_with_unix_fd_list_sync(
            PORTAL, PORTAL_PATH, SCREENCAST, "OpenPipeWireRemote", GLib.Variant("(oa{sv})", (self.session, {})),
            None, Gio.DBusCallFlags.NONE, 30000, None, None)
        return descriptors.get(answer.unpack()[0]), streams[0][0], started.get("restore_token", "")

    def on_closed(self, callback):
        self.bus.signal_subscribe(PORTAL, "org.freedesktop.portal.Session", "Closed", self.session, None,
                                  self.Gio.DBusSignalFlags.NONE, lambda *_: callback())


class Capture:
    """Copies frames from a GStreamer source to the frame file until it fails or the share ends."""

    def __init__(self, Gst, source, writer):
        self.Gst, self.writer = Gst, writer
        self.pipeline = Gst.parse_launch(f"{source} ! appsink name=frames caps=video/x-raw max-buffers=1 drop=true sync=false")
        self.sink = self.pipeline.get_by_name("frames")
        # Converting costs far more than receiving, so only the frames that are kept get converted, not all of a
        # fast screen's.
        self.converter = Gst.parse_launch(
            "appsrc name=raw format=time ! videoconvert ! video/x-raw,format=BGRx ! appsink name=converted sync=false")
        self.raw, self.converted = self.converter.get_by_name("raw"), self.converter.get_by_name("converted")

    def run(self, on_first_frame):
        Gst = self.Gst
        self.converter.set_state(Gst.State.PLAYING)
        self.pipeline.set_state(Gst.State.PLAYING)
        bus, first = self.pipeline.get_bus(), True
        try:
            while True:
                started = time.monotonic()
                # The sink keeps only the newest frame, so waiting between reads never leaves an old one as the last.
                sample = self.sink.emit("try-pull-sample", Gst.SECOND)
                failure = bus.pop_filtered(Gst.MessageType.ERROR | Gst.MessageType.EOS)
                if failure is not None:
                    detail = failure.parse_error()[0].message if failure.type == Gst.MessageType.ERROR else "it ended"
                    raise ShareFailed("error", f"The screen share failed: {detail}")
                if sample is None:
                    if not first:
                        self.writer.still_alive()
                    continue
                self.copy(sample)
                if first:
                    first = False
                    on_first_frame()
                time.sleep(max(0, FRAME_SECONDS - (time.monotonic() - started)))
        finally:
            self.pipeline.set_state(Gst.State.NULL)
            self.converter.set_state(Gst.State.NULL)

    def copy(self, sample):
        Gst = self.Gst
        self.raw.emit("push-sample", sample)
        sample = self.converted.emit("try-pull-sample", 5 * Gst.SECOND)
        if sample is None:
            raise ShareFailed("error", "The screen share failed: a frame could not be converted")
        shape = sample.get_caps().get_structure(0)
        width, height = shape.get_value("width"), shape.get_value("height")
        frame = sample.get_buffer()
        mapped, info = frame.map(Gst.MapFlags.READ)
        if not mapped:
            return
        try:
            # Some graphics drivers pad each row
            self.writer.write(info.data, width, height, max(width * 4, info.size // height))
        finally:
            frame.unmap(info)


def main():
    frame_path, token_path = sys.argv[1:3]
    writer = None

    def finish(code=0):
        if writer:
            writer.remove()
        os._exit(code)  # GStreamer and D-Bus threads may still be waiting

    def end_with_the_app():
        sys.stdin.read()
        finish()

    threading.Thread(target=end_with_the_app, daemon=True).start()

    try:
        try:
            import gi
            gi.require_version("Gst", "1.0")
            from gi.repository import Gio, GLib, Gst
        except (ImportError, ValueError) as error:
            raise ShareFailed("libraries", str(error))
        Gst.init(None)
        missing = [name for name in ("pipewiresrc", "videoconvert", "appsrc", "appsink") if not Gst.ElementFactory.find(name)]
        if missing:
            raise ShareFailed("libraries", "GStreamer is missing " + ", ".join(missing))
        portal = Portal(Gio, GLib)
        descriptor, node, token = portal.share(read_token(token_path))
        if token:
            save_token(token_path, token)

        def closed():
            report("failed", reason="stopped")
            finish(1)

        portal.on_closed(closed)
        threading.Thread(target=GLib.MainLoop().run, daemon=True).start()
        writer = FrameWriter(frame_path)
        Capture(Gst, f"pipewiresrc fd={descriptor} path={node}", writer).run(lambda: report("ready"))
    except ShareFailed as error:
        report("failed", reason=error.reason, detail=error.detail)
    except Exception as error:
        report("failed", reason="error", detail=str(error))
    finish(1)


if __name__ == "__main__":
    main()
