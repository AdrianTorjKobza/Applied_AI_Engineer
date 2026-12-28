"""Thin synchronous client for the FastAPI backend (the UI never touches the DB or the LLM directly)."""

import os
from typing import Any

import httpx

API_URL = os.getenv("FC_API_URL", "http://localhost:8000")
# Local LLM calls (categorization of a full statement, monthly review) can take a while on a 7B model.
TIMEOUT = httpx.Timeout(float(os.getenv("FC_UI_TIMEOUT_S", "600")), connect=5.0)


class ApiError(Exception):
    """Readable error raised for non-2xx responses or connection failures."""


class ApiClient:
    def __init__(self, base_url: str = API_URL) -> None:
        self._client = httpx.Client(base_url=base_url, timeout=TIMEOUT)

    def _request(self, method: str, path: str, **kwargs: Any) -> Any:
        try:
            response = self._client.request(method, path, **kwargs)
        except httpx.ConnectError as exc:
            raise ApiError(f"Cannot reach the API at {self._client.base_url}. Is `make api` running?") from exc
        except httpx.TimeoutException as exc:
            raise ApiError("The API timed out. The local model may still be loading; try again.") from exc
        if response.status_code >= 400:
            try:
                body = response.json()
                detail = body.get("detail") or body
            except ValueError:
                detail = response.text
            raise ApiError(f"{response.status_code}: {detail}")
        return response.json() if response.content else None

    # --- system / demo
    def health(self) -> dict[str, Any]:
        return self._request("GET", "/health")

    def seed_demo(self) -> dict[str, Any]:
        return self._request("POST", "/demo/seed")

    def reset(self) -> None:
        self._request("POST", "/demo/reset")

    # --- data
    def periods(self) -> list[str]:
        return self._request("GET", "/periods")

    def categories(self) -> list[str]:
        return self._request("GET", "/categories")

    def profiles(self) -> list[dict[str, Any]]:
        return self._request("GET", "/imports/profiles")

    def import_statement(self, filename: str, content: bytes, profile: str) -> dict[str, Any]:
        return self._request(
            "POST", "/imports", files={"file": (filename, content, "text/csv")}, data={"profile": profile}
        )

    def transactions(self, **params: Any) -> dict[str, Any]:
        return self._request("GET", "/transactions", params={k: v for k, v in params.items() if v not in (None, "")})

    def set_category(self, txn_id: int, category: str, apply_to_merchant: bool = True) -> dict[str, Any]:
        return self._request(
            "PATCH",
            f"/transactions/{txn_id}/category",
            json={"category": category, "apply_to_merchant": apply_to_merchant},
        )

    # --- anomalies
    def anomalies(self, period: str | None = None, status: str | None = None) -> list[dict[str, Any]]:
        return self._request(
            "GET", "/anomalies", params={k: v for k, v in {"period": period, "status": status}.items() if v}
        )

    def scan(self, period: str | None = None) -> dict[str, Any]:
        return self._request("POST", "/anomalies/scan", params={"period": period} if period else None)

    def explain(self, anomaly_id: int) -> dict[str, Any]:
        return self._request("POST", f"/anomalies/{anomaly_id}/explain")

    def explain_all(self, period: str | None = None) -> dict[str, Any]:
        return self._request("POST", "/anomalies/explain", params={"period": period} if period else None)

    def set_anomaly_status(self, anomaly_id: int, status: str) -> dict[str, Any]:
        return self._request("PATCH", f"/anomalies/{anomaly_id}", json={"status": status})

    # --- planning & insights
    def snapshot(self, period: str | None = None) -> dict[str, Any]:
        return self._request("GET", "/insights/snapshot", params={"period": period} if period else None)

    def budgets(self) -> list[dict[str, Any]]:
        return self._request("GET", "/budgets")

    def save_budgets(self, items: list[dict[str, Any]]) -> list[dict[str, Any]]:
        return self._request("PUT", "/budgets", json=items)

    def profile(self) -> dict[str, Any]:
        return self._request("GET", "/profile")

    def save_profile(self, data: dict[str, Any]) -> dict[str, Any]:
        return self._request("PUT", "/profile", json=data)

    # --- coach
    def review(self, period: str | None) -> dict[str, Any]:
        return self._request("POST", "/coach/review", json={"period": period})

    def chat(self, question: str, period: str | None, thread_id: str | None) -> dict[str, Any]:
        return self._request(
            "POST", "/coach/chat", json={"question": question, "period": period, "thread_id": thread_id}
        )
