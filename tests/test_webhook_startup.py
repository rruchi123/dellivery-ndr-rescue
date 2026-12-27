from __future__ import annotations

from types import SimpleNamespace

import pytest

from backend import main


@pytest.mark.asyncio
@pytest.mark.parametrize(
	("app_base_url", "expected_urls"),
	[
		("https://service.example", ["https://service.example/api/webhooks/tms/hook-secret"]),
		("http://localhost:8000", []),
	],
)
async def test_startup_registers_webhook_only_for_https_and_ignores_failure(
	monkeypatch, app_base_url: str, expected_urls: list[str]
):
	settings = SimpleNamespace(
		app_base_url=app_base_url,
		webhook_secret="hook-secret",
		tms_base_url="https://fake.tms",
		tms_api_key="test-key",
		enable_background_sync=False,
	)
	requested_urls: list[str] = []

	class FailingClient:
		def __init__(self, base_url: str, api_key: str) -> None:
			pass

		async def register_webhook(self, url: str):
			requested_urls.append(url)
			raise RuntimeError("registration unavailable")

	class SessionContext:
		def __enter__(self):
			return object()

		def __exit__(self, *args):
			return False

	monkeypatch.setattr(main, "get_settings", lambda: settings)
	monkeypatch.setattr(main, "init_db", lambda: None)
	monkeypatch.setattr(main, "get_session_factory", lambda: lambda: SessionContext())
	monkeypatch.setattr(main, "ensure_seed_data", lambda db: None)
	monkeypatch.setattr(main._scheduler, "reload_from_db", lambda db: 0)
	monkeypatch.setattr(main, "TMSClient", FailingClient)

	async with main.lifespan(main.app):
		assert True

	assert requested_urls == expected_urls
