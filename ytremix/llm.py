from __future__ import annotations

import json
from typing import Any

import requests

from ytremix.config import Config


OLLAMA_GENERATE_URL = "http://localhost:11434/api/generate"


def generate_json(
    prompt: str,
    cfg: Config,
    system: str | None = None,
    temperature: float = 0.4,
) -> dict[str, Any]:
    """Generate and parse a JSON object from local Ollama."""
    last_error: Exception | None = None
    temperatures = _temperature_schedule(temperature)
    for attempt, temp in enumerate(temperatures, start=1):
        try:
            response = requests.post(
                OLLAMA_GENERATE_URL,
                json={
                    "model": cfg.model,
                    "prompt": prompt,
                    "system": system,
                    "stream": False,
                    "format": "json",
                    "options": {"temperature": temp},
                },
                timeout=600,
            )
            response.raise_for_status()
            payload = response.json()
            text = str(payload.get("response") or "").strip()
            if not text:
                raise ValueError("Ollama returned an empty response")
            parsed = json.loads(text)
            if not isinstance(parsed, dict):
                raise ValueError("Ollama JSON response must be an object")
            return parsed
        except requests.RequestException as exc:
            last_error = RuntimeError(
                "Could not connect to Ollama. Confirm `ollama serve` is running "
                f"and model `{cfg.model}` is pulled."
            )
            if attempt == len(temperatures):
                break
        except (json.JSONDecodeError, ValueError) as exc:
            last_error = exc
            if attempt == len(temperatures):
                break
    raise RuntimeError(f"Ollama JSON generation failed after 3 attempts: {last_error}") from last_error


def _temperature_schedule(temperature: float) -> list[float]:
    if temperature >= 0.4:
        return [temperature, 0.2, 0.0]
    if temperature > 0.0:
        return [temperature, 0.0, 0.0]
    return [0.0, 0.0, 0.0]
