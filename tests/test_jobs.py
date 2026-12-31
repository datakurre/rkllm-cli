from fastapi.testclient import TestClient
from rkllm.config import load_serve_config
from rkllm.jobs import ChatJob
from rkllm.jobs import ChatJobManager
from rkllm.monitor import MemoryInfo
from rkllm.monitor import NpuInfo
from rkllm.monitor import render_dashboard
from rkllm.monitor import Snapshot
from rkllm.RKLLM import RKLLM
from rkllm.server import create_app
from rkllm.server import RKLLMServerEngine
from rkllm.server import ServerConfig
from test_server import MockStreamingRKLLMLib
import asyncio
import httpx
import json
import pytest
import threading
import time


class _GatedMockRKLLMLib(MockStreamingRKLLMLib):
    """Mock RKLLM lib that can pause inside _run on a threading.Event for queue tests."""

    def __init__(self, responses, *, gate_on_calls: set[int] | None = None, **kwargs):
        super().__init__(responses, **kwargs)
        self.gate_on_calls = set(gate_on_calls or set())
        self.started_events: dict[int, threading.Event] = {
            i: threading.Event() for i in range(len(responses) + 4)
        }
        self.release_events: dict[int, threading.Event] = {
            i: threading.Event() for i in range(len(responses) + 4)
        }

    def _run(self, handle, inp_ptr, infer_ptr, userdata):
        call_num = self._call_index
        ev = self.started_events.get(call_num)
        if ev is not None:
            ev.set()
        if call_num in self.gate_on_calls:
            rel = self.release_events[call_num]
            while not rel.is_set() and not self._abort_flag.is_set():
                rel.wait(timeout=0.02)
        return super()._run(handle, inp_ptr, infer_ptr, userdata)


def _make_engine(
    tmp_path,
    lib,
    *,
    api_key: str | None = None,
    max_queued_jobs: int = 16,
    jobs_dir=None,
):
    model = RKLLM("/fake/qwen3.5-4b.rkllm", rkllm_lib=lib)
    cfg = ServerConfig(
        model_path="/fake/qwen3.5-4b.rkllm",
        model_name="qwen3.5-4b",
        chat_template="chatml",
        api_key=api_key,
        jobs_dir=str(jobs_dir or (tmp_path / "jobs")),
        max_queued_jobs=max_queued_jobs,
        auto_prompt_cache=False,
    )
    return RKLLMServerEngine(cfg, model=model)


def _wait_for_job_terminal(client: TestClient, job_id: str, headers=None, timeout=5.0):
    deadline = time.monotonic() + timeout
    last = None
    while time.monotonic() < deadline:
        resp = client.get(f"/v1/chat/jobs/{job_id}", headers=headers or {})
        assert resp.status_code == 200
        last = resp.json()
        if last["status"] in ("completed", "failed", "cancelled"):
            return last
        time.sleep(0.02)
    raise AssertionError(f"Job {job_id} did not finish in time; last={last}")


def test_async_job_completes_while_client_offline_with_thinking_and_tools(tmp_path):
    lib = MockStreamingRKLLMLib(
        responses=[
            [
                b"step 1</think>",
                b"Checking now.",
                b"<tool_call><function=run_python><parameter=code>print(1+1)</parameter></function></tool_call>",
            ]
        ],
        chunk_delay=0.01,
    )
    engine = _make_engine(tmp_path, lib)
    app = create_app(engine)

    with TestClient(app) as client:
        # Submit job and never open SSE stream (simulates client going offline immediately)
        resp = client.post(
            "/v1/chat/jobs",
            json={
                "model": "qwen3.5-4b",
                "messages": [{"role": "user", "content": "Compute 1+1"}],
                "tools": [
                    {
                        "type": "function",
                        "function": {
                            "name": "run_python",
                            "parameters": {"type": "object"},
                        },
                    }
                ],
                "enable_thinking": True,
                "client_request_id": "conv-1-msg-2",
            },
        )
        assert resp.status_code == 202
        body = resp.json()
        job_id = body["job_id"]
        assert job_id.startswith("job_")
        assert resp.headers["location"] == f"/v1/chat/jobs/{job_id}"

        # Idempotent retry with same client_request_id returns the same job
        dup = client.post(
            "/v1/chat/jobs",
            json={
                "model": "qwen3.5-4b",
                "messages": [{"role": "user", "content": "Compute 1+1"}],
                "client_request_id": "conv-1-msg-2",
            },
        )
        assert dup.status_code in (200, 202)
        assert dup.json()["job_id"] == job_id

        done = _wait_for_job_terminal(client, job_id)
        assert done["status"] == "completed"
        assert done["reasoning_content"] == "step 1"
        assert done["content"] == "Checking now."
        assert len(done["tool_calls"]) == 1
        assert done["tool_calls"][0]["function"]["name"] == "run_python"
        assert done["finish_reason"] == "tool_calls"
        assert done["usage"]["completion_tokens"] > 0
        assert len(lib.runs) == 1  # idempotent duplicate did not re-run

        # Reconnecting to /events after completion yields snapshot + [DONE]
        sse = client.get(f"/v1/chat/jobs/{job_id}/events?after=0")
        assert sse.status_code == 200
        lines = [
            ln[5:].strip() for ln in sse.text.splitlines() if ln.startswith("data:")
        ]
        assert lines[-1] == "[DONE]"
        snap_ev = json.loads(lines[0])
        assert snap_ev["type"] == "snapshot"
        assert snap_ev["job"]["status"] == "completed"
        assert snap_ev["job"]["content"] == "Checking now."


def test_chat_completions_background_flag(tmp_path):
    lib = MockStreamingRKLLMLib(responses=[[b"Background ", b"answer."]])
    engine = _make_engine(tmp_path, lib)
    app = create_app(engine)

    with TestClient(app) as client:
        resp = client.post(
            "/v1/chat/completions",
            json={
                "model": "qwen3.5-4b",
                "messages": [{"role": "user", "content": "Hello"}],
                "background": True,
            },
        )
        assert resp.status_code == 202
        job_id = resp.json()["job_id"]
        assert resp.headers["location"] == f"/v1/chat/jobs/{job_id}"
        done = _wait_for_job_terminal(client, job_id)
        assert done["status"] == "completed"
        assert done["content"] == "Background answer."


def test_health_exposes_live_queue_depth_and_order_without_leaking_prompts(tmp_path):
    lib = _GatedMockRKLLMLib(
        responses=[[b"first"], [b"second"], [b"third"]],
        gate_on_calls={0},
    )
    engine = _make_engine(tmp_path, lib)
    app = create_app(engine)

    async def scenario():
        transport = httpx.ASGITransport(app=app)
        async with httpx.AsyncClient(
            transport=transport, base_url="http://testserver"
        ) as client:
            # Start a slow sync request (simulating an external harness hogging the NPU)
            sync_task = asyncio.create_task(
                client.post(
                    "/v1/chat/completions",
                    json={
                        "model": "qwen3.5-4b",
                        "messages": [{"role": "user", "content": "SECRET_PROMPT_A"}],
                    },
                )
            )
            # Wait until sync request enters the NPU
            for _ in range(100):
                if lib.started_events[0].is_set():
                    break
                await asyncio.sleep(0.01)
            assert lib.started_events[0].is_set()

            # Submit two async jobs behind the slow sync request
            r1 = await client.post(
                "/v1/chat/jobs",
                json={
                    "model": "qwen3.5-4b",
                    "messages": [{"role": "user", "content": "SECRET_PROMPT_B"}],
                },
            )
            r2 = await client.post(
                "/v1/chat/jobs",
                json={
                    "model": "qwen3.5-4b",
                    "messages": [{"role": "user", "content": "SECRET_PROMPT_C"}],
                },
            )
            assert r1.status_code == 202
            assert r2.status_code == 202
            j1 = r1.json()
            j2 = r2.json()
            assert j1["queue_position"] == 1
            assert j2["queue_position"] == 2

            # Inspect /health while queue is backed up
            health_resp = await client.get("/health")
            assert health_resp.status_code == 200
            h = health_resp.json()
            raw_health_str = json.dumps(h)
            assert "SECRET_PROMPT" not in raw_health_str
            assert j1["job_id"] not in raw_health_str
            assert h["busy"] is True
            assert h["queued"] == 2
            assert h["async_jobs"] is True
            q = h["queue"]
            assert q["depth"] == 2
            assert q["active"]["kind"] == "chat"
            assert q["active"]["async"] is False
            assert len(q["items"]) == 2
            assert q["items"][0]["position"] == 1
            assert q["items"][0]["async"] is True
            assert q["items"][1]["position"] == 2

            # Cancel the second queued job BEFORE it ever touches the NPU
            cancel_r = await client.post(f"/v1/chat/jobs/{j2['job_id']}/cancel")
            assert cancel_r.status_code == 200
            assert cancel_r.json()["status"] == "cancelled"

            h_after_cancel = (await client.get("/health")).json()
            assert h_after_cancel["queued"] == 1
            assert h_after_cancel["queue"]["depth"] == 1

            # Release the slow sync request so job 1 executes
            lib.release_events[0].set()
            sync_resp = await sync_task
            assert sync_resp.status_code == 200
            assert sync_resp.json()["choices"][0]["message"]["content"] == "first"

            # Wait for job 1 to finish
            for _ in range(100):
                st = (await client.get(f"/v1/chat/jobs/{j1['job_id']}")).json()
                if st["status"] == "completed":
                    break
                await asyncio.sleep(0.02)
            assert st["status"] == "completed"
            assert st["content"] == "second"
            assert lib.max_concurrent_runs == 1
            assert len(lib.runs) == 2  # cancelled job 2 never ran on NPU!

    asyncio.run(scenario())


def test_disconnecting_from_job_events_does_not_abort_and_supports_resume(tmp_path):
    lib = MockStreamingRKLLMLib(
        responses=[[b"One ", b"two ", b"three ", b"four."]],
        chunk_delay=0.04,
    )
    engine = _make_engine(tmp_path, lib)
    app = create_app(engine)

    async def scenario():
        transport = httpx.ASGITransport(app=app)
        async with httpx.AsyncClient(
            transport=transport, base_url="http://testserver"
        ) as client:
            r = await client.post(
                "/v1/chat/jobs",
                json={
                    "model": "qwen3.5-4b",
                    "messages": [{"role": "user", "content": "Count"}],
                },
            )
            job_id = r.json()["job_id"]

            # Connect to events, read first event, then disconnect abruptly!
            seen_seq = 0
            async with client.stream(
                "GET", f"/v1/chat/jobs/{job_id}/events?after=0"
            ) as stream:
                async for line in stream.aiter_lines():
                    if not line.startswith("data:"):
                        continue
                    data = line[5:].strip()
                    if not data or data == "[DONE]":
                        continue
                    ev = json.loads(data)
                    if ev["type"] == "delta":
                        seen_seq = ev["seq"]
                        break  # Simulate mobile disconnect mid-stream

            # Wait for job to finish on server while client is disconnected
            for _ in range(100):
                st = (await client.get(f"/v1/chat/jobs/{job_id}")).json()
                if st["status"] == "completed":
                    break
                await asyncio.sleep(0.02)
            assert st["status"] == "completed"
            assert st["content"] == "One two three four."
            assert lib.aborted == 0  # Disconnecting SSE must NEVER abort async job!

            # Reconnect with after=seen_seq to verify clean terminal catch-up
            resumed = await client.get(
                f"/v1/chat/jobs/{job_id}/events?after={seen_seq}"
            )
            assert resumed.status_code == 200
            events = [
                json.loads(ln[5:].strip())
                for ln in resumed.text.splitlines()
                if ln.startswith("data:") and ln[5:].strip() not in ("", "[DONE]")
            ]
            assert any(
                e["type"] == "snapshot" and e["job"]["content"] == "One two three four."
                for e in events
            )

    asyncio.run(scenario())


def test_cancel_running_async_job_aborts_npu_cleanly(tmp_path):
    lib = _GatedMockRKLLMLib(
        responses=[[b"a", b"b", b"c", b"d"]],
        gate_on_calls={0},
    )
    engine = _make_engine(tmp_path, lib)
    app = create_app(engine)

    async def scenario():
        transport = httpx.ASGITransport(app=app)
        async with httpx.AsyncClient(
            transport=transport, base_url="http://testserver"
        ) as client:
            r = await client.post(
                "/v1/chat/jobs",
                json={
                    "model": "qwen3.5-4b",
                    "messages": [{"role": "user", "content": "Long task"}],
                },
            )
            job_id = r.json()["job_id"]
            for _ in range(100):
                if lib.started_events[0].is_set():
                    break
                await asyncio.sleep(0.01)
            assert lib.started_events[0].is_set()

            c = await client.post(f"/v1/chat/jobs/{job_id}/cancel")
            assert c.status_code == 200

            for _ in range(100):
                st = (await client.get(f"/v1/chat/jobs/{job_id}")).json()
                if st["status"] == "cancelled":
                    break
                await asyncio.sleep(0.02)
            assert st["status"] == "cancelled"
            assert lib.aborted >= 1

    asyncio.run(scenario())


def test_job_persistence_across_restart_and_queue_limits(tmp_path):
    jobs_dir = tmp_path / "jobs"
    mgr1 = ChatJobManager(jobs_dir=jobs_dir, max_queued_jobs=2)
    j_done, _ = mgr1.create_job(model="qwen3.5-4b", client_request_id="req-done")
    mgr1.append_delta(j_done, content="Persisted answer")
    mgr1.finish_completed(
        j_done,
        finish_reason="stop",
        usage={"prompt_tokens": 10, "completion_tokens": 2, "total_tokens": 12},
    )
    j_inflight, _ = mgr1.create_job(model="qwen3.5-4b")
    j_queued, _ = mgr1.create_job(model="qwen3.5-4b")

    # Queue is full (2 active jobs)
    with pytest.raises(Exception, match="queue is full"):
        mgr1.create_job(model="qwen3.5-4b")

    # Simulated server restart loads completed result and marks unfinished jobs failed
    mgr2 = ChatJobManager(jobs_dir=jobs_dir)
    loaded_done = mgr2.get(j_done.job_id)
    assert loaded_done is not None
    assert loaded_done.status == "completed"
    assert loaded_done.content == "Persisted answer"

    loaded_inflight = mgr2.get(j_inflight.job_id)
    assert loaded_inflight is not None
    assert loaded_inflight.status == "failed"
    assert loaded_inflight.error["code"] == "server_restarted"

    loaded_queued = mgr2.get(j_queued.job_id)
    assert loaded_queued is not None
    assert loaded_queued.status == "failed"


def test_jobs_security_auth_same_origin_cors_and_summary_redaction(tmp_path):
    lib = MockStreamingRKLLMLib(responses=[[b"Top secret reply"]])
    engine = _make_engine(tmp_path, lib, api_key="secret-token")
    app = create_app(engine)

    with TestClient(app) as client:
        # Missing auth -> 401
        r_unauth = client.post(
            "/v1/chat/jobs",
            json={"messages": [{"role": "user", "content": "hi"}]},
        )
        assert r_unauth.status_code == 401

        auth_hdrs = {"Authorization": "Bearer secret-token"}

        # Cross-site browser request -> 403
        r_xsite = client.post(
            "/v1/chat/jobs",
            json={"messages": [{"role": "user", "content": "hi"}]},
            headers={**auth_hdrs, "Sec-Fetch-Site": "cross-site"},
        )
        assert r_xsite.status_code == 403

        # Cross-origin browser request -> 403 and NO wildcard CORS header
        r_xorig = client.get(
            "/v1/chat/jobs",
            headers={**auth_hdrs, "Origin": "https://evil.example"},
        )
        assert r_xorig.status_code == 403
        assert "access-control-allow-origin" not in {
            k.lower() for k in r_xorig.headers.keys()
        }

        # Valid request succeeds
        r_ok = client.post(
            "/v1/chat/jobs",
            json={"messages": [{"role": "user", "content": "hi"}]},
            headers=auth_hdrs,
        )
        assert r_ok.status_code == 202
        job_id = r_ok.json()["job_id"]
        done = _wait_for_job_terminal(client, job_id, headers=auth_hdrs)
        assert done["content"] == "Top secret reply"

        # List endpoint returns metadata only (no raw response content)
        r_list = client.get("/v1/chat/jobs", headers=auth_hdrs)
        assert r_list.status_code == 200
        list_data = r_list.json()["data"]
        assert len(list_data) == 1
        assert "content" not in list_data[0]
        assert list_data[0]["content_chars"] == len("Top secret reply")

        # Delete terminal job works
        r_del = client.delete(f"/v1/chat/jobs/{job_id}", headers=auth_hdrs)
        assert r_del.status_code == 200
        assert (
            client.get(f"/v1/chat/jobs/{job_id}", headers=auth_hdrs).status_code == 404
        )


def test_config_and_monitor_queue_extensions(tmp_path):
    cfg_path = tmp_path / "rkllm.toml"
    cfg_path.write_text(
        """
[server]
jobs_dir = "./custom-jobs"
jobs_max_count = 42
jobs_ttl_seconds = 3600
max_queued_jobs = 8

[models.qwen]
model = "./qwen.rkllm"
""",
        encoding="utf-8",
    )
    loaded = load_serve_config(cfg_path)
    assert loaded.jobs_dir == str((tmp_path / "custom-jobs").resolve())
    assert loaded.jobs_max_count == 42
    assert loaded.jobs_ttl_seconds == 3600
    assert loaded.max_queued_jobs == 8

    snap = Snapshot(
        hostname="mind2",
        timestamp="12:00:00",
        uptime_s=120.0,
        load_avg=(0.5, 0.4, 0.3),
        memory=MemoryInfo(total_kb=16_000_000, available_kb=8_000_000),
        cpu_percent=20.0,
        npu=NpuInfo(),
        thermals=[],
        processes=[],
        server_health={
            "model": "qwen",
            "busy": True,
            "queued": 3,
            "queue": {"depth": 3, "oldest_wait_ms": 14500.0},
            "max_context_len": 8192,
            "chat_template": "chatml",
            "checkpoint": True,
            "webui": True,
        },
    )
    rendered = render_dashboard(snap, color=False)
    assert "queued=3 (wait 14.5s)" in rendered


def test_chat_job_manager_ttl_cleanup_terminal_and_awaiting_tool(tmp_path):
    mgr = ChatJobManager(
        jobs_dir=tmp_path / "jobs",
        max_jobs=20,
        ttl_seconds=120.0,
        persist_to_disk=True,
    )
    job_done, _ = mgr.create_job(
        model="qwen",
        client_request_id="req-done",
        request_payload={"messages": [{"role": "user", "content": "secret prompt"}]},
    )
    mgr.finish_completed(job_done, finish_reason="stop", usage={"total_tokens": 5})

    job_tool, _ = mgr.create_job(
        model="qwen",
        client_request_id="req-tool",
        request_payload={"messages": [{"role": "user", "content": "tool prompt"}]},
    )
    mgr.suspend_for_tool(job_tool)
    assert job_tool.status == "awaiting_client_tool"

    # Before TTL elapses, both remain
    assert mgr.cleanup(now=time.time() + 30.0) == 0
    assert mgr.get(job_done.job_id) is not None
    assert mgr.get(job_tool.job_id) is not None

    # After TTL elapses, both terminal AND abandoned awaiting_client_tool jobs are removed from RAM & SQLite
    evicted = mgr.cleanup(now=time.time() + 300.0)
    assert evicted == 2
    assert mgr.get(job_done.job_id) is None
    assert mgr.get(job_tool.job_id) is None
    assert mgr.list_jobs() == []


def test_chat_job_manager_server_tool_turns_persisted(tmp_path):
    jobs_dir = tmp_path / "jobs"
    mgr = ChatJobManager(jobs_dir=jobs_dir, persist_to_disk=True)
    job, created = mgr.create_job(
        model="qwen",
        client_request_id="req-turns-1",
        request_payload={"messages": [{"role": "user", "content": "Search"}]},
    )
    assert created is True
    mgr.append_delta(
        job,
        content="Let me search.",
        reasoning_content="Need search",
        tool_calls=[
            {
                "id": "call_0",
                "type": "function",
                "function": {"name": "web_search", "arguments": '{"query":"rk3588"}'},
            }
        ],
    )
    turn = mgr.commit_server_tool_turn(
        job,
        tool_results=[
            {
                "tool_call_id": "call_0",
                "name": "web_search",
                "ok": True,
                "output": "<untrusted_web_search>ok</untrusted_web_search>",
                "rendered_with": "ddg",
            }
        ],
        usage={"prompt_tokens": 10, "completion_tokens": 5, "total_tokens": 15},
        elapsed_ms=120,
    )
    assert turn["tool_results"][0]["name"] == "web_search"
    assert job.content == ""
    assert job.reasoning_content == ""
    assert job.tool_calls == []
    assert len(job.turns) == 1

    need_snap, replay = mgr.get_replay_plan(job, 1)
    assert need_snap is False
    assert any(ev.get("type") == "tool_turn" for ev in replay)

    mgr.append_delta(job, content="Final answer.")
    mgr.finish_completed(job, finish_reason="stop", usage={"total_tokens": 20})
    mgr.close()

    mgr2 = ChatJobManager(jobs_dir=jobs_dir, persist_to_disk=True)
    reloaded = mgr2.get(job.job_id)
    assert reloaded is not None
    assert reloaded.content == "Final answer."
    assert len(reloaded.turns) == 1
    assert reloaded.turns[0]["content"] == "Let me search."
    assert reloaded.turns[0]["tool_calls"][0]["function"]["name"] == "web_search"
    mgr2.close()
