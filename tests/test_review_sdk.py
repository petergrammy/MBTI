"""Exercise the official SDK and CLI without making an external request."""

import io
import json
import os
import sys
import unittest
from contextlib import redirect_stdout, redirect_stderr
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import Mock, patch

from mbti import select_motif
from mbti.audio import Segment, Transcription
from mbti.review import ReviewPlan, review_audio
from mbti.review.__main__ import main
from tests.test_motif import padded_example
from tests.test_review import decision

try:
    import httpx
    import openai
except ImportError:
    openai = None


def sample():
    events = select_motif(padded_example()).top
    part = Segment.fixed(0, bpm=120)
    return Transcription(
        part, (part,), events[1:], (), "empty", "short", 0.1, False, upper=events[:1]
    )


class ReviewCommandTests(unittest.TestCase):
    def test_preview_never_connects(self):
        plan = ReviewPlan((sample(),))
        out = io.StringIO()
        with (
            patch.object(sys, "argv", ["mbti.review", "recording.mp3"]),
            patch("mbti.review.__main__.prepare_review", return_value=plan),
            patch("mbti.review.__main__.review_audio") as submit,
            redirect_stdout(out),
        ):
            main()
        submit.assert_not_called()
        self.assertEqual(json.loads(out.getvalue()), plan.request())

    def test_missing_key_fails_before_processing(self):
        with (
            patch.dict(os.environ, {"OPENAI_API_KEY": ""}),
            patch("mbti.review.prepare_review") as local,
        ):
            with self.assertRaisesRegex(ValueError, "OPENAI_API_KEY"):
                review_audio("recording.mp3")
            local.assert_not_called()

    def test_preflight_rejects_existing_output_and_unpaired_arguments(self):
        with TemporaryDirectory() as tmp, patch("mbti.review.__main__.review_audio") as submit:
            for args in (
                ["--out", tmp],
                ["--send"],
                ["--send", "--out", tmp],
                ["--start", "1"],
                ["--bpm", "100"],
            ):
                with (
                    patch.object(sys, "argv", ["mbti.review", "recording.mp3", *args]),
                    redirect_stderr(io.StringIO()),
                    self.assertRaises(SystemExit) as error,
                ):
                    main()
                self.assertEqual(error.exception.code, 2)
            submit.assert_not_called()


@unittest.skipUnless(openai, "Install the review extra to test the SDK")
class ReviewSDKTests(unittest.TestCase):
    def test_sdk_request_and_existing_event_selection(self):
        row = sample()
        engine = Mock()
        engine.transcribe_segment.return_value = row
        calls = []

        def reply(request):
            self.assertEqual(str(request.url), "https://api.openai.com/v1/responses")
            self.assertEqual(request.method, "POST")
            calls.append(json.loads(request.content))
            result = decision("edit", use=["AU1"])
            content = {"type": "output_text", "text": json.dumps(result), "annotations": []}
            return httpx.Response(
                200,
                json={
                    "id": "resp_local",
                    "object": "response",
                    "status": "completed",
                    "model": "gpt-5-mini",
                    "created_at": 0,
                    "output": [
                        {
                            "id": "msg_local",
                            "type": "message",
                            "role": "assistant",
                            "status": "completed",
                            "content": [content],
                        }
                    ],
                },
            )

        transport = httpx.MockTransport(reply)
        with openai.OpenAI(
            api_key="offline",
            base_url="https://api.openai.com/v1",
            http_client=httpx.Client(transport=transport),
        ) as client:
            result = review_audio("private/recording.mp3", engine=engine, client=client)
        self.assertEqual(calls, [ReviewPlan((row,)).request()])
        self.assertNotIn("recording.mp3", json.dumps(calls))
        self.assertEqual(result.draft.top, select_motif(padded_example()).top)
        with TemporaryDirectory() as tmp:
            with (
                patch.object(
                    sys, "argv", ["mbti.review", "file.wav", "--send", "--out", tmp + "/out"]
                ),
                patch("mbti.review.__main__.review_audio", return_value=result),
                redirect_stdout(io.StringIO()),
            ):
                main()
            self.assertEqual(select_motif(Path(tmp, "out/draft.mid")).top, result.draft.top)

    def test_sdk_error_does_not_leak_response_body(self):
        def denied(request):
            return httpx.Response(401, json={"error": {"message": "private-message"}})

        real_client = openai.OpenAI

        def mock_client(**options):
            self.assertEqual(options["max_retries"], 0)
            http = httpx.Client(transport=httpx.MockTransport(denied))
            return real_client(http_client=http, **options)

        with (
            patch.dict(os.environ, {"OPENAI_API_KEY": "offline"}),
            patch.object(openai, "OpenAI", side_effect=mock_client),
            self.assertRaisesRegex(RuntimeError, "HTTP 401") as error,
        ):
            ReviewPlan((sample(),)).submit()
        self.assertNotIn("private-message", str(error.exception))
