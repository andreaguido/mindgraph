"""Shared fixtures: paths and a fake OpenAI client (no network, no API key)."""

import json
from pathlib import Path
from types import SimpleNamespace

import pytest

REPO = Path(__file__).resolve().parents[1]
DEMO = REPO / "examples" / "turnover" / "agreement_demo"
EXPECTED = Path(__file__).resolve().parent / "data" / "agreement_demo_expected"

DAG_JSON = '{"nodes": [{"id": 2}, {"id": 999}], "edges": [{"source": 2, "target": 999}]}'


class FakeResponses:
    """client.responses.create: returns queued outputs, records every request."""

    def __init__(self, outputs):
        self.outputs = list(outputs)
        self.requests = []

    def create(self, **req):
        self.requests.append(req)
        status, text = self.outputs.pop(0)
        return SimpleNamespace(status=status, output_text=text)


class FakeBatchClient:
    """files/batches endpoints of the Batch API; answers every request with DAG_JSON."""

    def __init__(self, fail_ids=()):
        self.uploaded = None
        self.fail_ids = set(fail_ids)
        self.files = SimpleNamespace(create=self._files_create, content=self._files_content)
        self.batches = SimpleNamespace(create=self._batches_create, retrieve=self._batches_retrieve)

    def _files_create(self, file, purpose):
        self.uploaded = file[1].decode("utf-8")
        return SimpleNamespace(id="file-in")

    def _batch(self, status):
        counts = SimpleNamespace(completed=1, failed=0, total=1)
        return SimpleNamespace(id="batch-1", status=status, request_counts=counts, output_file_id="file-out")

    def _batches_create(self, **kw):
        self.batch_kwargs = kw
        return self._batch("in_progress")

    def _batches_retrieve(self, batch_id):
        return self._batch("completed")

    def _files_content(self, file_id):
        lines = []
        for line in self.uploaded.splitlines():
            cid = json.loads(line)["custom_id"]
            if cid in self.fail_ids:
                lines.append(json.dumps({"custom_id": cid, "error": {"message": "boom"}}))
            else:
                body = {"choices": [{"message": {"content": DAG_JSON}}]}
                lines.append(json.dumps({"custom_id": cid, "response": {"body": body}}))
        return SimpleNamespace(text="\n".join(lines))


@pytest.fixture
def fake_client():
    def make(outputs):
        responses = FakeResponses(outputs)
        return SimpleNamespace(responses=responses)
    return make
