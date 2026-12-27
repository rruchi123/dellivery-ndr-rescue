from __future__ import annotations

from types import SimpleNamespace

import pytest

from backend import sync
from backend.clock import Clock


@pytest.mark.asyncio
async def test_open_ndr_sync_reads_first_and_last_pages(monkeypatch):
	requested_pages: list[int] = []

	class Settings:
		tms_base_url = "https://fake.tms"

		@staticmethod
		def decrypt_secret(value: str) -> str:
			return "test-key"

	class PagedClient:
		def __init__(self, base_url: str, api_key: str) -> None:
			pass

		async def get_ndr_page(self, *, status, page, per_page, interactive):
			requested_pages.append(page)
			return {
				"data": [],
				"page": page,
				"per_page": 50,
				"total": 250,
				"next_page": page + 1 if page < 5 else None,
			}

	monkeypatch.setattr(sync, "get_settings", lambda: Settings())
	monkeypatch.setattr(sync, "TMSClient", PagedClient)

	result = await sync.sync_open_ndrs_for_tenant(
		db=None,
		tenant=SimpleNamespace(id="tenant", tms_api_key_enc="encrypted", startup_cutoff_at=None),
		clock=Clock(),
		auto_start_new=False,
		max_pages=3,
	)

	assert requested_pages == [1, 4, 5]
	assert result["fetched"] == 0
