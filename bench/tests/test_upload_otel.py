"""upload()의 스팬 구조를 메모리 수집기로 시험. 필요: opentelemetry-sdk, otlp http 수출기(import용)."""
import sys, pathlib, json
B = pathlib.Path(__file__).resolve().parents[1]; sys.path.insert(0, str(B))
if not (B / "export.py").is_file():
    reason = "공개본에서 제외한 측정 도구나 화면 자료가 없습니다."
    if __name__ == "__main__":
        print("SKIP", reason)
        sys.exit(0)
    import pytest
    pytest.skip(reason, allow_module_level=True)
import export
from opentelemetry.sdk.trace.export import SimpleSpanProcessor
from opentelemetry.sdk.trace.export.in_memory_span_exporter import InMemorySpanExporter
import opentelemetry.exporter.otlp.proto.http.trace_exporter as te
mem = InMemorySpanExporter(); te.OTLPSpanExporter = lambda **k: mem
spans = [dict(id="r", parent=None, name="hejo.task", start=1.0, end=3.0, events=[], attrs={"openinference.span.kind": "AGENT"}),
         dict(id="r.1", parent="r", name="01 click", start=1.5, end=1.6, events=[], attrs={"openinference.span.kind": "TOOL"})]
export.upload(spans, "http://x", "skydive-trace")
out = mem.get_finished_spans(); print([s.name for s in out])
root = next(s for s in out if s.name == "hejo.task"); child = next(s for s in out if s.name == "01 click")
assert child.parent.span_id == root.context.span_id and child.context.trace_id == root.context.trace_id
assert root.resource.attributes["openinference.project.name"] == "skydive-trace"
print("PASS")
