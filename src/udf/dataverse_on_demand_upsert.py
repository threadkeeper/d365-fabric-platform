"""Microsoft Fabric User Data Function (Python 3.11) — On-Demand Dataverse Upsert Template.

Demonstrates the verified Pattern 2 for interactive / translytical Dataverse write-back
from Microsoft Fabric (since Fabric Apps currently have no native Dataverse connector).

Usage in Microsoft Fabric User Data Functions:
  1. Create a User Data Functions item in ws-d365-policy-core (Python 3.11).
  2. Configure an Entra authentication / Key Vault secret-free token provider or generic
     connection scoped to https://<YOUR_ORG>.crm.dynamics.com/.default.
  3. Set environment variable DATAVERSE_ORG_URL (never hardcode real org URLs or tokens).
  4. Publish and invoke from a Fabric Pipeline, REST client, or Power BI Translytical Task Flow.

Service Limits (Microsoft Learn):
  - Runtime limit: 240 s (100 s via public endpoint)
  - Max request: 4 MB | Max response: 30 MB
"""

from __future__ import annotations

import datetime as dt
import json
import os
import re
import urllib.error
import urllib.parse
import urllib.request
from typing import Any, Callable

# Optional Fabric runtime SDK import (falls back cleanly for offline unit testing)
try:
    import fabric.functions as fn  # type: ignore[import-not-found]

    udf = fn.UserDataFunctions()
except ImportError:  # pragma: no cover - local offline test harness
    class _LocalUdfStub:
        def function(self) -> Callable[[Callable[..., Any]], Callable[..., Any]]:
            def _decorator(func: Callable[..., Any]) -> Callable[..., Any]:
                return func

            return _decorator

    udf = _LocalUdfStub()

ALLOWED_STATUSES = frozenset({"Active", "PendingRenewal", "Expired", "Cancelled"})
POLICY_NUMBER_RE = re.compile(r"^POL-[A-Z]+-[A-Z0-9]{4,16}$")


def validate_upsert_request(
    policy_number: str,
    notes: str,
    status: str | None = None,
) -> dict[str, Any]:
    """Validate and construct the Dataverse PATCH payload for a single policy."""
    clean_pn = (policy_number or "").strip().upper()
    if not POLICY_NUMBER_RE.match(clean_pn):
        raise ValueError(f"Invalid policy_number format: '{policy_number}'")
    clean_notes = (notes or "").strip()
    if not clean_notes or len(clean_notes) > 500:
        raise ValueError("notes must be non-empty and at most 500 characters.")

    payload: dict[str, Any] = {"demo_notes": clean_notes}
    if status is not None and status.strip():
        clean_status = status.strip()
        if clean_status not in ALLOWED_STATUSES:
            raise ValueError(f"Unsupported status '{clean_status}'. Allowed: {sorted(ALLOWED_STATUSES)}")
        payload["demo_status"] = clean_status
    return {"policy_number": clean_pn, "payload": payload}


def _default_patch_call(url: str, token: str, payload: dict[str, Any]) -> int:
    data = json.dumps(payload).encode("utf-8")
    headers = {
        "Authorization": f"Bearer {token}",
        "Content-Type": "application/json; charset=utf-8",
        "Accept": "application/json",
        "OData-MaxVersion": "4.0",
        "OData-Version": "4.0",
    }
    req = urllib.request.Request(url=url, data=data, headers=headers, method="PATCH")
    try:
        with urllib.request.urlopen(req, timeout=30) as resp:
            return resp.status
    except urllib.error.HTTPError as exc:
        body = exc.read().decode("utf-8", errors="replace")
        raise RuntimeError(f"Dataverse Web API PATCH failed ({exc.code}): {body[:300]}") from exc


@udf.function()
def upsert_policy_note(
    policy_number: str,
    notes: str,
    status: str = "",
    dry_run: bool = True,
    org_url: str = "",
    access_token_provider: Callable[[str], str] | None = None,
    http_patch_fn: Callable[[str, str, dict[str, Any]], int] | None = None,
) -> dict[str, Any]:
    """Upsert operational notes (and optional status) on a Dataverse policy via alternate key.

    Defaults to `dry_run=True` so interactive validation never mutates Dataverse until
    explicitly enabled.
    """
    validated = validate_upsert_request(policy_number=policy_number, notes=notes, status=status or None)
    clean_pn = validated["policy_number"]
    payload = validated["payload"]

    target_org = (org_url or os.environ.get("DATAVERSE_ORG_URL") or "https://<YOUR_ORG>.crm.dynamics.com").rstrip("/")
    quoted_pn = urllib.parse.quote(clean_pn, safe="")
    endpoint = f"{target_org}/api/data/v9.2/demo_policies(demo_policynumber='{quoted_pn}')"
    now_iso = dt.datetime.now(dt.timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")

    if dry_run:
        return {
            "mode": "DRY_RUN",
            "policy_number": clean_pn,
            "endpoint": endpoint,
            "payload": payload,
            "http_status": None,
            "timestamp_utc": now_iso,
        }

    if "<YOUR_ORG>" in target_org or not target_org.startswith("https://"):
        raise ValueError("Configure DATAVERSE_ORG_URL with a valid https:// Dataverse org URL before executing.")

    if access_token_provider is None:
        raise RuntimeError(
            "Provide an Entra access_token_provider (e.g., Managed Identity / DefaultAzureCredential "
            "scoped to <DATAVERSE_ORG_URL>/.default) when executing outside dry-run mode."
        )

    token = access_token_provider(f"{target_org}/.default")
    patch_fn = http_patch_fn or _default_patch_call
    http_status = patch_fn(endpoint, token, payload)

    return {
        "mode": "EXECUTED",
        "policy_number": clean_pn,
        "endpoint": endpoint,
        "payload": payload,
        "http_status": http_status,
        "timestamp_utc": now_iso,
    }
