import json
import threading
from http.server import BaseHTTPRequestHandler, HTTPServer

import pytest

from harbor_agents.telemetry import (
    Identity,
    Prices,
    TraceContext,
    attr,
    episode_attributes,
    export,
    otlp_request,
    resource,
    span,
)

TP = "00-4bf92f3577b34da6a3ce929d0e0e4736-00f067aa0ba902b7-01"


def attrs_dict(attrs):
    return {a["key"]: next(iter(a["value"].values())) for a in attrs}


def test_traceparent_parse_and_header():
    ctx = TraceContext.parse(TP)
    assert ctx == TraceContext("4bf92f3577b34da6a3ce929d0e0e4736", "00f067aa0ba902b7", True)
    assert ctx.header("1111111111111111") == "00-4bf92f3577b34da6a3ce929d0e0e4736-1111111111111111-01"
    unsampled = TraceContext.parse(TP[:-2] + "00")
    assert not unsampled.sampled and unsampled.header("2" * 16).endswith("-00")


@pytest.mark.parametrize("bad", [None, "", "garbage", "01-" + TP[3:], "00-" + "0" * 32 + "-00f067aa0ba902b7-01",
                                 "00-4bf92f3577b34da6a3ce929d0e0e4736-" + "0" * 16 + "-01"])
def test_traceparent_invalid(bad):
    assert TraceContext.parse(bad) is None


def test_from_headers_continues_or_starts():
    assert TraceContext.from_headers({"TraceParent": TP}).trace_id.startswith("4bf9")
    fresh = TraceContext.from_headers({"x": "y"})
    assert len(fresh.trace_id) == 32 and fresh.span_id == ""


def test_attr_types():
    assert attr("b", True) == {"key": "b", "value": {"boolValue": True}}
    assert attr("i", 3) == {"key": "i", "value": {"intValue": "3"}}
    assert attr("f", 0.5) == {"key": "f", "value": {"doubleValue": 0.5}}
    assert attr("s", "x") == {"key": "s", "value": {"stringValue": "x"}}


def test_resource_and_span_shape():
    res = attrs_dict(resource(Identity("harbor-claims-agent", "claims", "0.1.0", "claims-team", "pilot")))
    assert res == {"service.name": "harbor-claims-agent", "service.version": "0.1.0", "gen_ai.agent.name": "claims",
                   "harbor.agent.owner": "claims-team", "deployment.environment.name": "pilot"}
    assert "harbor.agent.owner" not in attrs_dict(resource(Identity("s", "a", "1")))
    assert "gen_ai.agent.name" not in attrs_dict(resource(Identity("harbor-agent-registry", "", "1")))
    child = span("invoke_agent claims", TraceContext.parse(TP), 1, 2, [], span_id="a" * 16)
    assert child["parentSpanId"] == "00f067aa0ba902b7" and child["status"] == {"code": 1}
    root = span("x", TraceContext.new(), 1, 2, [], ok=False, message="boom" * 200)
    assert "parentSpanId" not in root and root["status"]["code"] == 2 and len(root["status"]["message"]) == 500
    req = otlp_request([], "agent-registry", [root])
    assert req["resourceSpans"][0]["scopeSpans"][0]["spans"] == [root]


def test_prices_and_cost(tmp_path):
    path = tmp_path / "prices.json"
    path.write_text(json.dumps({"version": "2026-12", "prices": [
        {"provider": "anthropic", "model": "claude-x", "input_per_mtok": 3, "output_per_mtok": 15},
        {"provider": "SCRIPTED", "model": "*", "input_per_mtok": 0, "output_per_mtok": 0}]}))
    prices = Prices.load(path)
    assert prices.cost("ANTHROPIC", "claude-x", 1_000_000, 100_000) == 4.5
    assert prices.cost("scripted", "rules", 10, 10) == 0.0
    assert prices.cost("openai", "gpt", 1, 1) is None


def test_episode_attributes():
    prices = Prices("v1", {("ANTHROPIC", "m"): (3.0, 15.0)})
    ep = {"episode_id": "e1", "principal": "adjuster-07", "route": "claims_intake", "outcome": "finished",
          "done": True, "steps": [{}, {}], "held": [{}], "llm": {"provider": "ANTHROPIC", "model": "m"},
          "usage": {"input_tokens": 2000, "output_tokens": 100}}
    a = attrs_dict(episode_attributes(ep, prices))
    assert a["gen_ai.usage.input_tokens"] == "2000" and a["harbor.steps"] == "2" and a["harbor.held"] == "1"
    assert a["enduser.id"] == "adjuster-07" and a["harbor.cost.usd"] == 0.0075
    assert a["harbor.price_table.version"] == "v1"
    bare = attrs_dict(episode_attributes({}, prices))     # unknown model: no cost, no principal
    assert "harbor.cost.usd" not in bare and "enduser.id" not in bare and bare["harbor.done"] is False


def test_export_file_and_endpoint(tmp_path, caplog):
    received = []

    class Handler(BaseHTTPRequestHandler):
        def do_POST(self):
            received.append((self.headers["Authorization"], json.loads(self.rfile.read(int(self.headers["Content-Length"])))))
            self.send_response(200)
            self.end_headers()

        def log_message(self, *a):
            pass

    server = HTTPServer(("127.0.0.1", 0), Handler)
    threading.Thread(target=server.handle_request, daemon=True).start()
    out = tmp_path / "otel" / "spans.jsonl"
    export({"a": 1}, str(out), f"http://127.0.0.1:{server.server_port}/v1/traces", "tok")
    server.server_close()
    assert json.loads(out.read_text()) == {"a": 1}
    assert received == [("Bearer tok", {"a": 1})]
    export({"a": 1}, str(tmp_path), "http://127.0.0.1:9/v1/traces")    # a directory and a dead port: logged only
    assert "could not write spans" in caplog.text and "could not export spans" in caplog.text
