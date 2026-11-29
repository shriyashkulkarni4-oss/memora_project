"""Admin persona and user-management API tests."""

import base64
from pathlib import Path

import pytest
from httpx import AsyncClient
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from app.ai.gateway import AIGateway
from app.api.v1 import admin as admin_api
from app.config import Settings, get_settings
from app.models import (
    AdminAnalysisAction,
    AIRun,
    Item,
    ProcessingJob,
    ProcessingStatus,
)
from tests.conftest import FakeStorage

PASSWORD = "correct-horse-battery"
pytestmark = pytest.mark.asyncio
PNG_1X1 = base64.b64decode(
    "iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAQAAAC1HAwCAAAAC0lEQVR42mNk+A8AAQUBAScY42YAAAAASUVORK5CYII="
)


async def test_ai_provider_health_is_admin_only_and_content_free(
    api_client: tuple[AsyncClient, FakeStorage], monkeypatch: pytest.MonkeyPatch
) -> None:
    client, _storage = api_client
    _admin, admin_headers = await register_and_login(client, "health-admin@example.com")
    _user, user_headers = await register_and_login(client, "health-user@example.com")
    monkeypatch.setattr(admin_api, "build_ai_gateway", lambda _settings: AIGateway([]))

    denied = await client.get("/api/v1/admin/ai/providers/health", headers=user_headers)
    allowed = await client.get(
        "/api/v1/admin/ai/providers/health", headers=admin_headers
    )

    assert denied.status_code == 403
    assert allowed.status_code == 200
    assert allowed.json() == []


async def test_ai_configuration_is_admin_only_and_redacts_secrets(
    api_client: tuple[AsyncClient, FakeStorage], monkeypatch: pytest.MonkeyPatch
) -> None:
    client, _storage = api_client
    _admin, admin_headers = await register_and_login(client, "config-admin@example.com")
    _user, user_headers = await register_and_login(client, "config-user@example.com")
    secret = "credential-must-never-appear"
    settings = Settings(
        database_url="sqlite+aiosqlite://",
        openrouter_enabled=True,
        openrouter_api_key=secret,
        openrouter_model="vendor/model",
        ai_enrichment_route="openrouter:vendor/model",
        ai_external_content_allowed=True,
        ai_allowed_external_providers=["openrouter"],
    )
    monkeypatch.setattr(admin_api, "get_settings", lambda: settings)

    denied = await client.get("/api/v1/admin/ai/config", headers=user_headers)
    allowed = await client.get("/api/v1/admin/ai/config", headers=admin_headers)

    assert denied.status_code == 403
    assert allowed.status_code == 200
    body = allowed.json()
    assert body["tasks"]["enrichment"]["primary"] == "openrouter:vendor/model"
    assert (
        next(
            provider
            for provider in body["providers"]
            if provider["provider"] == "openrouter"
        )["credential_configured"]
        is True
    )
    assert secret not in allowed.text


async def test_admin_ai_runs_contract_contains_only_audit_metadata(
    api_client_with_db: tuple[
        AsyncClient, FakeStorage, async_sessionmaker[AsyncSession]
    ],
) -> None:
    client, _storage, session_factory = api_client_with_db
    admin, headers = await register_and_login(client, "runs-admin@example.com")
    async with session_factory() as session:
        session.add(
            AIRun(
                user_id=admin["id"],
                item_id=None,
                analysis_version=1,
                task="enrichment",
                provider="openrouter",
                requested_model="approved-alias",
                resolved_model="vendor/model",
                content_hash="a" * 64,
                status="completed",
                total_tokens=12,
                fallback_chain=["ollama", "openrouter"],
            )
        )
        await session.commit()

    response = await client.get("/api/v1/admin/ai/runs", headers=headers)

    assert response.status_code == 200
    assert response.json()["runs"][0]["provider"] == "openrouter"
    assert response.json()["runs"][0]["content_hash"] == "a" * 64
    assert "raw_prompt" not in response.text.lower()
    assert "raw_response" not in response.text.lower()


async def register_and_login(
    client: AsyncClient, email: str
) -> tuple[dict[str, object], dict[str, str]]:
    registration = await client.post(
        "/api/v1/auth/register",
        json={"email": email, "password": PASSWORD, "name": email.split("@")[0]},
    )
    assert registration.status_code == 201, registration.text
    login = await client.post(
        "/api/v1/auth/login", json={"email": email, "password": PASSWORD}
    )
    assert login.status_code == 200, login.text
    return registration.json(), {
        "Authorization": f"Bearer {login.json()['access_token']}"
    }


async def test_admin_persona_manages_user_access_and_deletion(
    api_client: tuple[AsyncClient, FakeStorage],
) -> None:
    client, storage = api_client
    admin, admin_headers = await register_and_login(client, "admin@example.com")
    user, user_headers = await register_and_login(client, "member@example.com")

    assert admin["role"] == "admin"
    assert user["role"] == "user"
    assert (
        await client.get("/api/v1/admin/dashboard", headers=user_headers)
    ).status_code == 403

    screenshot = await client.post(
        "/api/v1/items/screenshot",
        data={"title": "Managed user asset", "tags": "admin-test"},
        files={"file": ("capture.png", PNG_1X1, "image/png")},
        headers=user_headers,
    )
    assert screenshot.status_code == 201, screenshot.text

    dashboard = await client.get("/api/v1/admin/dashboard", headers=admin_headers)
    assert dashboard.status_code == 200
    dashboard_body = dashboard.json()
    assert dashboard_body["users_total"] == 2
    assert dashboard_body["active_users"] == 2
    assert dashboard_body["admin_users"] == 1
    assert dashboard_body["items_total"] == 1
    assert dashboard_body["assets_total"] == 1
    assert dashboard_body["processing_pending"] == 1

    users = await client.get("/api/v1/admin/users", headers=admin_headers)
    assert users.status_code == 200
    managed = next(
        record for record in users.json()["users"] if record["id"] == user["id"]
    )
    assert managed["item_count"] == 1
    assert managed["asset_count"] == 1
    assert managed["storage_bytes"] > 0

    self_disable = await client.patch(
        f"/api/v1/admin/users/{admin['id']}",
        json={"is_active": False},
        headers=admin_headers,
    )
    assert self_disable.status_code == 400

    disabled = await client.patch(
        f"/api/v1/admin/users/{user['id']}",
        json={"is_active": False},
        headers=admin_headers,
    )
    assert disabled.status_code == 200
    assert disabled.json()["is_active"] is False
    assert (
        await client.get("/api/v1/auth/me", headers=user_headers)
    ).status_code == 401
    blocked_login = await client.post(
        "/api/v1/auth/login",
        json={"email": "member@example.com", "password": PASSWORD},
    )
    assert blocked_login.status_code == 401

    enabled = await client.patch(
        f"/api/v1/admin/users/{user['id']}",
        json={"is_active": True},
        headers=admin_headers,
    )
    assert enabled.status_code == 200
    assert enabled.json()["is_active"] is True

    deleted = await client.delete(
        f"/api/v1/admin/users/{user['id']}", headers=admin_headers
    )
    assert deleted.status_code == 204
    assert storage.deleted
    remaining = await client.get("/api/v1/admin/users", headers=admin_headers)
    assert {record["id"] for record in remaining.json()["users"]} == {admin["id"]}


async def test_admin_backup_status_is_fail_closed(
    api_client: tuple[AsyncClient, FakeStorage],
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
) -> None:
    client, _storage = api_client
    _admin, admin_headers = await register_and_login(client, "backup-admin@example.com")
    monkeypatch.setenv("BACKUP_ROOT", str(tmp_path / "backups"))
    monkeypatch.delenv("ADMIN_BACKUP_COMMAND", raising=False)
    get_settings.cache_clear()


async def test_admin_processing_queue_lists_and_retries_failed_jobs(
    api_client_with_db: tuple[
        AsyncClient, FakeStorage, async_sessionmaker[AsyncSession]
    ],
) -> None:
    client, _storage, session_factory = api_client_with_db
    _admin, admin_headers = await register_and_login(client, "queue-admin@example.com")
    _user, user_headers = await register_and_login(client, "queue-user@example.com")

    captured = await client.post(
        "/api/v1/items",
        json={
            "type": "link",
            "url": "https://example.com/retry-me",
            "title": "Retry Me",
        },
        headers=user_headers,
    )
    assert captured.status_code == 201, captured.text
    item_id = captured.json()["id"]

    async with session_factory() as session:
        job = await session.scalar(
            select(ProcessingJob).where(ProcessingJob.item_id == item_id)
        )
        item = await session.get(Item, item_id)
        assert job and item
        job.status = "failed"
        job.attempts = job.max_attempts
        job.last_error = "metadata fetch timed out"
        item.processing_status = ProcessingStatus.FAILED
        item.processing_error = job.last_error
        await session.commit()

    forbidden = await client.get("/api/v1/admin/processing/jobs", headers=user_headers)
    assert forbidden.status_code == 403

    failed_jobs = await client.get(
        "/api/v1/admin/processing/jobs?status=failed", headers=admin_headers
    )
    assert failed_jobs.status_code == 200, failed_jobs.text
    body = failed_jobs.json()
    assert body["total"] == 1
    record = body["jobs"][0]
    assert record["item_id"] == item_id
    assert record["item_title"] == "Retry Me"
    assert record["item_type"] == "link"
    assert record["item_processing_status"] == "failed"
    assert record["analysis_version"] == 1
    assert record["execution_backend"] == "database"
    assert record["reason"] == "capture"
    assert record["user_email"] == "queue-user@example.com"
    assert record["last_error"] == "metadata fetch timed out"

    retried = await client.post(
        f"/api/v1/admin/processing/jobs/{record['id']}/retry",
        json={"confirmation": "RETRY"},
        headers=admin_headers,
    )
    assert retried.status_code == 200, retried.text
    retry_body = retried.json()
    assert retry_body["item_id"] == item_id
    assert retry_body["status"] == "pending"
    assert retry_body["attempts"] == 0

    duplicate = await client.post(
        f"/api/v1/admin/processing/jobs/{record['id']}/retry",
        json={"confirmation": "RETRY"},
        headers=admin_headers,
    )
    assert duplicate.status_code == 200
    assert duplicate.json()["id"] == retry_body["id"]

    async with session_factory() as session:
        audit_records = list(await session.scalars(select(AdminAnalysisAction)))
        assert len(audit_records) == 1
        assert audit_records[0].action == "retry"
        assert audit_records[0].actor_user_id == _admin["id"]

    status_response = await client.get("/api/v1/admin/backup", headers=admin_headers)
    assert status_response.status_code == 200
    assert status_response.json()["configured"] is False
    assert status_response.json()["recent"] == []

    run_response = await client.post("/api/v1/admin/backup/run", headers=admin_headers)
    assert run_response.status_code == 503
    get_settings.cache_clear()


async def test_analysis_operations_are_safe_authorized_and_audited(
    api_client_with_db: tuple[
        AsyncClient, FakeStorage, async_sessionmaker[AsyncSession]
    ],
) -> None:
    client, _storage, session_factory = api_client_with_db
    admin, admin_headers = await register_and_login(
        client, "analysis-admin@example.com"
    )
    _user, user_headers = await register_and_login(client, "analysis-user@example.com")
    captured = await client.post(
        "/api/v1/items",
        json={
            "type": "link",
            "url": "https://private.example/secret-path",
            "title": "Private tenant title",
        },
        headers=user_headers,
    )
    item_id = captured.json()["id"]
    async with session_factory() as session:
        job = await session.scalar(
            select(ProcessingJob).where(ProcessingJob.item_id == item_id)
        )
        assert job
        job.last_error = "credential secret-value failed unexpectedly"
        await session.commit()
        job_id = job.id

    forbidden = await client.get(
        "/api/v1/admin/analysis/operations", headers=user_headers
    )
    assert forbidden.status_code == 403

    operations = await client.get(
        "/api/v1/admin/analysis/operations", headers=admin_headers
    )
    assert operations.status_code == 200, operations.text
    body = operations.json()
    assert body["queue_depth"] == 1
    assert body["recent_runs"][0]["item_reference"].startswith("link:")
    assert body["recent_runs"][0]["correlation_id"]
    assert body["recent_runs"][0]["error_code"] == "authentication_failed"
    assert "Private tenant title" not in operations.text
    assert "secret-value" not in operations.text
    assert "private.example" not in operations.text

    missing_confirmation = await client.post(
        f"/api/v1/admin/processing/jobs/{job_id}/cancel",
        json={"confirmation": "RETRY"},
        headers=admin_headers,
    )
    assert missing_confirmation.status_code == 400

    cancelled = await client.post(
        f"/api/v1/admin/processing/jobs/{job_id}/cancel",
        json={"confirmation": "CANCEL"},
        headers=admin_headers,
    )
    assert cancelled.status_code == 200, cancelled.text
    assert cancelled.json()["status"] == "cancelled"
    duplicate_cancel = await client.post(
        f"/api/v1/admin/processing/jobs/{job_id}/cancel",
        json={"confirmation": "CANCEL"},
        headers=admin_headers,
    )
    assert duplicate_cancel.status_code == 200

    reanalyzed = await client.post(
        f"/api/v1/admin/items/{item_id}/reanalyze",
        json={"confirmation": "REANALYZE"},
        headers=admin_headers,
    )
    assert reanalyzed.status_code == 200, reanalyzed.text
    assert reanalyzed.json()["analysis_version"] == 2
    duplicate_reanalyze = await client.post(
        f"/api/v1/admin/items/{item_id}/reanalyze",
        json={"confirmation": "REANALYZE"},
        headers=admin_headers,
    )
    assert duplicate_reanalyze.status_code == 200
    assert duplicate_reanalyze.json()["id"] == reanalyzed.json()["id"]

    async with session_factory() as session:
        audits = list(
            await session.scalars(
                select(AdminAnalysisAction).order_by(AdminAnalysisAction.created_at)
            )
        )
    assert [(record.action, record.actor_user_id) for record in audits] == [
        ("cancel", admin["id"]),
        ("reanalyze", admin["id"]),
    ]


async def test_admin_can_run_configured_backup_command(
    api_client: tuple[AsyncClient, FakeStorage],
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
) -> None:
    client, _storage = api_client
    _admin, admin_headers = await register_and_login(client, "ops-admin@example.com")
    backup_root = tmp_path / "backups"
    command = tmp_path / "backup.sh"
    command.write_text(
        "\n".join(
            [
                "#!/usr/bin/env sh",
                "set -eu",
                'DEST="$BACKUP_ROOT/20260906T000000Z"',
                'mkdir -p "$DEST/minio"',
                'printf dump > "$DEST/postgres.dump"',
                'printf sums > "$DEST/SHA256SUMS"',
                'printf "%s\\n" "$DEST"',
            ]
        ),
        encoding="utf-8",
    )
    command.chmod(0o755)
    monkeypatch.setenv("BACKUP_ROOT", str(backup_root))
    monkeypatch.setenv("ADMIN_BACKUP_COMMAND", str(command))
    get_settings.cache_clear()

    run_response = await client.post("/api/v1/admin/backup/run", headers=admin_headers)
    assert run_response.status_code == 200, run_response.text
    body = run_response.json()
    assert body["status"] == "succeeded"
    assert body["latest"]["has_postgres_dump"] is True
    assert body["latest"]["has_minio_dir"] is True
    assert body["latest"]["has_checksums"] is True

    status_response = await client.get("/api/v1/admin/backup", headers=admin_headers)
    assert status_response.status_code == 200
    assert status_response.json()["latest"]["path"].endswith("20260906T000000Z")
    get_settings.cache_clear()


async def test_admin_system_health_reports_worker_and_dependencies(
    api_client_with_db: tuple[
        AsyncClient, FakeStorage, async_sessionmaker[AsyncSession]
    ],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setenv("TEMPORAL_ENABLED", "false")
    monkeypatch.delenv("REDIS_URL", raising=False)
    get_settings.cache_clear()
    client, _storage, _session_factory = api_client_with_db
    _admin, admin_headers = await register_and_login(client, "health-admin@example.com")
    _user, user_headers = await register_and_login(client, "health-user@example.com")

    forbidden = await client.get("/api/v1/admin/system/health", headers=user_headers)
    assert forbidden.status_code == 403

    captured = await client.post(
        "/api/v1/items",
        json={
            "type": "text",
            "title": "Pending item",
            "raw_text": "hello world",
        },
        headers=user_headers,
    )
    assert captured.status_code == 201

    response = await client.get("/api/v1/admin/system/health", headers=admin_headers)
    assert response.status_code == 200, response.text
    body = response.json()
    assert body["queue_depth"] >= 1
    assert body["workers"][0]["component"] == "database_worker"
    assert isinstance(body["workers"][0]["alive"], bool)
    dep_map = {dep["name"]: dep["status"] for dep in body["dependencies"]}
    assert {"postgresql", "redis", "minio", "ollama", "temporal"}.issubset(dep_map)
    if not body["workers"][0]["alive"] and dep_map["temporal"] == "disabled":
        assert body["worker_alert"] is not None


async def test_admin_ai_budgets_runtime_switch_and_user_quota(
    api_client_with_db: tuple[
        AsyncClient, FakeStorage, async_sessionmaker[AsyncSession]
    ],
) -> None:
    client, _storage, session_factory = api_client_with_db
    _admin, admin_headers = await register_and_login(client, "budget-admin@example.com")
    user, user_headers = await register_and_login(client, "budget-user@example.com")

    forbidden = await client.get("/api/v1/admin/ai/budgets", headers=user_headers)
    assert forbidden.status_code == 403

    initial = await client.get("/api/v1/admin/ai/budgets", headers=admin_headers)
    assert initial.status_code == 200, initial.text
    assert initial.json()["provider"] == "ollama"

    switched = await client.put(
        "/api/v1/admin/ai/runtime",
        json={
            "active_preset": "gemini",
            "provider": "openai_compatible",
            "model": "gemini-2.0-flash",
            "base_url": "https://generativelanguage.googleapis.com/v1beta/openai",
            "api_key": "test-gemini-secret-key",
            "plan_name": "Google Gemini API",
            "external_content_allowed": True,
            "daily_token_budget": 100000,
            "monthly_token_budget": 1000000,
            "daily_cost_budget_usd": 5.0,
            "monthly_cost_budget_usd": 50.0,
            "per_user_daily_token_quota": 5000,
        },
        headers=admin_headers,
    )
    assert switched.status_code == 200, switched.text
    switched_body = switched.json()
    assert switched_body["active_preset"] == "gemini"
    assert switched_body["provider"] == "openai_compatible"
    assert switched_body["model"] == "gemini-2.0-flash"
    assert switched_body["api_key_configured"] is True
    assert "test-gemini-secret-key" not in switched.text
    assert switched_body["usage"]["remaining_daily_tokens"] == 100000

    quota_resp = await client.patch(
        f"/api/v1/admin/users/{user['id']}/token-limit",
        json={"daily_token_limit": 250},
        headers=admin_headers,
    )
    assert quota_resp.status_code == 200, quota_resp.text
    assert quota_resp.json()["daily_token_limit"] == 250
    assert quota_resp.json()["effective_daily_limit"] == 250
    assert quota_resp.json()["remaining_today_tokens"] == 250

    from app.ai.budgets import DatabaseBudgetGuard
    from app.ai.gateway import ProviderError, ProviderErrorCode, ProviderType

    guard = DatabaseBudgetGuard(session_factory, get_settings())
    with pytest.raises(ProviderError) as exc_info:
        await guard.reserve(
            operation_key="test-over-quota",
            user_id=user["id"],
            item_id=None,
            task="enrichment",
            provider=ProviderType.OPENAI_COMPATIBLE,
            model="gemini-2.0-flash",
            estimated_tokens=300,
        )
    assert exc_info.value.code == ProviderErrorCode.BUDGET_EXCEEDED
