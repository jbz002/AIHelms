"""P2-F8：机器委托开关的可写入口（改了必须触发重编译 → bump 策略版本）。

PDP 的元数据缓存键里带 policy_version，所以「改开关」必须走会 bump 版本的路径；
否则缓存会让开关改动最长 10 分钟不生效。这里断言 update_server 走到了
_sync_mcp_visibility（编译开启时它内部就是 sync_all_keys + bump）。
"""

from types import SimpleNamespace

import pytest

from api.v1.mcp import UpdateServerRequest
from services import mcp_service


class _FakeSession:
    def __init__(self):
        self.flushed = False
        self.committed = False

    async def flush(self):
        self.flushed = True

    async def commit(self):
        self.committed = True

    async def refresh(self, obj):
        return None

    async def rollback(self):
        return None


@pytest.mark.asyncio
async def test_update_server_machine_delegation_resyncs(monkeypatch):
    server = SimpleNamespace(
        id=5,
        server_name="supply_cloud",
        name="supply_cloud",
        url="http://127.0.0.1:26285/mcp",
        transport="http",
        is_published=True,
        sync_to_litellm=False,
        visibility_type="all",
        visible_department_id=None,
        is_public=False,
        public_reason=None,
        allow_machine_delegation=False,
    )
    seen: dict = {}

    async def find_by_id(session, server_id):
        return server

    async def sync_visibility(session, srv):
        seen["allow_machine_delegation"] = srv.allow_machine_delegation
        seen["synced"] = True

    async def ok(*args, **kwargs):
        return None

    monkeypatch.setattr(mcp_service.mcp_repo, "find_server_by_id", find_by_id)
    monkeypatch.setattr(mcp_service, "_sync_mcp_visibility", sync_visibility)
    monkeypatch.setattr(mcp_service, "_validate_department_visibility", ok)
    monkeypatch.setattr(mcp_service, "_validate_public_flag", ok)
    monkeypatch.setattr(mcp_service, "_serialize_server", lambda srv: {"id": srv.id})

    session = _FakeSession()
    data = await mcp_service.update_server(
        session,
        5,
        actor_id=1,
        actor_is_admin=True,
        **UpdateServerRequest(allow_machine_delegation=True).model_dump(
            exclude_none=True
        ),
    )

    assert data == {"id": 5}
    assert server.allow_machine_delegation is True
    assert seen == {"allow_machine_delegation": True, "synced": True}
    assert session.committed is True


def test_update_request_accepts_machine_delegation():
    payload = UpdateServerRequest(allow_machine_delegation=False).model_dump(
        exclude_none=True
    )
    # False 也要下发（exclude_none 不会吃掉 False，这是能关掉开关的关键）
    assert payload == {"allow_machine_delegation": False}
