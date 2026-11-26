"""Module 3B: Path A client for API-enabled compounding pharmacies."""

import httpx

from app.config import get_settings
from app.schemas.pharmacy import MockPharmacyOrderRequest, MockPharmacyOrderResponse


class PharmacyApiError(RuntimeError):
    """Raised when the API pharmacy rejects or fails an order."""


async def dispatch_api_pharmacy_order(
    payload: MockPharmacyOrderRequest, *, http: httpx.AsyncClient | None = None
) -> str:
    """POST the order to the pharmacy API and return its confirmation ID."""
    url = get_settings().pharmacy_api_url
    client = http or httpx.AsyncClient(timeout=15.0)
    try:
        resp = await client.post(url, json=payload.model_dump())
    finally:
        if http is None:
            await client.aclose()
    if resp.status_code != 200:
        raise PharmacyApiError(f"Pharmacy API failed ({resp.status_code}): {resp.text[:300]}")
    return MockPharmacyOrderResponse.model_validate(resp.json()).pharmacy_order_id
