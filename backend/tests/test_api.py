"""Pruebas de todos los endpoints REST principales."""

from __future__ import annotations

from pathlib import Path

from fastapi.testclient import TestClient
from sqlalchemy import select

from app.database import SessionLocal
from app.models import Project, ProjectStatus, Scene, SceneKind, SceneStatus
from app.pipeline.deps import PipelineDeps
from app.providers.base import (
    ImageProvider,
    ImageProviderError,
    ProviderQuotaError,
)

SCRIPT = """
PROMPT: A sacred heart drawn in black ink
TEXTO: En el principio Dios creó los cielos y la tierra.

[CAPITULO: La esperanza]
PROMPT: A bright star over a stable
TEXTO: Una estrella anunció el nacimiento del Salvador.
"""


def _create_project(client: TestClient, title: str = "Piloto") -> dict:
    response = client.post(
        "/api/projects",
        json={"title": title, "script_text": SCRIPT, "pause_for_review": True},
    )
    assert response.status_code == 201, response.text
    return response.json()


def test_health_endpoint(client: TestClient) -> None:
    response = client.get("/api/health")
    assert response.status_code == 200
    payload = response.json()
    assert payload["status"] == "ok"
    assert payload["components"]["ffmpeg"]["ok"] is True
    assert payload["components"]["ffprobe"]["ok"] is True
    assert payload["components"]["database"]["ok"] is True


def test_validate_and_voices(client: TestClient) -> None:
    response = client.post(
        "/api/projects/validate",
        json={"script_text": SCRIPT},
    )
    assert response.status_code == 200
    validation = response.json()
    assert validation["scenes"] == 2
    assert validation["estimated_neurons"] == 346
    assert validation["chapters"][0]["title"] == "La esperanza"
    assert any("9.5 minutos" in warning for warning in validation["warnings"])
    voices = client.get("/api/settings/voices")
    assert voices.status_code == 200
    assert any(v["short_name"] == "es-CO-GonzaloNeural" for v in voices.json())


def test_project_crud_and_lifecycle(client: TestClient) -> None:
    created = _create_project(client)
    project_id = created["id"]
    assert created["status"] == "draft"
    assert created["scene_count"] == 0

    listing = client.get("/api/projects")
    assert listing.status_code == 200
    assert any(item["id"] == project_id for item in listing.json())

    detail = client.get(f"/api/projects/{project_id}")
    assert detail.status_code == 200
    assert len(detail.json()["deliverables"]) == 5

    updated = client.patch(
        f"/api/projects/{project_id}", json={"title": "Piloto actualizado"}
    )
    assert updated.status_code == 200
    assert updated.json()["title"] == "Piloto actualizado"

    validated = client.post(f"/api/projects/{project_id}/validate")
    assert validated.status_code == 200

    started = client.post(f"/api/projects/{project_id}/start", json={})
    assert started.status_code == 200
    assert started.json()["status"] == "queued"

    paused = client.post(f"/api/projects/{project_id}/pause")
    assert paused.status_code == 200
    assert paused.json()["status"] == "paused"

    resumed = client.post(f"/api/projects/{project_id}/resume")
    assert resumed.status_code == 200
    assert resumed.json()["status"] == "queued"

    cancelled = client.post(f"/api/projects/{project_id}/cancel")
    assert cancelled.status_code == 200
    assert cancelled.json()["status"] == "cancelled"

    retried = client.post(f"/api/projects/{project_id}/retry")
    assert retried.status_code == 200
    assert retried.json()["status"] == "queued"

    approve = client.post(f"/api/projects/{project_id}/approve")
    assert approve.status_code == 409

    logs = client.get(f"/api/projects/{project_id}/logs")
    assert logs.status_code == 200
    assert "lines" in logs.json()

    cleanup = client.post(f"/api/projects/{project_id}/cleanup")
    assert cleanup.status_code == 200

    deleted = client.delete(f"/api/projects/{project_id}")
    assert deleted.status_code == 200
    assert client.get(f"/api/projects/{project_id}").status_code == 404


def test_start_validation_and_missing(client: TestClient) -> None:
    empty = client.post(
        "/api/projects", json={"title": "Vacío", "script_text": ""}
    )
    assert empty.status_code == 201
    response = client.post(f"/api/projects/{empty.json()['id']}/start", json={})
    assert response.status_code == 400
    assert client.get("/api/projects/no-existe").status_code == 404
    assert client.post("/api/projects/no-existe/start", json={}).status_code == 404


def test_batch_queue(client: TestClient) -> None:
    first = _create_project(client, "Lote 1")
    second = _create_project(client, "Lote 2")
    response = client.post(
        "/api/projects/batch/queue",
        json={"project_ids": [first["id"], second["id"]]},
    )
    assert response.status_code == 200
    assert {item["id"] for item in response.json()} == {first["id"], second["id"]}
    status = client.get("/api/settings")
    assert status.status_code == 200


def test_deliverables_and_files_missing(client: TestClient) -> None:
    project = _create_project(client)
    project_id = project["id"]
    response = client.get(f"/api/projects/{project_id}/deliverables")
    assert response.status_code == 200
    assert all(not item["available"] for item in response.json())
    assert client.get(f"/api/projects/{project_id}/file/video_final").status_code == 404
    assert client.get(f"/api/projects/{project_id}/file/desconocido").status_code == 404
    assert client.get("/api/scenes/999999/image").status_code == 404
    assert client.get("/api/scenes/999999/audio").status_code == 404


def test_assets_upload_list_delete(client: TestClient) -> None:
    response = client.post(
        "/api/assets",
        data={"kind": "music", "name": "Pista de prueba"},
        files={"file": ("song.mp3", b"fake-mp3-bytes", "audio/mpeg")},
    )
    assert response.status_code == 201, response.text
    asset = response.json()
    assert asset["kind"] == "music"
    assert asset["name"] == "Pista de prueba"
    listing = client.get("/api/assets?kind=music").json()
    assert any(item["id"] == asset["id"] for item in listing)
    file_response = client.get(asset["url"])
    assert file_response.status_code == 200
    assert file_response.content == b"fake-mp3-bytes"

    invalid = client.post(
        "/api/assets",
        data={"kind": "seal", "name": "Malo"},
        files={"file": ("seal.jpg", b"jpg", "image/jpeg")},
    )
    assert invalid.status_code == 400

    parchment = client.post("/api/assets/parchment/default")
    assert parchment.status_code == 200
    assert parchment.json()["kind"] == "parchment"

    deleted = client.delete(f"/api/assets/{asset['id']}")
    assert deleted.status_code == 200
    assert client.get(f"/api/assets/{asset['id']}/file").status_code == 404


def test_settings_mask_update_usage(client: TestClient) -> None:
    initial = client.get("/api/settings")
    assert initial.status_code == 200
    assert "cf_api_token" not in initial.json()

    updated = client.put(
        "/api/settings",
        json={
            "cf_account_id": "acc-123",
            "cf_api_token": "super-secret-token-1234",
            "image_provider": "pollinations",
            "music_volume": 0.12,
        },
    )
    assert updated.status_code == 200
    payload = updated.json()
    assert payload["cf_api_token_configured"] is True
    assert payload["cf_api_token_masked"].endswith("1234")
    assert "super-secret" not in str(payload)
    assert payload["image_provider"] == "pollinations"
    assert payload["music_volume"] == 0.12

    cleared = client.put(
        "/api/settings",
        json={"clear_cf_api_token": True, "image_provider": "cloudflare"},
    )
    assert cleared.status_code == 200
    assert cleared.json()["cf_api_token_configured"] is False

    usage = client.get("/api/settings/usage")
    assert usage.status_code == 200
    assert usage.json()["neuron_limit"] == 10_000
    assert usage.json()["images_remaining"] == 57

    edge_test = client.post("/api/settings/test/cloudflare")
    assert edge_test.status_code == 200
    assert edge_test.json()["ok"] is False


def test_scene_editing_via_api(client: TestClient, db) -> None:
    project = _create_project(client)
    db_project = db.get(Project, project["id"])
    assert db_project is not None
    db_project.status = ProjectStatus.AWAITING_REVIEW
    scene = Scene(
        project_id=db_project.id,
        index=1,
        kind=SceneKind.NORMAL,
        text="Texto original",
        prompt="prompt original",
    )
    db.add(scene)
    db.commit()
    db.refresh(scene)

    response = client.patch(
        f"/api/scenes/{scene.id}",
        json={"prompt": "prompt nuevo", "text": "Texto nuevo"},
    )
    assert response.status_code == 200
    assert response.json()["prompt"] == "prompt nuevo"
    assert response.json()["text"] == "Texto nuevo"

    fetched = client.get(f"/api/scenes/{scene.id}")
    assert fetched.status_code == 200
    assert fetched.json()["prompt"] == "prompt nuevo"


def test_websocket_snapshot(client: TestClient) -> None:
    with client.websocket_connect("/api/ws/events") as websocket:
        payload = websocket.receive_json()
    assert payload["type"] == "snapshot"
    assert "usage" in payload
    assert "projects" in payload


def test_queue_status_endpoint(client: TestClient) -> None:
    response = client.get("/api/queue")
    assert response.status_code == 200
    payload = response.json()
    assert payload["worker_enabled"] is False
    assert payload["worker_state"] == "deshabilitado"
    assert payload["active"] is False
    assert payload["queued"] == []


class _FailingImage(ImageProvider):
    """Proveedor que falla siempre con el error indicado."""

    name = "failing-image"
    neuron_cost = 0

    def __init__(self, error: Exception) -> None:
        self.error = error

    async def generate(self, prompt: str) -> bytes:
        raise self.error

    async def test_connection(self) -> dict:
        return {"ok": False}


def _create_scene_without_rendering() -> int:
    """Inserta un proyecto y una escena mínimos para probar la API."""

    with SessionLocal() as db:
        project = Project(title="Regeneración", voice="es-CO-GonzaloNeural")
        db.add(project)
        db.commit()
        db.refresh(project)
        scene = Scene(
            project_id=project.id,
            index=1,
            text="Texto de prueba.",
            prompt="Prompt de prueba",
        )
        db.add(scene)
        db.commit()
        db.refresh(scene)
        return scene.id


def _regenerate_with_error(
    client: TestClient, scene_id: int, error: Exception
) -> object:
    """Llama al endpoint con un proveedor de imágenes que falla."""

    orchestrator = client.app.state.orchestrator
    previous = orchestrator._deps_override
    orchestrator._deps_override = PipelineDeps(
        tts=None,  # type: ignore[arg-type]
        image=_FailingImage(error),
        animator=None,  # type: ignore[arg-type]
        ffmpeg=None,  # type: ignore[arg-type]
    )
    try:
        return client.post(
            f"/api/scenes/{scene_id}/regenerate",
            json={"prompt": "Prompt actualizado"},
        )
    finally:
        orchestrator._deps_override = previous


def test_regenerate_scene_returns_400_on_image_provider_error(
    client: TestClient,
) -> None:
    """Un fallo de imagen devuelve 400 y guarda el mensaje en la escena."""

    scene_id = _create_scene_without_rendering()
    response = _regenerate_with_error(
        client,
        scene_id,
        ImageProviderError("falso positivo NSFW en la escena"),
    )

    assert response.status_code == 400
    assert "falso positivo NSFW" in response.json()["detail"]
    with SessionLocal() as db:
        scene = db.get(Scene, scene_id)
        assert scene is not None
        assert scene.status == SceneStatus.ERROR
        assert scene.error_message == "falso positivo NSFW en la escena"


def test_regenerate_scene_returns_429_on_quota_error(client: TestClient) -> None:
    """Un agotamiento de cuota devuelve 429 con el mensaje del proveedor."""

    scene_id = _create_scene_without_rendering()
    response = _regenerate_with_error(
        client,
        scene_id,
        ProviderQuotaError("cuota de Cloudflare agotada"),
    )

    assert response.status_code == 429
    assert "cuota de Cloudflare agotada" in response.json()["detail"]
    with SessionLocal() as db:
        scene = db.get(Scene, scene_id)
        assert scene is not None
        assert scene.status == SceneStatus.ERROR
        assert scene.error_message == "cuota de Cloudflare agotada"
