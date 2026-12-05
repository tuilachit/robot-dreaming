"""One small call to the OpenAI API, using only the standard library.

Set OPENAI_API_KEY in .env. Set OPENAI_MODEL to choose the model.
"""

import json
import os
import urllib.request
from pathlib import Path

DEFAULT_MODEL = "gpt-5"  # Not checked against the API yet. Override with OPENAI_MODEL.


def _load_env(path=".env"):
    path = Path(path)
    if not path.exists():
        return
    for line in path.read_text().splitlines():
        if "=" in line and not line.lstrip().startswith("#"):
            key, value = line.split("=", 1)
            os.environ.setdefault(key.strip(), value.strip().strip("\"'"))


def has_key():
    _load_env()
    return bool(os.environ.get("OPENAI_API_KEY"))


def ask_json(system, user, timeout_s=60):
    """Send one prompt and return the model's reply parsed as a JSON object."""
    _load_env()
    body = {
        "model": os.environ.get("OPENAI_MODEL", DEFAULT_MODEL),
        "messages": [{"role": "system", "content": system}, {"role": "user", "content": user}],
        "response_format": {"type": "json_object"},
    }
    request = urllib.request.Request(
        "https://api.openai.com/v1/chat/completions",
        data=json.dumps(body).encode(),
        headers={
            "Authorization": f"Bearer {os.environ['OPENAI_API_KEY']}",
            "Content-Type": "application/json",
        },
    )
    with urllib.request.urlopen(request, timeout=timeout_s) as response:
        reply = json.load(response)
    return json.loads(reply["choices"][0]["message"]["content"])
