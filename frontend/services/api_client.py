
"""Small HTTP client for the FastAPI backend."""

import os
from pathlib import Path
from typing import Any

import requests
from dotenv import load_dotenv

# Load the project-root .env even when Streamlit is launched from another cwd.
PROJECT_ROOT = Path(__file__).resolve().parents[2]
load_dotenv(PROJECT_ROOT / ".env")

BASE_URL = os.getenv("API_BASE_URL", "http://localhost:8000").rstrip("/")
API_PREFIX = "/api"
TIMEOUT_SECONDS = 120


def _request(
    method: str,
    path: str,
    *,
    params: dict | None = None,
    json: dict | None = None
) -> Any:
    normalized_path = "/" + path.lstrip("/")
    url = f"{BASE_URL}{API_PREFIX}{normalized_path}"

    headers = {}
    token = __import__("streamlit").session_state.get("auth_token")
    if token:
        headers["Authorization"] = f"Bearer {token}"
    try:
        response = requests.request(
            method,
            url,
            params=params,
            json=json,
            headers=headers,
            timeout=TIMEOUT_SECONDS,
        )
    except requests.RequestException as exc:
        raise RuntimeError(
            f"Cannot connect to backend at {BASE_URL}. "
            "Check that FastAPI is running and API_BASE_URL is correct."
        ) from exc

    if not response.ok:
        try:
            payload = response.json()
            detail = payload.get("detail", payload)
        except ValueError:
            detail = response.text or response.reason

        raise RuntimeError(
            f"Backend returned HTTP {response.status_code}: {detail}"
        )

    if response.status_code == 204 or not response.content:
        return None

    try:
        return response.json()
    except ValueError as exc:
        raise RuntimeError(
            "Backend returned a response that was not valid JSON."
        ) from exc


def get(path: str, *, params: dict | None = None) -> Any:
    return _request("GET", path, params=params)


def post(
    path: str,
    data: dict,
    *,
    params: dict | None = None
) -> Any:
    return _request("POST", path, params=params, json=data)


def put(
    path: str,
    *,
    params: dict | None = None,
    data: dict | None = None
) -> Any:
    return _request("PUT", path, params=params, json=data)


def delete(path: str, *, params: dict | None = None) -> Any:
    return _request("DELETE", path, params=params)



def upload_file(path: str, uploaded_file, *, params: dict | None = None) -> Any:
    """Upload a Streamlit UploadedFile using the authenticated API client."""
    normalized_path = "/" + path.lstrip("/")
    url = f"{BASE_URL}{API_PREFIX}{normalized_path}"
    headers = {}
    token = __import__("streamlit").session_state.get("auth_token")
    if token:
        headers["Authorization"] = f"Bearer {token}"
    files = {"file": (uploaded_file.name, uploaded_file.getvalue(), uploaded_file.type or "application/octet-stream")}
    try:
        response = requests.post(url, params=params, files=files, headers=headers, timeout=TIMEOUT_SECONDS)
    except requests.RequestException as exc:
        raise RuntimeError(f"Cannot connect to backend at {BASE_URL}.") from exc
    if not response.ok:
        try:
            detail = response.json().get("detail", response.text)
        except ValueError:
            detail = response.text
        raise RuntimeError(f"Backend returned HTTP {response.status_code}: {detail}")
    return response.json()
