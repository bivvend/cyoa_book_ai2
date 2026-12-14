from contextlib import redirect_stdout
from io import StringIO
from types import SimpleNamespace
import unittest
from unittest.mock import Mock, call, patch

from ai import Author


class PollingTests(unittest.TestCase):
    def test_polls_same_response_until_terminal_status(self):
        for final in ("completed", "failed", "cancelled", "incomplete"):
            with self.subTest(final=final):
                def response(status):
                    return SimpleNamespace(id="resp_test", status=status, output_text="",
                                           usage=None, incomplete_details=None)

                responses = Mock()
                responses.create.return_value = response("queued")
                responses.retrieve.side_effect = [response("in_progress"), response(final)]
                author = Author()
                author.client = SimpleNamespace(responses=responses)
                sdk = SimpleNamespace(OpenAI=Mock(), OpenAIError=RuntimeError)
                log = StringIO()
                with patch.dict("sys.modules", openai=sdk), patch("ai.sleep") as sleep, redirect_stdout(log):
                    reply = author.generate("model", "instructions", "prompt")
                responses.create.assert_called_once_with(
                    model="model", instructions="instructions", input="prompt", background=True)
                self.assertEqual(responses.retrieve.call_args_list, [call("resp_test")] * 2)
                self.assertEqual(sleep.call_args_list, [call(15)] * 2)
                self.assertEqual(log.getvalue().splitlines(), [
                    "OpenAI status: queued", "OpenAI status: in_progress", f"OpenAI status: {final}"])
                self.assertEqual(reply.status, final)
