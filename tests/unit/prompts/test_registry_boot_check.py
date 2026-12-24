"""The registry must serve every shipped asset before the agent takes a task (#352)."""

from __future__ import annotations

import pytest

from squadops.core import absence
from squadops.prompts import registry_check as rc
from squadops.prompts.asset_models import AssetVersionInfo
from squadops.prompts.exceptions import PromptRegistryAwayError, PromptRegistryUnavailableError

pytestmark = [pytest.mark.unit]


class _Registry:
    """A registry that serves everything except the ids it is told to lack."""

    def __init__(self, missing=()):
        self.missing = set(missing)
        self.asked: list[str] = []

    async def get_asset_version(self, asset_id):
        self.asked.append(asset_id)
        if asset_id in self.missing:
            return None
        return AssetVersionInfo(asset_id=asset_id, version="3", environment="production")

    async def resolve_system_fragment(self, *a, **k):  # pragma: no cover — port shape
        raise NotImplementedError

    async def resolve_request_template(self, *a, **k):  # pragma: no cover — port shape
        raise NotImplementedError


def test_the_shipped_inventory_is_read_from_the_package_not_typed():
    templates = rc.shipped_request_template_ids()
    assert "request.cycle_emission_retry_feedback" in templates and len(templates) >= 40
    dev = rc.shipped_fragment_ids_for_role("dev")
    assert "identity--dev" in dev and all(f.endswith("--dev") for f in dev)
    assert rc.shipped_fragment_ids_for_role("no-such-role") == []


async def test_a_registry_serving_everything_passes_and_every_shipped_asset_was_asked():
    reg = _Registry()
    n = await rc.verify_registry_serves_shipped_assets(reg, role="qa", provider="langfuse")
    assert n == len(reg.asked) == len(set(reg.asked))
    assert set(rc.shipped_request_template_ids()) <= set(reg.asked)
    assert set(rc.shipped_fragment_ids_for_role("qa")) <= set(reg.asked)


async def test_a_stale_registry_refuses_boot_naming_what_is_missing():
    """The bug this catches: an agent booting fine against a registry that lacks the
    retry-feedback template, and failing hours later at the first aimed retry."""
    reg = _Registry(missing={"request.cycle_emission_retry_feedback", "identity--dev"})
    with pytest.raises(rc.PromptRegistryStaleError) as exc:
        await rc.verify_registry_serves_shipped_assets(reg, role="dev", provider="langfuse")
    assert exc.value.missing == ["request.cycle_emission_retry_feedback", "identity--dev"]
    assert "stale" in str(exc.value) and "identity--dev" in str(exc.value)


async def test_a_fragment_another_role_ships_is_not_this_roles_problem():
    reg = _Registry(missing={"identity--dev"})
    assert await rc.verify_registry_serves_shipped_assets(reg, role="qa", provider="langfuse")


class _Restarting(_Registry):
    """A registry that gives no answer to its first ``away`` questions."""

    def __init__(self, away: float) -> None:
        super().__init__()
        self.away = away

    async def get_asset_version(self, asset_id):
        if self.away > 0:
            self.away -= 1
            raise PromptRegistryAwayError("langfuse", "connection refused")
        return await super().get_asset_version(asset_id)


async def test_a_registry_that_is_only_away_is_waited_for(monkeypatch):
    """#3819. Bug caught: an agent that starts beside a restarting LangFuse, as each does after a
    reboot, refusing to start for a stale registry."""
    monkeypatch.setattr(absence, "ASK_AGAIN_SECONDS", 0)
    reg = _Restarting(away=3)
    n = await rc.verify_registry_serves_shipped_assets(reg, role="qa", provider="langfuse")
    assert n == len(reg.asked) == len(set(reg.asked))


async def test_a_registry_that_stays_away_is_named_as_away_not_stale(monkeypatch):
    monkeypatch.setattr(absence, "ASK_AGAIN_SECONDS", 0)
    monkeypatch.setattr(rc, "GIVE_UP_SECONDS", 0)
    with pytest.raises(PromptRegistryUnavailableError) as exc:
        await rc.verify_registry_serves_shipped_assets(
            _Restarting(away=float("inf")), role="qa", provider="langfuse"
        )
    assert not isinstance(exc.value, rc.PromptRegistryStaleError)
    assert "no answer in 0 s" in str(exc.value) and "stale" not in str(exc.value)
