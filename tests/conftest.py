"""Shared fixtures: paths and fake OpenAI clients (no network, no API key)."""

import json
from pathlib import Path
from types import SimpleNamespace

import pytest

REPO = Path(__file__).resolve().parents[1]
DEMO = REPO / "examples" / "turnover" / "agreement_demo"
EXPECTED = Path(__file__).resolve().parent / "data" / "agreement_demo_expected"

DAG = {"nodes": [{"id": 2, "label": "Workload"}, {"id": 999, "label": "Turnover"}],
       "edges": [{"source": 2, "target": 999}]}
DAG_JSON = json.dumps(DAG)


class FakeCompletions:
    """client.chat.completions.create: returns queued outputs, records every request.

    Each output is (finish_reason, content), or an Exception to raise."""

    def __init__(self, outputs):
        self.outputs = list(outputs)
        self.requests = []

    def create(self, **req):
        self.requests.append(req)
        out = self.outputs.pop(0)
        if isinstance(out, Exception):
            raise out
        finish_reason, content = out
        msg = SimpleNamespace(content=content, refusal=None)
        return SimpleNamespace(choices=[SimpleNamespace(finish_reason=finish_reason, message=msg)])


def make_client(outputs):
    completions = FakeCompletions(outputs)
    return SimpleNamespace(chat=SimpleNamespace(completions=completions), requests=completions.requests)


class FakeBatchClient:
    """files/batches endpoints of the Batch API on /v1/chat/completions.

    Every request is answered with `text` (default DAG_JSON), except custom_ids whose
    position is in fail (error) or truncated (finish_reason "length"). retrieve_errors:
    exceptions raised by the first calls to batches.retrieve."""

    def __init__(self, text=DAG_JSON, fail=(), truncated=(), uploaded=None, retrieve_errors=()):
        self.text, self.fail, self.truncated = text, set(fail), set(truncated)
        self.uploaded = uploaded
        self.retrieve_errors = list(retrieve_errors)
        self.submitted = 0
        self.files = SimpleNamespace(create=self._files_create, content=self._files_content)
        self.batches = SimpleNamespace(create=self._batches_create, retrieve=self._batches_retrieve)

    def _files_create(self, file, purpose):
        self.uploaded = file[1].decode("utf-8")
        return SimpleNamespace(id="file-in")

    def _batch(self, status):
        counts = SimpleNamespace(completed=1, failed=0, total=1)
        return SimpleNamespace(id="batch-1", status=status, request_counts=counts,
                               output_file_id="file-out", error_file_id=None)

    def _batches_create(self, **kw):
        self.submitted += 1
        self.batch_kwargs = kw
        return self._batch("in_progress")

    def _batches_retrieve(self, batch_id):
        if self.retrieve_errors:
            raise self.retrieve_errors.pop(0)
        return self._batch("completed")

    def _files_content(self, file_id):
        lines = []
        for line in self.uploaded.splitlines():
            cid = json.loads(line)["custom_id"]
            pos = int(cid.split("-")[0])
            if pos in self.fail:
                lines.append(json.dumps({"custom_id": cid, "response": None, "error": {"message": "boom"}}))
                continue
            finish = "length" if pos in self.truncated else "stop"
            body = {"choices": [{"index": 0, "finish_reason": finish,
                                 "message": {"role": "assistant", "content": self.text, "refusal": None}}]}
            lines.append(json.dumps({"custom_id": cid, "response": {"status_code": 200, "body": body}, "error": None}))
        return SimpleNamespace(text="\n".join(lines))


@pytest.fixture
def fake_client():
    return make_client
