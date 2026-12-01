"""Module 2C: Zero-PHI Trello Client with OAuth 2.0 Auto-Refresh and Hard PHI Guard."""

import json
from pathlib import Path
from typing import Any

import httpx

from app.config import ROOT_ENV_FILE, get_settings
from app.db.session import redis_client
from app.security.presidio import assert_zero_phi

FORM_TYPE_LABELS = {
    "new_intake": "New Patient Intake",
    "refill_request": "Refill Request",
    "symptom_checkin": "Symptom Check-in",
}

# Atlassian rotates the refresh token on every refresh. Serverless hosts can't rewrite .env, so the
# latest pair also lives in Redis and wins over the env values.
TOKENS_KEY = "trello:oauth_tokens"

PRIORITY_LABELS = {
    1: "Low",
    2: "Low",
    3: "Medium",
    4: "High",
    5: "Critical",
}


class TrelloClientError(RuntimeError):
    """Raised when Trello API communication or token refresh fails."""


def _persist_env_tokens(access_token: str, refresh_token: str | None) -> None:
    """Persist rotated Trello OAuth 2.0 tokens back into the local .env file."""
    env_path = Path(ROOT_ENV_FILE)
    if not env_path.exists():
        return

    updates = {"TRELLO_ACCESS_TOKEN": access_token}
    if refresh_token:
        updates["TRELLO_REFRESH_TOKEN"] = refresh_token

    lines = env_path.read_text(encoding="utf-8").splitlines()
    seen: set[str] = set()
    new_lines: list[str] = []
    for line in lines:
        if "=" in line and not line.strip().startswith("#"):
            key = line.split("=", 1)[0].strip()
            if key in updates:
                new_lines.append(f"{key}={updates[key]}")
                seen.add(key)
                continue
        new_lines.append(line)

    for key, val in updates.items():
        if key not in seen:
            new_lines.append(f"{key}={val}")

    env_path.write_text("\n".join(new_lines) + "\n", encoding="utf-8")


class TrelloClient:
    """Async Trello REST client enforcing strict Zero-PHI rules on every card mutation."""

    BASE_URL = "https://api.trello.com/1"
    TOKEN_URL = "https://auth.atlassian.com/oauth/token"

    def __init__(self) -> None:
        self.settings = get_settings()
        self._access_token = self.settings.trello_access_token
        self._refresh_token = self.settings.trello_refresh_token
        self._tokens_loaded = False

    async def _load_stored_tokens(self) -> None:
        if self._tokens_loaded:
            return
        self._tokens_loaded = True
        raw = await redis_client.get(TOKENS_KEY)
        if raw:
            stored = json.loads(raw)
            self._access_token = stored["access_token"]
            self._refresh_token = stored.get("refresh_token") or self._refresh_token

    def get_list_id(self, list_name: str) -> str:
        """Resolve a canonical workflow list name to its configured Trello List ID."""
        mapping = {
            "Clinical Triage": self.settings.trello_list_triage,
            "Refill Queue": self.settings.trello_list_refill,
            "Urgent Escalation": self.settings.trello_list_urgent,
            "Approved for Pharmacy": self.settings.trello_list_approved,
            "Hold - Clinical Review": self.settings.trello_list_hold,
            "Lab Review Required": self.settings.trello_list_lab_review,
            "Completed / Shipped": self.settings.trello_list_completed,
        }
        list_id = mapping.get(list_name, "")
        if not list_id:
            raise TrelloClientError(f"Trello list ID is not configured for '{list_name}'")
        return list_id

    async def _refresh_oauth_token(self) -> None:
        """Exchange the stored refresh_token for a new OAuth 2.0 access_token."""
        if not self._refresh_token:
            raise TrelloClientError("Cannot refresh Trello token: TRELLO_REFRESH_TOKEN is empty")

        payload = {
            "grant_type": "refresh_token",
            "client_id": self.settings.trello_client_id,
            "client_secret": self.settings.trello_client_secret,
            "refresh_token": self._refresh_token,
        }
        async with httpx.AsyncClient(timeout=15.0) as client:
            resp = await client.post(self.TOKEN_URL, json=payload)
            if resp.status_code != 200:
                raise TrelloClientError(
                    f"Trello OAuth token refresh failed ({resp.status_code}): {resp.text[:300]}"
                )
            data = resp.json()
            self._access_token = data["access_token"]
            if data.get("refresh_token"):
                self._refresh_token = data["refresh_token"]
            _persist_env_tokens(self._access_token, self._refresh_token)
            await redis_client.set(
                TOKENS_KEY,
                json.dumps(
                    {"access_token": self._access_token, "refresh_token": self._refresh_token}
                ),
            )

    async def _request(
        self,
        method: str,
        path: str,
        *,
        params: dict[str, Any] | None = None,
        retry_on_401: bool = True,
    ) -> dict[str, Any]:
        """Send an authenticated request to Trello, auto-refreshing OAuth 2.0 tokens on 401."""
        req_params = dict(params or {})
        headers = {"Accept": "application/json"}

        if self.settings.trello_auth_mode == "oauth2":
            await self._load_stored_tokens()
            if not self._access_token:
                await self._refresh_oauth_token()
            headers["Authorization"] = f"Bearer {self._access_token}"
        else:
            req_params["key"] = self.settings.trello_api_key
            req_params["token"] = self.settings.trello_api_token

        url = f"{self.BASE_URL}{path}"
        async with httpx.AsyncClient(timeout=15.0) as client:
            resp = await client.request(method, url, params=req_params, headers=headers)

        if resp.status_code == 401 and retry_on_401 and self.settings.trello_auth_mode == "oauth2":
            await self._refresh_oauth_token()
            return await self._request(method, path, params=params, retry_on_401=False)

        if resp.status_code not in (200, 201):
            raise TrelloClientError(
                f"Trello {method} {path} failed ({resp.status_code}): {resp.text[:300]}"
            )
        return resp.json()

    def build_zero_phi_card_content(
        self,
        *,
        case_id: str,
        form_type: str,
        urgency_score: int,
        target_queue: str,
        operational_note: str,
        known_identifiers: dict[str, Any] | None = None,
    ) -> tuple[str, str]:
        """Build and strictly validate a Zero-PHI Trello card title and description."""
        task_label = FORM_TYPE_LABELS.get(form_type, "Clinical Task")
        priority = PRIORITY_LABELS.get(urgency_score, "Medium")

        title = f"[{case_id}] - {task_label} | Priority: {priority}"
        dashboard_link = f"{self.settings.frontend_url.rstrip('/')}/cases/{case_id}"
        description = (
            f"Case Reference: {case_id}\n"
            f"Workflow Queue: {target_queue}\n"
            f"Priority Level: {priority} (Urgency {urgency_score}/5)\n"
            f"Operational Summary: {operational_note}\n\n"
            f"Clinician HITL Dashboard: {dashboard_link}"
        )

        # Hard Zero-PHI enforcement before anything leaves the PHI Zone
        assert_zero_phi(
            f"{title}\n{description}",
            context="trello_card",
            known_identifiers=known_identifiers,
        )
        return title, description

    async def create_zero_phi_card(
        self,
        *,
        case_id: str,
        form_type: str,
        target_queue: str,
        urgency_score: int,
        operational_note: str,
        known_identifiers: dict[str, Any] | None = None,
    ) -> dict[str, str]:
        """Create a Zero-PHI card on the specified Trello workflow list."""
        title, description = self.build_zero_phi_card_content(
            case_id=case_id,
            form_type=form_type,
            urgency_score=urgency_score,
            target_queue=target_queue,
            operational_note=operational_note,
            known_identifiers=known_identifiers,
        )
        list_id = self.get_list_id(target_queue)
        card = await self._request(
            "POST",
            "/cards",
            params={"idList": list_id, "name": title, "desc": description},
        )
        return {
            "card_id": str(card["id"]),
            "card_url": str(card.get("shortUrl") or card.get("url") or ""),
            "title": title,
            "description": description,
        }

    async def move_card(
        self,
        *,
        card_id: str,
        target_list_name: str,
        comment: str | None = None,
        known_identifiers: dict[str, Any] | None = None,
    ) -> dict[str, Any]:
        """Move an existing Trello card to another workflow list with optional Zero-PHI comment."""
        list_id = self.get_list_id(target_list_name)
        updated = await self._request("PUT", f"/cards/{card_id}", params={"idList": list_id})
        if comment:
            assert_zero_phi(
                comment,
                context="trello_card_comment",
                known_identifiers=known_identifiers,
            )
            await self._request(
                "POST",
                f"/cards/{card_id}/actions/comments",
                params={"text": comment},
            )
        return updated

    async def get_card(self, card_id: str) -> dict[str, Any]:
        """Retrieve a Trello card by ID (used for audit & Zero-PHI verification)."""
        return await self._request(
            "GET", f"/cards/{card_id}", params={"fields": "id,name,desc,idList,shortUrl"}
        )

    async def delete_card(self, card_id: str) -> dict[str, Any]:
        """Delete a Trello card (used for cleaning up automated test cards)."""
        return await self._request("DELETE", f"/cards/{card_id}")
