"""Local, same-origin audio bridge for the four self-contained MBTI pages."""

from __future__ import annotations

import errno
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from importlib.metadata import distribution
import json
from pathlib import Path
from tempfile import TemporaryDirectory
import threading
from urllib.parse import parse_qs, urlsplit

from . import AudioEngine, AudioUnavailable, NoSegmentError, Segment, check_installation

PAGES = tuple(
    f"midi-{tool}.{lang}.html"
    for tool in ("to-c", "editor")
    for lang in ("zh-CN", "en")
)
MAX_BYTES = 128 * 1024 * 1024
DEFAULT_PORT = 18765


def pages_directory() -> Path:
    """Resolve a source checkout, or the data files installed alongside the wheel."""
    checkout = Path(__file__).resolve().parents[2]
    if (checkout / "pyproject.toml").is_file() and all(
        (checkout / p).is_file() for p in PAGES
    ):
        return checkout
    for item in distribution("mbti-midi").files or ():
        if item.as_posix().endswith("share/mbti-midi/" + PAGES[0]):
            return Path(item.locate()).parent
    raise FileNotFoundError(
        "Missing MBTI HTML tools. Build web/build.py or reinstall the wheel."
    )


def _window(query):
    if not query:
        return None
    params = parse_qs(query, keep_blank_values=True, strict_parsing=True)
    if params.keys() - {"start", "end", "bpm"} or any(
        len(v) != 1 for v in params.values()
    ):
        raise ValueError("Invalid parameters")
    part = Segment.fixed(**{k: float(v[0]) for k, v in params.items()})
    if part.end - part.start > 30:
        raise ValueError("Window too long for the browser bridge")
    return part


def _validate_upload(path, window):
    # Avoid unbounded decoded arrays from small compressed files. The Python
    # interface is independent of the browser's per-request resource budget.
    import soundfile as sf

    try:
        info = sf.info(path)
    except (RuntimeError, OSError):
        return "decode"
    if (
        info.channels not in (1, 2)
        or info.frames <= 0
        or not 8000 <= info.samplerate <= 96000
    ):
        return "decode"
    if info.frames > 60 * 20 * 48000 or info.duration > 1200:
        return "size"
    if window and window.end > info.duration + 1e-7:
        return "duration"
    return None


class LocalServer(ThreadingHTTPServer):
    """Serve only the application files and accept one local analysis at a time."""

    # Allow running inference to clean up temporary files on normal shutdown.
    daemon_threads = False

    def __init__(self, engine, port=DEFAULT_PORT, *, pages=None):
        self.engine = engine
        self.pages = Path(pages) if pages else pages_directory()
        self.busy = threading.Lock()
        super().__init__(("127.0.0.1", port), Handler)

    @property
    def origin(self):
        return f"http://127.0.0.1:{self.server_port}"


class Handler(BaseHTTPRequestHandler):
    server: LocalServer
    timeout = 15

    def log_message(self, *args):
        # Do not retain local file names, timings or requests in a log.
        pass

    def _local(self):
        return self.headers.get("Host") == self.server.origin.removeprefix("http://")

    def _headers(self, status, mime, size=None):
        self.send_response(status)
        self.send_header("Content-Type", mime)
        self.send_header("Cache-Control", "no-store")
        self.send_header("X-Content-Type-Options", "nosniff")
        self.send_header("Cross-Origin-Resource-Policy", "same-origin")
        self.send_header(
            "Content-Security-Policy", "frame-ancestors 'self'; connect-src 'self'"
        )
        if size is not None:
            self.send_header("Content-Length", str(size))
        self.end_headers()

    def _json(self, data, status=200):
        data = json.dumps(data, allow_nan=False).encode()
        self._headers(status, "application/json", len(data))
        self.wfile.write(data)

    def do_GET(self):
        if not self._local():
            return self._json({"error": "origin"}, 403)
        route = urlsplit(self.path).path
        if route == "/api/audio":
            try:
                check_installation(self.server.engine.model_dir)
            except AudioUnavailable as exc:
                return self._json({"error": "setup", "detail": str(exc)}, 503)
            return self._json({"ready": True})
        if route == "/favicon.ico":
            return self._headers(204, "image/x-icon", 0)
        if route == "/":
            route = "/" + PAGES[0]
        if route not in ("/" + name for name in PAGES):
            return self._json({"error": "not_found"}, 404)
        body = (self.server.pages / route[1:]).read_bytes()
        self._headers(200, "text/html; charset=utf-8", len(body))
        self.wfile.write(body)

    def do_POST(self):
        if (
            not self._local()
            or self.headers.get("Origin") != self.server.origin
            or self.headers.get("X-MBTI-Request") != "transcribe"
        ):
            return self._json({"error": "origin"}, 403)
        request = urlsplit(self.path)
        if request.path != "/api/audio":
            return self._json({"error": "not_found"}, 404)
        try:
            size = int(self.headers.get("Content-Length", "0"))
            if not 0 < size <= MAX_BYTES or self.headers.get("Transfer-Encoding"):
                return self._json({"error": "size"}, 413)
            part = _window(request.query)
        except (ValueError, TypeError, OverflowError):
            return self._json({"error": "window"}, 400)
        if not self.server.busy.acquire(blocking=False):
            return self._json({"error": "busy"}, 409)
        try:
            self._headers(200, "application/x-ndjson")
            with TemporaryDirectory(prefix="mbti-audio-") as tmp:
                source = Path(tmp) / "input.audio"
                with source.open("wb") as stream:
                    while size:
                        chunk = self.rfile.read(min(1024 * 1024, size))
                        if not chunk:
                            return
                        stream.write(chunk)
                        size -= len(chunk)
                self._analyze(source, part)
        except (ConnectionError, TimeoutError):
            return
        finally:
            self.server.busy.release()

    def _line(self, **message):
        self.wfile.write((json.dumps(message, allow_nan=False) + "\n").encode())
        self.wfile.flush()

    def _analyze(self, source, part):
        try:
            error = _validate_upload(source, part)
            if error:
                return self._line(error=error)
            result = self.server.engine.transcribe_segment(
                source, part, progress=lambda stage: self._line(stage=stage)
            )
            self._line(result=result.as_dict())
        except NoSegmentError:
            self._line(error="no_segment")
        except (AudioUnavailable, ImportError) as exc:
            self._line(error="setup", detail=str(exc))
        except (ConnectionError, TimeoutError):
            raise
        except Exception as exc:
            # Unexpected loader or inference failures should not return paths or a traceback.
            self._line(error="analysis", detail=type(exc).__name__)


def serve(model_dir=None, *, port=None, lang="zh-CN", open_browser=False):
    import webbrowser

    engine = AudioEngine(model_dir)
    try:
        server = LocalServer(engine, DEFAULT_PORT if port is None else port)
    except OSError as exc:
        # Never take over another service or silently change an explicit port.
        if exc.errno != errno.EADDRINUSE or port is not None:
            raise
        server = LocalServer(engine, 0)
    with server:
        page = f"{server.origin}/midi-to-c.{lang}.html#audio"
        print(f"MBTI · {page}\nCtrl+C to stop.", flush=True)
        if open_browser:
            webbrowser.open(page)
        try:
            server.serve_forever()
        except KeyboardInterrupt:
            pass
