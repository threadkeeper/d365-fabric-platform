#!/usr/bin/env python3
"""Deploy the generic demo_policy and demo_policyevent Dataverse schema via Web API.

Features:
- Pure Python standard library (zero mandatory external packages).
- Dry-run by default (--dry-run); requires explicit --execute to call Dataverse.
- Enables ChangeTrackingEnabled=true (mandatory for Link to Microsoft Fabric).
- Creates alternate keys (demo_ak_policynumber, demo_ak_eventcode) for idempotent Upsert.
- Acquires Entra access tokens dynamically via Azure CLI (`az account get-access-token`)
  and never logs, prints, or persists tokens.
"""

from __future__ import annotations

import argparse
import json
import shutil
import subprocess
import sys
import time
import urllib.error
import urllib.request
from pathlib import Path
from typing import Any

DEFAULT_SCHEMA_PATH = Path(__file__).with_name("demo_policy_schema.json")
DEFAULT_MANIFEST_PATH = Path(__file__).resolve().parents[3] / "env-manifest.json"


def _localized_label(text: str) -> dict[str, Any]:
    return {
        "@odata.type": "Microsoft.Dynamics.CRM.Label",
        "LocalizedLabels": [
            {
                "@odata.type": "Microsoft.Dynamics.CRM.LocalizedLabel",
                "Label": text,
                "LanguageCode": 1033,
            }
        ],
    }


def build_attribute_payload(col: dict[str, Any]) -> dict[str, Any]:
    """Build a Dataverse AttributeMetadata payload from the declarative schema."""
    col_type = col["type"]
    req_level = col.get("requiredLevel", "None")
    base: dict[str, Any] = {
        "SchemaName": col["schemaName"],
        "RequiredLevel": {"Value": req_level, "CanBeChanged": True},
        "DisplayName": _localized_label(col["displayName"]),
        "Description": _localized_label(col.get("description", col["displayName"])),
    }
    if col_type == "String":
        base["@odata.type"] = "Microsoft.Dynamics.CRM.StringAttributeMetadata"
        base["FormatName"] = {"Value": "Text"}
        base["MaxLength"] = int(col.get("maxLength", 100))
        if col.get("isPrimaryName"):
            base["IsPrimaryName"] = True
    elif col_type == "DateTime":
        base["@odata.type"] = "Microsoft.Dynamics.CRM.DateTimeAttributeMetadata"
        base["Format"] = col.get("format", "DateOnly")
        base["DateTimeBehavior"] = {
            "Value": "DateOnly" if col.get("format") == "DateOnly" else "UserLocal"
        }
    elif col_type == "Decimal":
        base["@odata.type"] = "Microsoft.Dynamics.CRM.DecimalAttributeMetadata"
        base["Precision"] = int(col.get("precision", 2))
        base["MinValue"] = col.get("minValue", 0)
        base["MaxValue"] = col.get("maxValue", 10000000)
    else:
        raise ValueError(f"Unsupported column type: {col_type}")
    return base


def build_entity_payload(table: dict[str, Any]) -> dict[str, Any]:
    """Build a Dataverse EntityMetadata creation payload with Track Changes enabled."""
    primary_cols = [c for c in table["columns"] if c.get("isPrimaryName")]
    if len(primary_cols) != 1:
        raise ValueError(f"Table {table['logicalName']} must define exactly one primary name column.")
    return {
        "@odata.type": "Microsoft.Dynamics.CRM.EntityMetadata",
        "SchemaName": table["schemaName"],
        "DisplayName": _localized_label(table["displayName"]),
        "DisplayCollectionName": _localized_label(table["displayCollectionName"]),
        "Description": _localized_label(f"Generic {table['displayName']} table for Fabric Link 1/5 vs 5/5 demo."),
        "OwnershipType": table.get("ownershipType", "UserOwned"),
        "ChangeTrackingEnabled": bool(table.get("changeTrackingEnabled", True)),
        "IsActivity": False,
        "HasActivities": False,
        "HasNotes": False,
        "Attributes": [build_attribute_payload(primary_cols[0])],
    }


def build_relationship_payload(rel: dict[str, Any]) -> dict[str, Any]:
    """Build a 1:N relationship payload with Cascade delete support."""
    return {
        "@odata.type": "Microsoft.Dynamics.CRM.OneToManyRelationshipMetadata",
        "SchemaName": rel["schemaName"],
        "ReferencedEntity": rel["referencedEntity"],
        "ReferencingEntity": rel["referencingEntity"],
        "CascadeConfiguration": {
            "Assign": "NoCascade",
            "Delete": rel.get("cascadeDelete", "Cascade"),
            "Merge": "NoCascade",
            "Reparent": "NoCascade",
            "Share": "NoCascade",
            "Unshare": "NoCascade",
        },
        "Lookup": {
            "@odata.type": "Microsoft.Dynamics.CRM.LookupAttributeMetadata",
            "SchemaName": rel["lookupSchemaName"],
            "DisplayName": _localized_label(rel["lookupDisplayName"]),
            "RequiredLevel": {"Value": "ApplicationRequired", "CanBeChanged": True},
        },
    }


def acquire_dataverse_token(org_url: str) -> str:
    """Acquire an Entra access token scoped to the Dataverse org URL via Azure CLI."""
    resource = org_url.rstrip("/")
    az_bin = shutil.which("az") or shutil.which("az.cmd") or "az"
    result = subprocess.run(
        [az_bin, "account", "get-access-token", "--resource", resource, "--query", "accessToken", "-o", "tsv"],
        capture_output=True,
        text=True,
        check=False,
    )
    if result.returncode != 0 or not result.stdout.strip():
        raise RuntimeError(
            "Unable to acquire Dataverse access token via Azure CLI. "
            "Sign in first with: az login --tenant <ENTRA_TENANT_GUID>"
        )
    return result.stdout.strip()


def _dv_request(
    method: str,
    url: str,
    token: str,
    payload: dict[str, Any] | None = None,
    max_retries: int = 8,
) -> tuple[int, str]:
    headers = {
        "Authorization": f"Bearer {token}",
        "Accept": "application/json",
        "OData-MaxVersion": "4.0",
        "OData-Version": "4.0",
    }
    data = None
    if payload is not None:
        headers["Content-Type"] = "application/json; charset=utf-8"
        data = json.dumps(payload).encode("utf-8")

    for attempt in range(1, max_retries + 1):
        req = urllib.request.Request(url=url, data=data, headers=headers, method=method)
        try:
            with urllib.request.urlopen(req, timeout=60) as resp:
                return resp.status, resp.read().decode("utf-8", errors="replace")
        except urllib.error.HTTPError as exc:
            body = exc.read().decode("utf-8", errors="replace")
            if exc.code in (429, 503, 504) and attempt < max_retries:
                retry_after = exc.headers.get("Retry-After")
                wait = float(retry_after) if retry_after and retry_after.isdigit() else min(45.0, 5.0 * attempt)
                print(f"[RETRY {attempt}/{max_retries}] HTTP {exc.code} on {method} {url} — waiting {wait:.0f}s...")
                time.sleep(wait)
                continue
            return exc.code, body
    return 429, "Exceeded max retries"


def deploy_schema(
    schema: dict[str, Any],
    org_url: str,
    api_version: str = "v9.2",
    dry_run: bool = True,
) -> list[str]:
    """Deploy tables, columns, relationships, and alternate keys to Dataverse."""
    actions: list[str] = []
    base_url = f"{org_url.rstrip('/')}/api/data/{api_version}"

    if dry_run:
        for table in schema["tables"]:
            actions.append(
                f"[DRY-RUN] POST {base_url}/EntityDefinitions "
                f"(table={table['logicalName']}, ChangeTrackingEnabled={table['changeTrackingEnabled']})"
            )
            for col in table["columns"]:
                if not col.get("isPrimaryName"):
                    actions.append(
                        f"[DRY-RUN] POST {base_url}/EntityDefinitions(LogicalName='{table['logicalName']}')/Attributes "
                        f"(column={col['logicalName']}, type={col['type']})"
                    )
            for ak in table.get("alternateKeys", []):
                actions.append(
                    f"[DRY-RUN] POST {base_url}/EntityDefinitions(LogicalName='{table['logicalName']}')/Keys "
                    f"(key={ak['schemaName']}, columns={ak['keyAttributes']})"
                )
        for rel in schema.get("relationships", []):
            actions.append(
                f"[DRY-RUN] POST {base_url}/RelationshipDefinitions "
                f"(relationship={rel['schemaName']}, cascadeDelete={rel['cascadeDelete']})"
            )
        actions.append(f"[DRY-RUN] POST {base_url}/PublishAllXml")
        return actions

    if "<YOUR_ORG>" in org_url or not org_url.startswith("https://"):
        raise ValueError("Refusing to execute against placeholder or invalid Dataverse orgUrl.")

    token = acquire_dataverse_token(org_url)

    for table in schema["tables"]:
        logical = table["logicalName"]
        status, _ = _dv_request("GET", f"{base_url}/EntityDefinitions(LogicalName='{logical}')?$select=LogicalName", token)
        if status == 404:
            code, body = _dv_request("POST", f"{base_url}/EntityDefinitions", token, build_entity_payload(table))
            if code not in (200, 201, 204):
                raise RuntimeError(f"Failed creating table {logical}: HTTP {code} - {body[:300]}")
            actions.append(f"[CREATED] Table {logical} (ChangeTrackingEnabled=true)")
        elif status == 200:
            actions.append(f"[EXISTS] Table {logical}")
        else:
            raise RuntimeError(f"Unexpected status checking table {logical}: HTTP {status}")

        for col in table["columns"]:
            if col.get("isPrimaryName"):
                continue
            col_logical = col["logicalName"]
            c_status, _ = _dv_request(
                "GET",
                f"{base_url}/EntityDefinitions(LogicalName='{logical}')/Attributes(LogicalName='{col_logical}')?$select=LogicalName",
                token,
            )
            if c_status == 404:
                code, body = _dv_request(
                    "POST",
                    f"{base_url}/EntityDefinitions(LogicalName='{logical}')/Attributes",
                    token,
                    build_attribute_payload(col),
                )
                if code not in (200, 201, 204):
                    raise RuntimeError(f"Failed creating column {logical}.{col_logical}: HTTP {code} - {body[:300]}")
                actions.append(f"[CREATED] Column {logical}.{col_logical}")
            else:
                actions.append(f"[EXISTS] Column {logical}.{col_logical}")

        for ak in table.get("alternateKeys", []):
            ak_name = ak["schemaName"].lower()
            k_status, k_body = _dv_request(
                "GET",
                f"{base_url}/EntityDefinitions(LogicalName='{logical}')/Keys?$select=LogicalName,SchemaName",
                token,
            )
            existing_keys = set()
            if k_status == 200:
                existing_keys = {
                    (k.get("LogicalName") or k.get("SchemaName") or "").lower()
                    for k in json.loads(k_body).get("value", [])
                }
            if ak_name in existing_keys:
                actions.append(f"[EXISTS] Alternate key {ak['schemaName']} on {logical}")
                continue

            key_payload = {
                "SchemaName": ak["schemaName"],
                "DisplayName": _localized_label(ak["displayName"]),
                "KeyAttributes": ak["keyAttributes"],
            }
            for attempt in range(1, 5):
                code, body = _dv_request(
                    "POST",
                    f"{base_url}/EntityDefinitions(LogicalName='{logical}')/Keys",
                    token,
                    key_payload,
                )
                if code in (200, 201, 204):
                    actions.append(f"[CREATED] Alternate key {ak['schemaName']} on {logical}")
                    break
                if code in (400, 409) and "already exists" in body.lower():
                    actions.append(f"[EXISTS] Alternate key {ak['schemaName']} on {logical}")
                    break
                if code == 400 and "metadatacache" in body.lower() and attempt < 4:
                    time.sleep(5 * attempt)
                    continue
                raise RuntimeError(f"Failed creating alternate key {ak['schemaName']}: HTTP {code} - {body[:300]}")

    for rel in schema.get("relationships", []):
        code, body = _dv_request("POST", f"{base_url}/RelationshipDefinitions", token, build_relationship_payload(rel))
        if code in (200, 201, 204):
            actions.append(f"[CREATED] Relationship {rel['schemaName']}")
        elif code in (400, 409) and ("already exists" in body.lower() or "not unique" in body.lower()):
            actions.append(f"[EXISTS] Relationship {rel['schemaName']}")
        else:
            raise RuntimeError(f"Failed creating relationship {rel['schemaName']}: HTTP {code} - {body[:300]}")

    entity_xml = "".join(f"<entity>{t['logicalName']}</entity>" for t in schema["tables"])
    pub_payload = {"ParameterXml": f"<importexportxml><entities>{entity_xml}</entities></importexportxml>"}
    pub_code, pub_body = _dv_request("POST", f"{base_url}/PublishXml", token, pub_payload)
    if pub_code not in (200, 204):
        raise RuntimeError(f"PublishXml failed: HTTP {pub_code} - {pub_body[:300]}")
    actions.append("[PUBLISHED] Scoped PublishXml completed for schema tables.")
    return actions


def parse_args(argv: list[str] | None = None) -> argparse.Namespace:
    parser = argparse.ArgumentParser(description="Deploy generic demo_policy Dataverse schema.")
    parser.add_argument("--schema", type=Path, default=DEFAULT_SCHEMA_PATH, help="Path to schema JSON.")
    parser.add_argument("--manifest", type=Path, default=DEFAULT_MANIFEST_PATH, help="Path to local env-manifest.json.")
    parser.add_argument("--org-url", type=str, default=None, help="Override Dataverse org URL.")
    parser.add_argument(
        "--execute",
        action="store_true",
        help="Execute changes against Dataverse (omit for safe --dry-run preview).",
    )
    return parser.parse_args(argv)


def main(argv: list[str] | None = None) -> int:
    args = parse_args(argv)
    schema = json.loads(args.schema.read_text(encoding="utf-8"))
    org_url = args.org_url
    api_version = "v9.2"

    if org_url is None and args.manifest.exists():
        manifest = json.loads(args.manifest.read_text(encoding="utf-8"))
        org_url = manifest.get("dataverse", {}).get("orgUrl")
        api_version = manifest.get("dataverse", {}).get("apiVersion", "v9.2")

    if not org_url:
        org_url = "https://<YOUR_ORG>.crm.dynamics.com"

    dry_run = not args.execute
    actions = deploy_schema(schema=schema, org_url=org_url, api_version=api_version, dry_run=dry_run)
    for line in actions:
        print(line)
    print(f"Summary: {len(actions)} action(s) ({'DRY-RUN' if dry_run else 'EXECUTED'}).")
    return 0


if __name__ == "__main__":
    sys.exit(main())
