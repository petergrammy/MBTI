"""Exercise the loopback HTTP bridge without audio packages or checkpoints."""

import json
import socket
import sys
import unittest
from http.client import HTTPConnection
from pathlib import Path
from tempfile import TemporaryDirectory
from threading import Thread
from types import SimpleNamespace
from unittest.mock import Mock, patch

from mbti import select_motif
from mbti.audio import AudioUnavailable, NoSegmentError, Segment, Transcription, server
from tests.test_motif import padded_example


class AudioServerTests(unittest.TestCase):
    def setUp(self):
        self.engine = SimpleNamespace(model_dir=Path("unused"), transcribe_segment=Mock())
        self.http = server.LocalServer(self.engine, port=0)
        self.addCleanup(self.http.server_close)
        thread = Thread(target=self.http.serve_forever, kwargs={"poll_interval": 0.01})
        thread.start()
        self.addCleanup(thread.join)
        self.addCleanup(self.http.shutdown)
        self.headers = {"Origin": self.http.origin, "X-MBTI-Request": "transcribe"}

    def request(self, method, path, *, headers=None, body=None):
        client = HTTPConnection(*self.http.server_address, timeout=5)
        try:
            client.request(method, path, body=body, headers=headers or {})
            with client.getresponse() as response:
                self.assertEqual(response.getheader("Cache-Control"), "no-store")
                self.assertEqual(response.getheader("Cross-Origin-Resource-Policy"), "same-origin")
                self.assertIsNone(response.getheader("Access-Control-Allow-Origin"))
                return response.status, response.headers.get_content_type(), response.read()
        finally:
            client.close()

    def upload(self, query="", body=b"test"):
        status, mime, data = self.request("POST", "/api/audio" + query,
                                          headers=self.headers, body=body)
        self.assertEqual((status, mime), (200, "application/x-ndjson"))
        self.assertFalse(self.http.busy.locked())
        return [json.loads(line) for line in data.splitlines()]

    def test_busy_default_opens_the_new_address_and_respects_explicit_ports(self):
        with (
            patch.object(server, "DEFAULT_PORT", self.http.server_port),
            patch.object(server.LocalServer, "serve_forever", autospec=True) as run,
            patch("webbrowser.open") as browse,
            patch("builtins.print"),
        ):
            server.serve(open_browser=True)
            address = run.call_args.args[0].origin
            self.assertNotEqual(address, self.http.origin)
            browse.assert_called_once_with(f"{address}/midi-to-c.zh-CN.html#audio")
            with self.assertRaises(OSError):
                server.serve(port=self.http.server_port)

    def test_status_and_pages(self):
        self.assertEqual(self.http.server_address[0], "127.0.0.1")
        with patch.object(server, "check_installation") as check:
            status, mime, body = self.request("GET", "/api/audio")
            self.assertEqual((status, mime, json.loads(body)),
                             (200, "application/json", {"ready": True}))
            check.assert_called_once_with(self.engine.model_dir)
            check.side_effect = AudioUnavailable("missing models")
            status, _, body = self.request("GET", "/api/audio")
            self.assertEqual((status, json.loads(body)["error"]), (503, "setup"))

        for route in ("/", *("/" + name for name in server.PAGES)):
            status, mime, body = self.request("GET", route)
            expected = self.http.pages / (route[1:] or server.PAGES[0])
            self.assertEqual((status, mime), (200, "text/html"))
            self.assertEqual(body, expected.read_bytes())
        self.assertEqual(self.request("GET", "/favicon.ico")[0], 204)
        self.assertEqual(self.request("GET", "/two-bar.mid")[0], 404)
        self.engine.transcribe_segment.assert_not_called()

    def test_only_same_origin_requests_reach_upload(self):
        foreign = {"Host": "example.invalid"}
        with patch.object(server, "TemporaryDirectory") as scratch:
            self.assertEqual(self.request("GET", "/", headers=foreign)[0], 403)
            for headers in (
                self.headers | foreign,
                self.headers | {"Origin": "https://example.invalid"},
                {"Origin": self.http.origin},
                {"X-MBTI-Request": "transcribe"},
            ):
                with self.subTest(headers=headers):
                    status, _, body = self.request("POST", "/api/audio", headers=headers, body=b"x")
                    self.assertEqual((status, json.loads(body)), (403, {"error": "origin"}))
            scratch.assert_not_called()
        self.engine.transcribe_segment.assert_not_called()

    def test_reject_before_creating_files(self):
        def reject(path, status, error, **extra):
            code, _, data = self.request("POST", path, headers=self.headers | extra, body=b"x")
            self.assertEqual((code, json.loads(data)), (status, {"error": error}))

        with patch.object(server, "TemporaryDirectory") as scratch:
            reject("/other", 404, "not_found")
            for length in ("0", str(server.MAX_BYTES + 1)):
                reject("/api/audio", 413, "size", **{"Content-Length": length})
            reject("/api/audio", 413, "size", **{"Transfer-Encoding": "chunked"})
            for query in (
                "bpm=120", "start=1", "start=-1&end=7", "start=0&bpm=nan",
                "start=0&end=31", "start=1&end=2&bpm=120", "start=0&start=2&bpm=120",
                "start=0&end=8&file=input",
            ):
                with self.subTest(query=query):
                    reject("/api/audio?" + query, 400, "window")
            with self.http.busy:
                reject("/api/audio", 409, "busy")
            scratch.assert_not_called()
        self.engine.transcribe_segment.assert_not_called()

    def test_upload_limits_and_cleanup(self):
        # Run the actual metadata checks. Only the optional decoder is replaced.
        info = Mock()
        base = dict(channels=2, samplerate=48000, frames=480000, duration=10)
        with patch.dict(sys.modules, {"soundfile": SimpleNamespace(info=info)}):
            for changes, error in (
                ({"channels": 3}, "decode"), ({"samplerate": 7999}, "decode"),
                ({"frames": 0}, "decode"), ({"frames": 96000 * 700}, "size"),
                ({"duration": 1201}, "size"), ({"duration": 7}, "duration"),
            ):
                with self.subTest(changes=changes):
                    info.return_value = SimpleNamespace(**(base | changes))
                    self.assertEqual(self.upload("?start=0&end=8"), [{"error": error}])
                    self.assertFalse(info.call_args.args[0].parent.exists())
            info.side_effect = OSError("invalid input")
            self.assertEqual(self.upload(), [{"error": "decode"}])
            self.assertFalse(info.call_args.args[0].parent.exists())
        self.engine.transcribe_segment.assert_not_called()

    def test_progress_and_result_from_existing_notes(self):
        # The uploaded bytes and notes both come from the public MIDI fixture.
        # Audio decoding and model inference are outside this HTTP test.
        data = padded_example()
        motif = select_motif(data)
        received = []

        def transcribe(path, part, *, progress):
            received.append((path, path.read_bytes(), part))
            progress("lead")
            segment = part or Segment.fixed(0, bpm=motif.bpm)
            return Transcription(segment, (segment,), motif.top, motif.root, "empty",
                                 "sustained", 0.5, automatic=part is None)

        self.engine.transcribe_segment.side_effect = transcribe
        with patch.object(server, "_validate_upload", return_value=None) as validate:
            for query, window in (("", None), ("?start=2&bpm=120", Segment.fixed(2, end=10))):
                with self.subTest(query=query):
                    progress, final = self.upload(query, data)
                    self.assertEqual(progress, {"stage": "lead"})
                    path, uploaded, part = received[-1]
                    validate.assert_called_with(path, window)
                    self.assertEqual((uploaded, part), (data, window))
                    self.assertFalse(path.parent.exists())
                    result = final["result"]
                    self.assertEqual(result["top"], [list(note) for note in motif.top])
                    self.assertEqual(result["audio"]["selection"], "fixed" if window else "automatic")
                    self.assertNotIn(str(path.parent), json.dumps(result))

    def test_inference_errors_release_upload_and_hide_internal_paths(self):
        with patch.object(server, "_validate_upload", return_value=None):
            for failure, error in (
                (AudioUnavailable("missing models"), "setup"),
                (NoSegmentError(), "no_segment"),
                (RuntimeError("private input location"), "analysis"),
            ):
                with self.subTest(error=error):
                    self.engine.transcribe_segment.side_effect = failure
                    message, = self.upload()
                    self.assertEqual(message["error"], error)
                    self.assertNotIn("private input location", json.dumps(message))
                    source = self.engine.transcribe_segment.call_args.args[0]
                    self.assertFalse(source.parent.exists())

    def test_interrupted_upload_discards_partial_data(self):
        with TemporaryDirectory() as folder:
            def scratch(**kwargs):
                return TemporaryDirectory(dir=folder, **kwargs)

            with patch.object(server, "TemporaryDirectory", side_effect=scratch) as created:
                client = HTTPConnection(*self.http.server_address, timeout=5)
                try:
                    headers = self.headers | {"Content-Length": "64"}
                    client.request("POST", "/api/audio", body=b"partial", headers=headers)
                    client.sock.shutdown(socket.SHUT_WR)
                    with client.getresponse() as response:
                        self.assertEqual(response.read(), b"")
                finally:
                    client.close()
                created.assert_called_once()
            self.assertEqual(list(Path(folder).iterdir()), [])
        self.assertFalse(self.http.busy.locked())
        self.engine.transcribe_segment.assert_not_called()
