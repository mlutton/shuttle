"""The test fixture of the pi driver (see this package)."""

SETTINGS = {
    "provider": "example",
    "model": "example-model",
    "models_file": "/made/up/models.json",
}
DOCUMENT: dict[str, object] = {"network": "on", "memory_limit_bytes": 512 * 1024 * 1024}
