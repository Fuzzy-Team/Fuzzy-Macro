import cv2
import numpy as np
import json
import threading
import subprocess
import tempfile
import time
import re
import os
import gc
import shutil
import socket
import sys
import hmac
import secrets
from collections import deque
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import parse_qs, urlsplit
from modules.misc.cooldowns import get_cooldown_rows
from modules.misc.docs import docsUrl


class _TunnelLaunch:
    """Identity and outcome of one start(), shared by the tunnel worker and the URL waiter.

    done is set on every exit path of the worker, and directly by start() when no
    worker is launched, so a waiter can stop polling.
    failed marks a launch that ended without a live URL for its own reasons,
    set only while the launch still owns the token (except by start() when no
    cloudflared binary is found, before any worker runs): it gave up before
    publishing, its worker raised, its published tunnel ended on its own, the
    URL waiter's time cap retired it before it published, or the HTTP server
    could not bind. A stop() or a newer start() ends the worker without
    setting failed, and the waiter stays silent for it.
    superseded is set under _cfLock by a stop() or a newer start() that retired
    this launch, so its waiter never reports a failure that no longer describes
    the stream. The waiter reports a failed launch only when the stream is no
    longer streaming and this flag is clear.
    """

    def __init__(self, token):
        self.token = token
        self.done = threading.Event()
        self.failed = False
        self.superseded = False


class _StreamServer(ThreadingHTTPServer):
    # Lets a restart take its port back at once. On Windows it would also let two servers share a port.
    allow_reuse_address = sys.platform != "win32"


class cloudflaredStream:
    def __init__(self):
        # The server and tunnel are up. videoEnabled says whether the screen is also
        # shared; the interactive report keeps them up with the video off.
        self.streaming = False
        self.videoEnabled = True
        # time.monotonic() until which a report-only tunnel stays up (0 = none requested)
        self.reportUntil = 0.0
        self.serverThread = None
        self.publicURL = None
        # Set when the last stream_url.txt write failed, so a later enable retries it.
        self.url_file_dirty = False
        # The screen stream needs this key in every link; the report does not, so
        # a report link cannot open the video. It is not a cookie, because browsers send
        # those to every port on this computer. It changes whenever the
        # tunnel is retired or the video is stopped.
        self.videoKey = secrets.token_urlsafe(16)
        self.cfProc = None
        self.cfToken = None
        # The latest launch, so a bind failure can report the launch that
        # currently owns the token. A newer start can reuse the failing server
        # thread, so its launch may be the one marked.
        self._launch = None
        # Guards the tunnel lifecycle (streaming, cfToken, cfProc, publicURL) so a
        # stop() cannot interleave with a launch or with URL publication.
        self._cfLock = threading.Lock()
        self.target_fps = 30
        self.last_frame_time = 0
        self.frame_count = 0
        self.restart_count = 0
        
        self.frame_buffer = None
        self._frame_chunk = None
        self._frame_id = 0
        self.frame_lock = threading.Lock()
        # Every /video_feed viewer waits on this same condition, so the capture thread's
        # wakeup is broadcast instead of being consumed (and cleared) by one viewer.
        self.frame_condition = threading.Condition(self.frame_lock)
        self.capture_thread = None
        # open /video_feed connections; capture runs only while this is above 0
        self.viewers = 0
        self.viewers_lock = threading.Lock()
        
        self.fps_history = deque(maxlen=60)
        self.current_fps = 0
        
        self.resolution = 1.0
        self.max_resolution = 1.0
        self.last_quality_change = 0
        self.jpeg_quality = 60 
        self.adaptive_quality = True

 
        self.HTML_PAGE = """
        <!DOCTYPE html>
        <html lang="en">
        <head>
            <meta charset="UTF-8">
            <title>Live Screen Stream</title>
            <meta name="viewport" content="width=device-width, initial-scale=1.0">
            <style>
                body {
                    background-color: #121212;
                    color: #ffffff;
                    font-family: 'Segoe UI', sans-serif;
                    margin: 0;
                    padding: 0;
                    display: flex;
                    flex-direction: column;
                    align-items: center;
                }
                h1 {
                    margin-top: 20px;
                    font-size: 2rem;
                }
                .video-container {
                    margin-top: 20px;
                    width: 90%;
                    max-width: 960px;
                    border-radius: 10px;
                    overflow: hidden;
                    position: relative;
                }
                img {
                    width: 100%;
                    height: auto;
                    display: block;
                    border-radius: 10px;
                }
                .stats {
                    position: absolute;
                    top: 10px;
                    right: 10px;
                    background-color: rgba(0,0,0,0.6);
                    padding: 5px 10px;
                    border-radius: 5px;
                    font-size: 0.8rem;
                    font-family: monospace;
                }
                @media (max-width: 600px) {
                    h1 { font-size: 1.5rem; }
                }
                #fps-counter {
                    color: #4CAF50;
                    font-weight: bold;
                }
                .refresh-btn {
                    margin-top: 10px;
                    padding: 8px 16px;
                    background-color: #4CAF50;
                    color: white;
                    border: none;
                    border-radius: 4px;
                    cursor: pointer;
                }
                .refresh-btn:hover {
                    background-color: #45a049;
                }
                #cooldowns {
                    width: 90%;
                    max-width: 960px;
                    margin: 20px 0;
                    display: grid;
                    grid-template-columns: repeat(auto-fill, minmax(210px, 1fr));
                    gap: 8px;
                }
                #cooldowns:empty {
                    display: none;
                }
                .cooldown {
                    background-color: #1e1e1e;
                    border-radius: 5px;
                    padding: 6px 10px;
                    font-size: 0.8rem;
                    display: flex;
                    justify-content: space-between;
                    gap: 8px;
                }
                .cooldown-time {
                    font-family: monospace;
                    font-variant-numeric: tabular-nums;
                    white-space: nowrap;
                }
                .cooldown.ready .cooldown-time {
                    color: #4CAF50;
                    font-weight: bold;
                }
            </style>
            <script>
                // JavaScript for auto-reconnect and FPS display
                document.addEventListener('DOMContentLoaded', function() {
                    const img = document.querySelector('.video-container img');
                    const fpsCounter = document.getElementById('fps-counter');
                    let errorCount = 0;
                    
                    if (img) {
                        img.onerror = function() {
                            errorCount++;
                            if (errorCount > 3) {
                                console.log("Stream error detected, reconnecting...");
                                setTimeout(() => {
                                    img.src = "/video_feed?k=%%KEY%%&t=" + new Date().getTime();
                                    errorCount = 0;
                                }, 1000);
                            }
                        };
                        
                        // Check stream health periodically
                        setInterval(() => {
                            fetch('/fps?k=%%KEY%%')
                                .then(response => response.json())
                                .then(data => {
                                    fpsCounter.textContent = data.fps.toFixed(1);
                                    fpsCounter.style.color = data.fps > 30 ? '#4CAF50' : 
                                                            (data.fps > 15 ? '#FFC107' : '#F44336');
                                })
                                .catch(err => console.log('Error fetching FPS data'));
                        }, 1000);
                    }
                    
                    // Cooldowns: refetch ready times every 5s, count down locally every second
                    const cooldownList = document.getElementById('cooldowns');
                    let cooldowns = [];

                    function formatCooldown(secs) {
                        if (secs <= 0) return 'Ready!';
                        const h = Math.floor(secs / 3600), m = Math.floor(secs % 3600 / 60), s = Math.floor(secs % 60);
                        if (h) return h + 'h ' + m + 'm';
                        if (m) return m + 'm ' + s + 's';
                        return s + 's';
                    }

                    function renderCooldowns() {
                        const now = Date.now();
                        cooldownList.replaceChildren(...cooldowns.map(c => {
                            const secs = (c.readyAt - now) / 1000;
                            const row = document.createElement('div');
                            row.className = 'cooldown' + (secs <= 0 ? ' ready' : '');
                            const name = document.createElement('span');
                            name.textContent = c.name;
                            const time = document.createElement('span');
                            time.className = 'cooldown-time';
                            time.textContent = formatCooldown(secs);
                            row.append(name, time);
                            return row;
                        }));
                    }

                    function loadCooldowns() {
                        fetch('/cooldowns?k=%%KEY%%')
                            .then(response => response.json())
                            .then(data => {
                                const now = Date.now();
                                cooldowns = data.map(c => ({name: c.name, readyAt: now + c.ready_in * 1000}));
                                renderCooldowns();
                            })
                            .catch(err => console.log('Error fetching cooldowns'));
                    }

                    loadCooldowns();
                    setInterval(loadCooldowns, 5000);
                    setInterval(renderCooldowns, 1000);

                    const refreshButton = document.getElementById('refresh-stream');
                    if (refreshButton) {
                        refreshButton.addEventListener('click', function() {
                            if (img) {
                                img.src = "/video_feed?k=%%KEY%%&t=" + new Date().getTime();
                            }
                        });
                    }
                });
            </script>
        </head>
        <body>
            <h1>Fuzzy Macro Stream</h1>
            <div class="video-container">
                %%VIDEO%%
            </div>
            %%REFRESH_BUTTON%%
            <div id="cooldowns"></div>
        </body>
        </html>
        """
        self.HTML_STREAMING = """<img src="/video_feed?k=%%KEY%%" alt="Live Stream">
                    <div class="stats">FPS: <span id="fps-counter">0.0</span></div>"""
        self.HTML_STOPPED = """<p style="text-align:center; font-size:1.2rem;">🔘 Macro Stopped</p>"""
        self.HTML_REFRESH_BUTTON = """<button id="refresh-stream" class="refresh-btn">Refresh Stream</button>"""

        # Keep default GC thresholds; aggressive (700, 10, 5) caused periodic stalls while streaming.
        gc.enable()

        #get the cloudflared path
        paths = [
            os.path.join(os.path.dirname(sys.executable), "cloudflared"),
            shutil.which("cloudflared"),
            "/opt/homebrew/bin/cloudflared",
            "/usr/local/Homebrew/bin/cloudflared",
            "/usr/local/bin/cloudflared"
        ]
        if sys.platform == "win32":
            paths = [os.path.join(os.path.dirname(sys.executable), "cloudflared.exe"), shutil.which("cloudflared")] + [
                os.path.join(os.environ.get(var, ""), folder, "cloudflared.exe")
                for var, folder in (("LOCALAPPDATA", "cloudflared"), ("ProgramFiles", "cloudflared"), ("ProgramFiles(x86)", "cloudflared"))
            ]
        for path in paths:
            if path and os.path.isfile(path) and os.access(path, os.X_OK):
                self.cloudflaredPath = path
                break
        else:
            self.cloudflaredPath = None
        # A URL file left by a crash or force-kill must not be served by Discord.
        self._clearStreamURLFile()

    @property
    def videoActive(self):
        return self.streaming and self.videoEnabled

    def index(self, videoKey):
        return (self.HTML_PAGE
                .replace("%%VIDEO%%", self.HTML_STREAMING if self.videoActive else self.HTML_STOPPED)
                .replace("%%REFRESH_BUTTON%%", self.HTML_REFRESH_BUTTON if self.videoActive else "")
                .replace("%%KEY%%", videoKey))

    def cooldowns(self):
        # same rows as the Discord /cooldowns command; empty when nothing is enabled or the files are unreadable
        try:
            now = time.time()
            return [{"name": name.replace("_", " ").title(), "ready_in": max(0, ready_at - now)}
                    for name, ready_at in get_cooldown_rows()]
        except Exception as e:
            print(f"Cooldowns unavailable: {e}")
            return []

    def update_fps(self, fps_history=None):

        now = time.time()
        # /video_feed viewers pass their own history so concurrent viewers do not share samples
        if fps_history is None:
            fps_history = self.fps_history

        fps_history.append(now)
        
        # Calculate FPS over recent history
        if len(fps_history) >= 10:
            time_diff = fps_history[-1] - fps_history[0]
            if time_diff > 0:  # Avoid division by zero
                self.current_fps = (len(fps_history) - 1) / time_diff
        
        # Adjust quality if enabled and we have enough data
        if self.adaptive_quality and len(fps_history) >= 30:
            self._adjust_quality()
    
    _qualityLock = threading.Lock()

    def _adjust_quality(self):
        with self._qualityLock:  # every viewer has its own thread
            # Runs for every frame, so give each change time to show in the frame rate before the next one.
            now = time.monotonic()
            if now - self.last_quality_change < 2:
                return
            self.last_quality_change = now

            if self.current_fps < self.target_fps * 0.5:
                if self.jpeg_quality > 40:
                    self.jpeg_quality -= 5

                elif self.resolution > 0.5:
                    self.resolution = max(0.5, self.resolution - 0.1)

            elif self.current_fps > self.target_fps * 0.9:
                if self.resolution < self.max_resolution:
                    self.resolution = min(self.max_resolution, self.resolution + 0.1)
                elif self.jpeg_quality < 80:
                    self.jpeg_quality += 5

    def _generate_frames_with_restart(self, videoKey=None):
        max_restarts = 5
        restart_count = 0
        with self.viewers_lock:
            if videoKey is None:
                videoKey = self.videoKey
            if videoKey != self.videoKey:
                return
            self.viewers += 1
        try:
            # A paused viewer must not resume on a different video session.
            while self.videoActive and videoKey == self.videoKey and restart_count < max_restarts:
                try:
                    yield from self.generateFrames(videoKey)
                except Exception as e:
                    print(f"Frame generation error: {e}. Restarting capture...")
                    time.sleep(0.5)  # Brief pause before restart
                    restart_count += 1
                    self.restart_count += 1
        finally:
            # runs when the viewer disconnects and the server closes this generator
            with self.viewers_lock:
                if videoKey == self.videoKey:
                    self.viewers -= 1

        print("Max restarts reached or streaming stopped.")

    def start_capture_thread(self, videoKey=None):
        # under the lock so a viewer arriving while the thread exits still gets a new one
        with self.viewers_lock:
            if videoKey is None:
                videoKey = self.videoKey
            if not self.videoActive or videoKey != self.videoKey:
                return
            if self.capture_thread is None or not self.capture_thread.is_alive():
                self.capture_thread = threading.Thread(target=self._capture_screen, args=(videoKey,), daemon=True)
                self.capture_thread.start()
                print("Capture thread started")
    
    def _encode_jpeg(self, screen, encode_param):
        try:
            ret, buffer = cv2.imencode('.jpg', screen, encode_param)
        except cv2.error:
            ret, buffer = False, None
        if not ret and screen.ndim == 3 and screen.shape[2] == 4:
            # Some OpenCV builds reject 4-channel BGRA input without raising.
            try:
                ret, buffer = cv2.imencode('.jpg', screen[:, :, :3], encode_param)
            except cv2.error:
                return False, None
        return ret, buffer

    _fastCaptureLock = threading.Lock()
    _fastCaptureUsers = 0

    def _startFastCapture(self):
        """Open the ScreenCaptureKit stream on macOS, where compositing the windows for every frame costs far
        more. Windows keeps mss because the fast capture there leaves out the mouse pointer."""
        from modules.screen import screen_stream, virtual_display
        with self._fastCaptureLock:
            self._fastCaptureUsers += 1
            if sys.platform == "darwin" and not virtual_display.active():
                screen_stream.start()

    def _stopFastCapture(self):
        """Close it with the last capture thread, so nothing is streamed while nobody watches."""
        from modules.screen import screen_stream
        with self._fastCaptureLock:
            self._fastCaptureUsers -= 1
            if sys.platform == "darwin" and not self._fastCaptureUsers:
                screen_stream.stop()

    def _capture_screen(self, videoKey=None):
        self._startFastCapture()
        try:
            self._captureFrames(videoKey)
        finally:
            self._stopFastCapture()

    def _captureFrames(self, videoKey=None):
        # imported once so the loop can tell a window that is not ready yet
        # (DisplayError) from a real capture failure
        from modules.screen import screen_stream, virtual_display
        from modules.screen.mss_session import new_mss
        if videoKey is None:
            videoKey = self.videoKey
        last_error = None
        with new_mss(with_cursor=True) as sct:
            monitor = sct.monitors[1]
            encode_param = [int(cv2.IMWRITE_JPEG_QUALITY), int(self.jpeg_quality)]

            while self.streaming and self.videoEnabled:
                iteration_start = time.monotonic()
                with self.viewers_lock:
                    if videoKey != self.videoKey:
                        return
                    if self.viewers == 0:
                        # nobody is watching; the next viewer starts a new thread
                        self.capture_thread = None
                        with self.frame_condition:
                            self.frame_buffer = None
                            self._frame_chunk = None
                        break
                try:
                    if virtual_display.active():
                        x, y = virtual_display.origin()
                        width, height = virtual_display.size()
                        monitor = {"left": x, "top": y, "width": width, "height": height}
                    screen = None
                    if not virtual_display.active():
                        area = (monitor["left"], monitor["top"], monitor["width"], monitor["height"])
                        if sys.platform == "darwin":
                            screen = screen_stream.grab(*area)
                        if screen is None:
                            screen = screen_stream.grab_without_notifications(*area)
                    if screen is None:
                        screen = np.asarray(sct.grab(monitor), dtype=np.uint8)

                    #resolution scaling if needed
                    if self.resolution < 1.0:
                        h, w = screen.shape[:2]
                        new_h, new_w = int(h * self.resolution), int(w * self.resolution)
                        screen = cv2.resize(screen, (new_w, new_h), interpolation=cv2.INTER_NEAREST)

                    # Encode BGRA directly once per frame and share the immutable multipart chunk.
                    encode_param[1] = int(self.jpeg_quality)
                    ret, buffer = self._encode_jpeg(screen, encode_param)
                    with self.frame_condition:
                        # A slow grab or encode can outlive a stop and even a restart.
                        if videoKey != self.videoKey:
                            return
                        if ret:
                            frame_bytes = buffer.tobytes()
                            self.frame_buffer = frame_bytes
                            self._frame_chunk = (
                                b'--frame\r\n'
                                b'Content-Type: image/jpeg\r\n\r\n' + frame_bytes + b'\r\n'
                            )
                            self._frame_id += 1
                            self.frame_condition.notify_all()
                        else:
                            # On a failed encode, clear the slot so no viewer gets the previous frame as live.
                            self.frame_buffer = None
                            self._frame_chunk = None
                            self.frame_condition.notify_all()
                    last_error = None

                except virtual_display.DisplayError as e:
                    msg = str(e)
                    # "no verified game area" is normal while rejoining; a real helper
                    # error is printed once, not once per frame.
                    if msg != "Roblox has no verified game area on Fuzzy Display." and msg != last_error:
                        print(f"Capture error: {msg}")
                        last_error = msg
                    time.sleep(0.5)
                    continue
                except Exception as e:
                    print(f"Capture error: {e}")

                # no point capturing faster than frames are sent
                time.sleep(max(0.0, 1 / self.target_fps - (time.monotonic() - iteration_start)))

    def generateFrames(self, videoKey=None):
        if videoKey is None:
            videoKey = self.videoKey
        self.start_capture_thread(videoKey)

        #timing variables
        frame_interval = 1.0 / self.target_fps

        # Frame tracking is per viewer: concurrent /video_feed clients share the capture
        # thread, so keeping these local stops one viewer from resetting another's stats.
        last_frame_time = None
        last_frame_obj = None
        last_frame_id = -1
        fps_history = deque(maxlen=60)

        while self.videoActive:
            if last_frame_time is not None:
                elapsed = time.monotonic() - last_frame_time
                if elapsed < frame_interval:
                    time.sleep(frame_interval - elapsed)
                    continue

            #get the latest JPEG if this viewer has not sent it yet
            with self.frame_condition:
                if videoKey != self.videoKey:
                    return
                frame_data = self.frame_buffer
                frame_chunk = self._frame_chunk
                frame_id = self._frame_id
                if frame_data is None:
                    # Block (rather than poll) until the capture thread publishes a frame.
                    # Waiting on the shared condition wakes every viewer, so no viewer can
                    # clear the signal out from under the others.
                    self.frame_condition.wait(timeout=0.5)
                    continue
                if frame_chunk is not None:
                    if frame_id == last_frame_id:
                        self.frame_condition.wait(timeout=0.5)
                        continue
                    last_frame_id = frame_id
                    last_frame_obj = frame_data
                else:
                    if frame_data is last_frame_obj:
                        self.frame_condition.wait(timeout=0.5)
                        continue
                    last_frame_obj = frame_data
                    frame_chunk = (
                        b'--frame\r\n'
                        b'Content-Type: image/jpeg\r\n\r\n' + frame_data + b'\r\n'
                    )

            try:
                #update timing and counters
                last_frame_time = time.monotonic()
                self.frame_count += 1

                #update FPS for /stats from this viewer's own frame history
                self.update_fps(fps_history)

                yield frame_chunk

            except Exception as e:
                print(f"Frame processing error: {e}")
                time.sleep(0.1)

    # Another macOS account or instance can already be serving its own stream, so take the first free port.
    PORTS = range(8081, 8091)
    port = PORTS[0]

    # The GUI and the app can both start the server; without this each could take a port.
    _serverLock = threading.Lock()

    def _startServerThread(self):
        """Take a port and serve on it unless already serving; serverThread is None afterwards if every port is in use."""
        with self._serverLock:
            if self.serverThread and self.serverThread.is_alive():
                return
            server = None
            for port in self.PORTS:
                try:
                    server = _StreamServer(("127.0.0.1", port), BaseHTTPRequestHandler)
                except OSError:
                    continue
                self.port = port
                break
            thread = self.serverThread = threading.Thread(target=self._run_server, args=(server,), daemon=True)
            thread.start()
            if server is None:
                thread.join()  # let it cancel this start before a tunnel can open to another instance's port

    def _run_server(self, server):
        stream = self

        class Handler(BaseHTTPRequestHandler):
            def _send(self, status, contentType, body=b""):
                self.send_response(status)
                self.send_header("Content-Type", contentType)
                self.send_header("Content-Length", str(len(body)))
                self.send_header("Cache-Control", "no-store")
                self.end_headers()
                self.wfile.write(body)

            def _holdsKey(self):
                """Whether the link has the screen-stream key."""
                self.videoKey = stream.videoKey
                inLink = parse_qs(urlsplit(self.path).query).get("k", [""])[0]
                return hmac.compare_digest(inLink.encode(), self.videoKey.encode())

            def do_GET(self):
                path = self.path.split("?", 1)[0]
                if path != "/report" and not path.startswith("/report/"):
                    # Everything outside the report is the screen stream.
                    if not self._holdsKey():
                        self._send(403, "text/plain", b"Forbidden")
                        return
                if path == "/":
                    self._send(200, "text/html; charset=utf-8", stream.index(self.videoKey).encode("utf-8"))
                elif path == "/fps":
                    self._send(200, "application/json", json.dumps({"fps": stream.current_fps}).encode())
                elif path == "/cooldowns":
                    self._send(200, "application/json", json.dumps(stream.cooldowns()).encode())
                elif path == "/report":
                    from modules.reports.interactive_page import PAGE
                    self._send(200, "text/html; charset=utf-8", PAGE.encode("utf-8"))
                elif path == "/report/data":
                    from modules.reports.interactive import buildReportPayload
                    try:
                        self._send(200, "application/json", json.dumps(buildReportPayload()).encode())
                    except Exception as error:
                        print(f"Interactive report data failed: {error}")
                        self._send(500, "application/json", b'{"error": "report data unavailable"}')
                elif path == "/report/statistics":
                    from modules.reports.statistics import payload
                    self._send(200, "application/json", json.dumps(payload()).encode())
                elif path == "/report/history":
                    from modules.reports.interactive import listHistory
                    self._send(200, "application/json", json.dumps(listHistory()).encode())
                elif path.startswith("/report/history/"):
                    from modules.reports.interactive import loadEntry
                    entry = loadEntry(path[len("/report/history/"):])
                    if entry is None:
                        self._send(404, "application/json", b'{"error": "not found"}')
                    else:
                        self._send(200, "application/json", json.dumps(entry).encode())
                elif path.startswith("/report/icon/"):
                    from modules.reports.interactive import iconPath
                    icon = iconPath(path[len("/report/icon/"):])
                    if icon:
                        with open(icon, "rb") as f:
                            self._send(200, "image/png", f.read())
                    else:
                        self._send(404, "text/plain", b"Not found")
                elif path == "/video_feed":
                    if not stream.videoActive:
                        self.send_response(204)
                        self.send_header("Content-Length", "0")
                        self.end_headers()
                        return
                    # No Content-Length: HTTP/1.0 ends the stream when the connection closes
                    self.send_response(200)
                    self.send_header("Content-Type", "multipart/x-mixed-replace; boundary=frame")
                    self.send_header("Cache-Control", "no-cache")
                    self.end_headers()
                    try:
                        for chunk in stream._generate_frames_with_restart(self.videoKey):
                            self.wfile.write(chunk)
                    except (BrokenPipeError, ConnectionResetError):
                        pass  # viewer closed the page
                else:
                    self._send(404, "text/plain", b"Not found")

            def log_message(self, *args):
                pass

        try:
            if server is None:
                raise OSError(f"ports {self.PORTS[0]} to {self.PORTS[-1]} are in use")
            server.RequestHandlerClass = Handler
            server.serve_forever()
        except OSError as error:
            # A server that cannot bind (another instance or app already owns the port)
            # must not leave the stream advertised as running. The tunnel would
            # publish a URL with nothing behind it, and every later start would
            # short-circuit on the stale streaming flag instead of retrying.
            if self.serverThread is threading.current_thread():
                print(f"Stream server could not start: {error}")
                with self._cfLock:
                    self.streaming = False
                    if self.serverThread is threading.current_thread():
                        self.serverThread = None
                    # Report the current launch before the token is retired.
                    # A stop() leaves cfToken None, so nothing is marked; a
                    # newer start() replaces both, so this marks that launch.
                    launch = self._launch
                    if launch is not None and launch.token is self.cfToken:
                        launch.failed = True
                    proc = self._retireTunnelLocked()
                # Nothing can consume the tunnel's stdout now, so retire it too.
                self._terminateProc(proc)
    
    def isCloudflaredInstalled(self):
        return self.cloudflaredPath

    # A quick tunnel occasionally fails to start: cloudflared can report a quick
    # Tunnel ID parse error, or exit before publishing a URL. Either way the
    # attempt is replaced, after terminating any process still alive, and retried
    # a bounded number of times; the launch itself carries on.
    TUNNEL_MAX_ATTEMPTS = 3
    TUNNEL_RETRY_DELAY = 2

    def _run_cloudflared(self, token, launch):
        """Run this launch's tunnel and always mark it finished for the URL waiter."""
        try:
            self._launchTunnel(token, launch)
        except BaseException:
            # The worker is leaving without an outcome, so abandon the launch.
            # While the launch still owns the token, a waiter that has not posted
            # yet then sees failed; after a stop() or a newer start() the abandon
            # is a no-op and the waiter stays silent. The launch may already have
            # published, so the abandon retires whatever tunnel state it still
            # owns under the lock. Its own failure must never replace this
            # exception.
            try:
                self._abandonTunnel(token, launch)
            except Exception as abandonError:
                self._printTailLine(
                    f"Cloudflare tunnel could not be retired after a worker error: {abandonError}")
            raise
        finally:
            launch.done.set()

    def _launchTunnel(self, token, launch):
        time.sleep(2)
        # stop(), a newer start(), or a server thread that reset the stream after
        # failing to bind cancels this launch
        with self._cfLock:
            cancelled = self.cfToken is not token or not self.streaming
        if cancelled:
            return
        if not self.cloudflaredPath:
            print("Cloudflare tunnel unavailable: cloudflared binary not found, skipping")
            self._abandonTunnel(token, launch)
            return

        for attempt in range(1, self.TUNNEL_MAX_ATTEMPTS + 1):
            if attempt > 1 and not self._waitForTunnelRetry(token):
                return
            outcome, payload = self._runCloudflaredAttempt(token)
            # A published URL is never retried, and a stream retired by stop() or
            # by a newer start() stays retired.
            if outcome != "failed":
                if outcome == "published":
                    # _runCloudflaredAttempt keeps reading after publishing, so this
                    # returns only once the tunnel ended on its own: retire it. The
                    # abandon is owner-only, so a stop() or a newer start() that has
                    # already cleared the token makes it a no-op.
                    self._abandonTunnel(token, launch)
                return
            kind, exitCode, tail = payload
            with self._cfLock:
                cancelled = self.cfToken is not token or not self.streaming
            if cancelled:
                return
            if attempt < self.TUNNEL_MAX_ATTEMPTS:
                reason = "quick Tunnel ID parse error" if kind == "parse" else "no URL"
                print(f"Cloudflare tunnel attempt {attempt}/{self.TUNNEL_MAX_ATTEMPTS} failed "
                      f"({reason}); retrying in {self.TUNNEL_RETRY_DELAY}s")
                continue
            # Retries exhausted: report the last attempt's reason and output. A
            # stop is checked just above and a published URL never reaches this point.
            if kind == "parse":
                print("Cloudflare tunnel produced no URL (quick Tunnel ID parse error)")
            elif exitCode is None:
                print("Cloudflare tunnel produced no URL (exit status unavailable)")
            else:
                print(f"Cloudflare tunnel exited without a URL (exit code {exitCode})")
            for line in tail:
                self._printTailLine("  " + line)
            # Every attempt is spent: stop advertising the stream so a later
            # start() is not refused by a stale streaming flag.
            self._abandonTunnel(token, launch)

    def _abandonTunnel(self, token, launch, keepPublished=False):
        """Retire this launch because its worker gave up or raised, its tunnel
        ended on its own, or the URL waiter's cap expired before a URL was
        published.

        When this launch still owns the token and keepPublished is not preserving a
        published URL, failed, streaming and the token reset change together under
        _cfLock, so a stop() or a newer start() is never overwritten. With
        keepPublished and a publicURL, while this launch still owns the token,
        nothing changes and that URL is returned.
        failed is also set by the server bind-failure reset (under
        _cfLock, token-checked) and by start()'s no-cloudflared path (before any
        worker runs). Returns (abandoned, keptURL): abandoned is True when this launch
        was retired; keptURL is the URL read under the lock when keepPublished left a
        published launch alone, else None. The HTTP server keeps running (a later
        start() reuses its thread) and capture needs no join: it watches
        self.streaming and exits.
        """
        with self._cfLock:
            if self.cfToken is not token:
                return False, None
            if keepPublished and self.publicURL:
                return False, self.publicURL
            launch.failed = True
            self.streaming = False
            proc = self._retireTunnelLocked()
        self._terminateProc(proc)
        return True, None

    def shouldReportFailed(self, launch):
        """True when this launch's failure still describes the stream state.

        Decided under _cfLock: a stop() or a newer start() that ran after this
        launch gave up has superseded it, so its waiter stays silent. The
        caller posts outside the lock, so a start() or stop() landing between
        this decision and the post is not covered.
        """
        with self._cfLock:
            return (launch.failed and not self.streaming
                    and not launch.superseded)

    def _waitForTunnelRetry(self, token):
        """Pause before another attempt; False when a stop()/start() retires this one.

        Sliced so stop() does not have to wait out the whole delay before the
        worker notices it must not launch another tunnel.
        """
        deadline = time.time() + self.TUNNEL_RETRY_DELAY
        while time.time() < deadline:
            time.sleep(0.1)
            with self._cfLock:
                if self.cfToken is not token or not self.streaming:
                    return False
        return True

    def _runCloudflaredAttempt(self, token):
        """Launch cloudflared once and read it until it publishes or ends.

        Returns (outcome, payload):
          ("published", None)  a URL was published; must never be retried
          ("stopped", None)    stop()/start()/a server reset retired this attempt
          ("failed", (kind, exitCode, tail))  no URL; the caller decides on a retry
        kind is "parse" for cloudflared's transient quick Tunnel ID parse error,
        "exit" when the process ended without publishing a URL.
        """
        # Give the quick tunnel an empty config of its own. Without --config,
        # cloudflared reads ~/.cloudflared/config.yml or the system config, whose
        # ingress rules can answer this tunnel with their own 404 or service.
        configFd, configPath = tempfile.mkstemp(prefix="fuzzy-tunnel-", suffix=".yml")
        try:
            with os.fdopen(configFd, "w", encoding="utf-8") as configFile:
                configFile.write("{}\n")
            return self._runCloudflaredAttemptWithConfig(token, configPath)
        finally:
            try:
                os.remove(configPath)
            except OSError:
                pass

    def _runCloudflaredAttemptWithConfig(self, token, configPath):
        """Run one attempt with its own empty config; the caller removes the file."""
        print("Launching Cloudflare tunnel")
        proc = subprocess.Popen(
            [self.cloudflaredPath, "tunnel", "--config", configPath,
             "--url", f"http://127.0.0.1:{self.port}"],
            stdout=subprocess.PIPE,
            stderr=subprocess.STDOUT,
            text=True,
            # cloudflared's output need not match the console encoding (Windows
            # especially), and one undecodable byte must not kill the only thread
            # reading the tunnel.
            errors="replace"
        )
        
        with self._cfLock:
            # stop() can run while Popen is spawning, before cfProc is registered;
            # it saw None and returned, so retire this process here. Never reset the
            # token or the URL: they may already belong to a replacement start().
            stale = not self.streaming or self.cfToken is not token
            if not stale:
                self.cfProc = proc
        if stale:
            self._terminateProc(proc)
            return ("stopped", None)

        #extract the cloudflare link
        # Keep the last non-URL lines so a tunnel that dies without a URL can
        # still show why, instead of leaving "Check terminal" pointing at nothing.
        tail = deque(maxlen=20)
        # Set once this attempt publishes; the loop keeps reading afterwards so
        # cloudflared never blocks on a full pipe, but the attempt is then final.
        publishedURL = None
        kind = "exit"
        exitCode = None
        try:
            for line in proc.stdout:
                with self._cfLock:
                    if not self.streaming or self.cfToken is not token or self.cfProc is not proc:
                        break
                    published = bool(self.publicURL)
                if published:
                    continue
                # cloudflared's own error text names its API host,
                # https://api.trycloudflare.com/tunnel, which is not a tunnel.
                match = re.search(r"https://(?!(?i:api\.))[a-zA-Z0-9\-]+\.trycloudflare\.com", line)
                if not match:
                    stripped = line.strip()
                    if stripped:
                        tail.append(stripped)
                        # The parse error means no URL will be published. It may
                        # exit on its own; stop reading so the attempt is replaced.
                        if "failed to parse quick Tunnel ID" in stripped:
                            kind = "parse"
                            break
                    continue
                url = match.group()
                # The ownership check and the publication share _cfLock with stop(),
                # so a stop landing here either suppresses this URL or removes it
                # afterwards. A retired tunnel's URL is never republished.
                with self._cfLock:
                    if (not self.streaming or self.cfToken is not token
                            or self.cfProc is not proc or self.publicURL):
                        continue
                    self.publicURL = url
                    streamURL = self._syncStreamURLFile()
                publishedURL = url
                print("Cloudflare URL:", streamURL)
        finally:
            # Every exit path retires the local child, so cloudflared is never left
            # running without a reader.
            with self._cfLock:
                # Still owning the tunnel here means it ended on its own: stop(), a
                # newer start(), and the server-failure reset all retire it under
                # this lock first, so their runs are never owned.
                owned = self.cfProc is proc
                if owned:
                    self.cfProc = None
                    self.publicURL = None
                    self._clearStreamURLFile()
            if owned and kind != "parse" and not publishedURL:
                # poll() is non-blocking and only reaps a child that has already
                # exited, so after EOF this is cloudflared's own status. It must run
                # before any terminate: that SIGTERM would replace the real status
                # with -15.
                exitCode = proc.poll()
                if exitCode is None:
                    # EOF can arrive while the process is still exiting; give it a
                    # bounded chance to report its own code before giving up.
                    try:
                        exitCode = proc.wait(timeout=3)
                    except subprocess.TimeoutExpired:
                        exitCode = None
            # The child is reaped here whether it already exited or is still
            # alive, so no process is left behind before the next attempt.
            self._terminateProc(proc)

        if not owned:
            return ("stopped", None)
        if publishedURL:
            return ("published", None)
        return ("failed", (kind, exitCode, list(tail)))

    @staticmethod
    def _printTailLine(text):
        """Print one cloudflared line without ever raising on the console.

        errors="replace" can leave U+FFFD in the text, and a cp1252 or ascii
        console cannot encode it. Escape only the characters that console
        rejects, so ordinary text stays readable; pythonw's sys.stdout is None
        and print is already a no-op there.
        """
        try:
            print(text)
            return
        except UnicodeEncodeError:
            pass
        except (OSError, ValueError):
            return
        encoding = getattr(sys.stdout, "encoding", None) or "ascii"
        try:
            print(text.encode(encoding, "backslashreplace").decode(encoding))
        except (OSError, ValueError):
            pass

    @staticmethod
    def _terminateProc(proc):
        """Stop one Popen. Called without _cfLock: proc.wait can block for seconds."""
        if not proc:
            return
        proc.terminate()
        try:
            proc.wait(timeout=5)
        except subprocess.TimeoutExpired:
            proc.kill()
            try:
                proc.wait(timeout=5)
            except subprocess.TimeoutExpired:
                pass

    @property
    def streamURL(self):
        """The public link that opens the screen stream; publicURL alone opens only the report."""
        if not self.publicURL:
            return None
        return f"{self.publicURL}/?k={self.videoKey}"

    def _retireVideoLocked(self):
        # Retire the frame and its producer together. A new start can land while
        # the old capture is still blocked in grab() or being joined.
        with self.viewers_lock, self.frame_condition:
            self.videoKey = secrets.token_urlsafe(16)
            self.viewers = 0
            self.capture_thread = None
            self.frame_buffer = None
            self._frame_chunk = None
            self.frame_condition.notify_all()

    def _retireTunnelLocked(self):
        """Invalidate the current tunnel; the caller reaps the returned proc outside _cfLock."""
        self.cfToken = None
        self.publicURL = None
        self._retireVideoLocked()
        proc = self.cfProc
        self.cfProc = None
        self._clearStreamURLFile()
        return proc

    def _syncStreamURLFile(self):
        """Write the current link: a video link only while video is on, else the report link.

        The caller holds _cfLock so a stop or start cannot change the link between
        the check and the write.
        """
        if not self.publicURL:
            self._clearStreamURLFile()
            return None
        url = self.streamURL if self.videoActive else f"{self.publicURL}/report"
        self.url_file_dirty = not self._writeStreamURLFile(url)
        return url

    def _writeStreamURLFile(self, url):
        try:
            stream_url_file = os.path.join(os.path.dirname(__file__), '..', '..', 'stream_url.txt')
            with open(stream_url_file, 'w') as f:
                f.write(url)
        except OSError as e:
            print(f"Failed to write stream URL to file: {e}")
            return False
        return True

    def _clearStreamURLFile(self):
        try:
            stream_url_file = os.path.join(os.path.dirname(__file__), '..', '..', 'stream_url.txt')
            if os.path.exists(stream_url_file):
                os.remove(stream_url_file)
        except Exception as e:
            print(f"Failed to remove stream URL file: {e}")

    def retryStreamURLSync(self):
        """Retry a failed URL file write so the next enable repairs the served link."""
        with self._cfLock:
            if self.url_file_dirty:
                self._syncStreamURLFile()

    def start(self, resolution=1.0, video=True):
        """Start the server and a tunnel; returns this start's _TunnelLaunch.

        video=False brings them up for the interactive report alone.
        """
        self.resolution = self.max_resolution = resolution
        # Restore the default quality alongside the resolution.
        self.jpeg_quality = 60
        with self._cfLock:
            if video and self.streaming and not self.videoEnabled and self._launch is not None:
                # A report tunnel is already up: share the screen on the same URL.
                self.videoEnabled = True
                self.restart_count = 0
                self._syncStreamURLFile()
                return self._launch
            self.videoEnabled = video
            # This start replaces the previous launch's claim on the stream, so a
            # waiter still watching it must not report that launch's failure.
            if self._launch is not None:
                self._launch.superseded = True
            self.streaming = True
            self.restart_count = 0
            # Retire an earlier tunnel and claim this start's token atomically. A
            # later start replaces the token, so this start's worker cancels instead
            # of tearing down the newer tunnel.
            oldProc = self._retireTunnelLocked()
            self.cfToken = object()
            token = self.cfToken
            # The launch is published under the same lock that publishes the token,
            # so a bind failure can never see a new token with an old launch and
            # leave this launch unmarked and silent.
            launch = _TunnelLaunch(token)
            self._launch = launch
        self._terminateProc(oldProc)

        self._startServerThread()
        if not self.serverThread:
            launch.failed = True
            launch.done.set()
            return launch
        print(f"Stream started on http://127.0.0.1:{self.port}/?k={self.videoKey} (Target: {self.target_fps} FPS)")
            
        #start the Cloudflare tunnel, replacing any earlier one
        if not self.cloudflaredPath:
            with self._cfLock:
                if self.cfToken is token:
                    self.cfToken = None
            print("Cloudflare tunnel not started: cloudflared is not installed (local stream still works). Guide: " + docsUrl("discord-setup/stream-setup"))
            # No worker runs for this start and it can never publish a URL, so it is
            # finished here rather than left for a waiter to time out on.
            launch.failed = True
            launch.done.set()
            return launch
        threading.Thread(target=self._run_cloudflared, args=(token, launch), daemon=True).start()
        return launch

    # How long a tunnel opened only for the report stays up after the last request for it.
    REPORT_TUNNEL_SECONDS = 60 * 60

    def startReport(self):
        """Keep the server and a tunnel up for the interactive report, with or without video."""
        self.reportUntil = time.monotonic() + self.REPORT_TUNNEL_SECONDS
        if self.streaming:
            return self._launch
        return self.start(video=False)

    def ensureServer(self):
        """Serve the report on this computer only; returns whether the server is answering."""
        self._startServerThread()
        if not self.serverThread:
            return False  # anything answering on the port belongs to another instance
        deadline = time.monotonic() + 3
        while time.monotonic() < deadline:
            try:
                with socket.create_connection(("127.0.0.1", self.port), timeout=0.5):
                    return True
            except OSError:
                time.sleep(0.1)
        return False

    def expireReport(self):
        """Close a tunnel that only the report was using once its time is up."""
        if self.streaming and not self.videoEnabled and time.monotonic() > self.reportUntil:
            self.stop()

    def stopVideo(self):
        """Stop sharing the screen; a report tunnel that is still wanted stays up."""
        self._stop(keepReport=True)

    def stop(self):
        self._stop(keepReport=False)

    def _stop(self, keepReport):
        with self._cfLock:
            was_streaming = self.streaming
            thread = self.capture_thread
            keepReport = keepReport and self.streaming and time.monotonic() < self.reportUntil
            if keepReport:
                if not self.videoEnabled:
                    return
                self.videoEnabled = False
                # Links shared for the video stop working; the report link is unaffected.
                self._retireVideoLocked()
                self._syncStreamURLFile()
            else:
                self.reportUntil = 0.0
                # A deliberate stop silences the waiter of a launch that already gave
                # up: the state it would report on was retired on purpose.
                if self._launch is not None:
                    self._launch.superseded = True
                # Flip the flag and retire this tunnel under the same lock as the
                # launch/publication path. A newer start() landing during the capture
                # join below owns a different token/proc and must survive this stop.
                self.streaming = False
                proc = self._retireTunnelLocked()

        if thread and thread.is_alive():
            thread.join(timeout=1.0)
        if keepReport:
            print("Stream video stopped; the report link stays up.")
        else:
            if was_streaming:
                print("Stream stopped.")
            self._terminateProc(proc)
