import hashlib
import json
import xml.etree.ElementTree as ET
from urllib.parse import urlsplit

import httpx
from fastapi import APIRouter, HTTPException, Query

from src.config import settings
from src.config_validation import validate_source_url
from src.models.source import NewsSource
from src.repositories.source_repo import NewsSourceRepository
from src.services.scrawler import get_source_breaker_states
from src.services.source_adapters import RedditAdapter, resolve_source_adapter
from src.services.source_catalog import DEFAULT_SOURCES
from src.utils.errors import ConfigError

router = APIRouter()


def _repo() -> NewsSourceRepository:
    return NewsSourceRepository(settings.database_url)


def _is_valid_source_url(url: str) -> bool:
    try:
        validate_source_url(url)
        return True
    except ValueError:
        return False


def _enrich_source(row: dict, breaker_states: dict[str, dict]) -> dict:
    adapter = resolve_source_adapter(row)
    breaker = breaker_states.get(row["id"])
    return {
        **row,
        "source_type": adapter.source_type,
        "circuit_state": breaker["state"] if breaker else "closed",
    }


def _source_rows(query: str | None = None, enabled: bool | None = None) -> list[dict]:
    stored = _repo().list(query=query, enabled=enabled)
    stored_ids = {row["id"] for row in stored}
    defaults = [source.__dict__.copy() for source in DEFAULT_SOURCES if source.id not in stored_ids]
    breaker_states = get_source_breaker_states()
    rows = [_enrich_source(row, breaker_states) for row in (defaults + stored)]
    if query:
        term = query.lower()
        rows = [
            row
            for row in rows
            if term in row["name"].lower()
            or term in row["url"].lower()
            or term in (row.get("category") or "").lower()
            or term in row["source_type"].lower()
        ]
    if enabled is not None:
        rows = [row for row in rows if bool(row.get("enabled")) is enabled]
    return rows


@router.get("/api/sources")
def list_sources(query: str | None = Query(None, alias="q"), enabled: bool | None = None):
    return {"sources": _source_rows(query=query, enabled=enabled)}


@router.post("/api/sources")
def create_source(payload: dict):
    name = str(payload.get("name", "")).strip()
    url = str(payload.get("url", "")).strip()
    if not name or not _is_valid_source_url(url):
        raise ConfigError()
    source_id = hashlib.sha256(url.encode()).hexdigest()[:16]
    source = NewsSource(
        id=source_id,
        name=name,
        url=url,
        category=str(payload.get("category") or "").strip() or None,
        country=str(payload.get("country") or "VN").strip().upper(),
        city=str(payload.get("city") or "").strip() or None,
        enabled=1 if payload.get("enabled", True) else 0,
    )
    saved = _repo().save(source)
    return _enrich_source(saved, get_source_breaker_states())


@router.put("/api/sources/{source_id}")
def update_source(source_id: str, payload: dict):
    existing = _repo().get(source_id)
    if existing is None:
        existing = next(
            (source.__dict__.copy() for source in DEFAULT_SOURCES if source.id == source_id), None
        )
    if existing is None:
        raise HTTPException(status_code=404, detail="Source not found")
    url = str(payload.get("url", existing["url"])).strip()
    name = str(payload.get("name", existing["name"])).strip()
    if not name or not _is_valid_source_url(url):
        raise ConfigError()
    source = NewsSource(
        id=source_id,
        name=name,
        url=url,
        category=payload.get("category", existing["category"]),
        country=str(payload.get("country", existing["country"])).upper(),
        city=payload.get("city", existing["city"]),
        enabled=1 if payload.get("enabled", existing["enabled"]) else 0,
    )
    saved = _repo().save(source)
    return _enrich_source(saved, get_source_breaker_states())


@router.delete("/api/sources/{source_id}")
def delete_source(source_id: str):
    if not _repo().delete(source_id):
        raise HTTPException(status_code=404, detail="Source not found")
    return {"deleted": source_id}


@router.post("/api/sources/{source_id}/test")
def test_source(source_id: str):
    source = next((row for row in _source_rows() if row["id"] == source_id), None)
    if source is None:
        raise HTTPException(status_code=404, detail="Source not found")
    adapter = resolve_source_adapter(source)
    if source["url"].startswith("google-news://"):
        return {
            "source_id": source_id,
            "source_type": adapter.source_type,
            "status": "ok",
            "message": "Built-in source",
        }
    target_url = adapter.build_url(source) if hasattr(adapter, "build_url") else source["url"]
    headers = {"User-Agent": RedditAdapter.user_agent} if isinstance(adapter, RedditAdapter) else None
    try:
        response = httpx.get(target_url, timeout=10, follow_redirects=True, headers=headers)
        response.raise_for_status()
        if urlsplit(target_url).path.endswith(".json"):
            json.loads(response.text)
        else:
            ET.fromstring(response.text)
        _repo().update_status(source_id, "ok")
        return {
            "source_id": source_id,
            "source_type": adapter.source_type,
            "status": "ok",
            "message": "Valid feed",
        }
    except (httpx.HTTPError, ET.ParseError, ValueError) as exc:
        _repo().update_status(source_id, "error", str(exc))
        return {
            "source_id": source_id,
            "source_type": adapter.source_type,
            "status": "error",
            "message": "Invalid or unavailable feed",
        }
