"""Pure-stdlib JSON Schema Draft 2020-12 validator and dynamic Harbor output_contract mapper."""

from __future__ import annotations

import hashlib
import json
import re
from collections.abc import Mapping
from pathlib import Path
from typing import Any

try:
    from .normalize import VerificationReport, canonical_json
except ImportError:
    from normalize import VerificationReport, canonical_json

DEFAULT_SCHEMA_PATH = Path(__file__).resolve().parents[1] / "references" / "paper_knowledge.schema.json"


def load_canonical_schema(schema_path: str | Path | None = None) -> dict[str, Any]:
    """Load the local canonical JSON Schema without ever performing remote network fetches."""
    path = Path(schema_path) if schema_path else DEFAULT_SCHEMA_PATH
    return json.loads(path.read_text(encoding="utf-8"))


def hash_output_contract(contract: Any) -> str:
    """Return canonical SHA-256 hex digest of an input case.json output_contract."""
    return hashlib.sha256(canonical_json(contract).encode("utf-8")).hexdigest()


def _matches_json_type(value: Any, json_type: str) -> bool:
    t = json_type.casefold()
    if t in ("string", "str"):
        return isinstance(value, str)
    if t in ("integer", "int"):
        return isinstance(value, int) and not isinstance(value, bool)
    if t in ("number", "float"):
        return isinstance(value, (int, float)) and not isinstance(value, bool)
    if t in ("boolean", "bool"):
        return isinstance(value, bool)
    if t in ("array", "list"):
        return isinstance(value, list)
    if t in ("object", "dict"):
        return isinstance(value, Mapping)
    if t == "null":
        return value is None
    return True


def _resolve_ref(ref: str, root_schema: Mapping[str, Any]) -> Mapping[str, Any]:
    if not ref.startswith("#/$defs/"):
        raise ValueError(f"Unsupported local schema $ref: {ref!r}")
    name = ref[len("#/$defs/"):]
    defs = root_schema.get("$defs") or {}
    if name not in defs:
        raise ValueError(f"Unknown schema $def: {name!r}")
    return defs[name]


def _validate_schema_node(
    value: Any,
    schema: Mapping[str, Any],
    root_schema: Mapping[str, Any],
    path: str,
    report: VerificationReport,
) -> bool:
    """Validate value against a Draft 2020-12 JSON Schema subset using stdlib only."""
    if "$ref" in schema:
        target = _resolve_ref(str(schema["$ref"]), root_schema)
        return _validate_schema_node(value, target, root_schema, path, report)

    if "anyOf" in schema:
        branch_ok = False
        for branch in schema["anyOf"]:
            probe = VerificationReport(ok=True)
            if _validate_schema_node(value, branch, root_schema, path, probe) and probe.ok:
                branch_ok = True
                break
        if not branch_ok:
            report.add_error("SCHEMA_ANYOF_FAILED", path, f"Value at '{path}' failed all anyOf schema branches.")
            return False
        return True

    ok = True
    if "const" in schema and value != schema["const"]:
        report.add_error("SCHEMA_CONST_MISMATCH", path, f"Expected const {schema['const']!r}, got {value!r}.")
        ok = False

    if "enum" in schema and value not in schema["enum"]:
        report.add_error("SCHEMA_ENUM_MISMATCH", path, f"Value {value!r} not in allowed enum {schema['enum']}.")
        ok = False

    expected_type = schema.get("type")
    if isinstance(expected_type, str):
        if not _matches_json_type(value, expected_type):
            report.add_error("SCHEMA_TYPE_MISMATCH", path, f"Expected type '{expected_type}', got {type(value).__name__}.")
            return False
    elif isinstance(expected_type, list):
        if not any(_matches_json_type(value, t) for t in expected_type):
            report.add_error("SCHEMA_TYPE_MISMATCH", path, f"Expected one of {expected_type}, got {type(value).__name__}.")
            return False

    if isinstance(value, str):
        if "minLength" in schema and len(value) < int(schema["minLength"]):
            report.add_error("SCHEMA_MIN_LENGTH", path, f"String shorter than minLength {schema['minLength']}.")
            ok = False
        if "pattern" in schema and not re.search(str(schema["pattern"]), value):
            report.add_error("SCHEMA_PATTERN_MISMATCH", path, f"String {value!r} does not match pattern {schema['pattern']!r}.")
            ok = False

    if isinstance(value, (int, float)) and not isinstance(value, bool):
        if "minimum" in schema and value < schema["minimum"]:
            report.add_error("SCHEMA_MINIMUM", path, f"Value {value} < minimum {schema['minimum']}.")
            ok = False
        if "maximum" in schema and value > schema["maximum"]:
            report.add_error("SCHEMA_MAXIMUM", path, f"Value {value} > maximum {schema['maximum']}.")
            ok = False

    if isinstance(value, list):
        if "minItems" in schema and len(value) < int(schema["minItems"]):
            report.add_error("SCHEMA_MIN_ITEMS", path, f"Array length {len(value)} < minItems {schema['minItems']}.")
            ok = False
        if schema.get("uniqueItems"):
            encoded = [canonical_json(item) for item in value]
            if len(encoded) != len(set(encoded)):
                report.add_error("SCHEMA_UNIQUE_ITEMS", path, "Array contains duplicate items violating uniqueItems=true.")
                ok = False
        item_schema = schema.get("items")
        if isinstance(item_schema, Mapping):
            for idx, item in enumerate(value):
                if not _validate_schema_node(item, item_schema, root_schema, f"{path}[{idx}]", report):
                    ok = False

    if isinstance(value, Mapping):
        for req_key in schema.get("required") or []:
            if req_key not in value:
                report.add_error("SCHEMA_REQUIRED_FIELD", f"{path}.{req_key}", f"Missing required field '{req_key}'.")
                ok = False
        props = schema.get("properties") or {}
        add_props = schema.get("additionalProperties", True)
        for key, val in value.items():
            if key in props:
                if not _validate_schema_node(val, props[key], root_schema, f"{path}.{key}", report):
                    ok = False
            elif add_props is False:
                report.add_error("SCHEMA_ADDITIONAL_PROPERTY", f"{path}.{key}", f"Unexpected additional property '{key}'.")
                ok = False
            elif isinstance(add_props, Mapping):
                if not _validate_schema_node(val, add_props, root_schema, f"{path}.{key}", report):
                    ok = False

    return ok


def validate_canonical_schema(
    record: Mapping[str, Any],
    report: VerificationReport,
    *,
    schema_path: str | Path | None = None,
) -> bool:
    """Validate a canonical paper_knowledge record against paper_knowledge.schema.json."""
    schema = load_canonical_schema(schema_path)
    return _validate_schema_node(record, schema, schema, "$", report)


def _get_json_pointer(doc: Any, pointer: str) -> tuple[bool, Any]:
    if not pointer or pointer == "/":
        return True, doc
    parts = [p.replace("~1", "/").replace("~0", "~") for p in pointer.lstrip("/").split("/")]
    cur = doc
    for part in parts:
        if isinstance(cur, Mapping) and part in cur:
            cur = cur[part]
        else:
            return False, None
    return True, cur


def _set_json_pointer(doc: dict[str, Any], pointer: str, value: Any) -> None:
    parts = [p.replace("~1", "/").replace("~0", "~") for p in pointer.lstrip("/").split("/")]
    if not parts:
        return
    cur: dict[str, Any] = doc
    for part in parts[:-1]:
        nxt = cur.get(part)
        if not isinstance(nxt, dict):
            nxt = {}
            cur[part] = nxt
        cur = nxt
    cur[parts[-1]] = value


def _extract_contract_required_paths(contract: Any, prefix: str = "") -> list[tuple[str, str | None]]:
    """Extract (target_pointer, expected_type_or_None) from JSON Schema, list, or template dict."""
    paths: list[tuple[str, str | None]] = []
    if isinstance(contract, list):
        for k in contract:
            if isinstance(k, str):
                paths.append((f"{prefix}/{k}", None))
        return paths
    if not isinstance(contract, Mapping):
        return paths
    if "properties" in contract or "required" in contract or "required_fields" in contract:
        req = set(contract.get("required") or contract.get("required_fields") or [])
        props = contract.get("properties")
        if not isinstance(props, Mapping):
            props = contract.get("fields") if isinstance(contract.get("fields"), Mapping) else {}
        for k in sorted(req):
            spec = props.get(k) if isinstance(props, Mapping) else None
            t = spec.get("type") if isinstance(spec, Mapping) else (spec if isinstance(spec, str) else None)
            paths.append((f"{prefix}/{k}", t if isinstance(t, str) else None))
            if isinstance(spec, Mapping) and (spec.get("type") == "object" or "properties" in spec or "required" in spec):
                paths.extend(_extract_contract_required_paths(spec, f"{prefix}/{k}"))
        return paths
    if "fields" in contract and len(contract) <= 3:
        return _extract_contract_required_paths(contract["fields"], prefix)
    for k, spec in contract.items():
        if isinstance(spec, str) and spec.casefold() in {"str", "string", "int", "integer", "float", "number", "bool", "boolean", "list", "array", "dict", "object"}:
            paths.append((f"{prefix}/{k}", spec))
        elif isinstance(spec, Mapping) and isinstance(spec.get("type"), str):
            paths.append((f"{prefix}/{k}", spec["type"]))
            if spec["type"] == "object" or "properties" in spec or "required" in spec:
                paths.extend(_extract_contract_required_paths(spec, f"{prefix}/{k}"))
        elif isinstance(spec, Mapping) and spec:
            paths.append((f"{prefix}/{k}", "object"))
            paths.extend(_extract_contract_required_paths(spec, f"{prefix}/{k}"))
        else:
            paths.append((f"{prefix}/{k}", None))
    return paths


def project_to_contract(canonical_record: Mapping[str, Any], case_data: Mapping[str, Any]) -> dict[str, Any]:
    """Project an internal canonical record to the dynamic output_contract requested by case.json."""
    contract = case_data.get("output_contract")
    projected: dict[str, Any] = {}
    if "case_id" in case_data:
        projected["case_id"] = case_data["case_id"]

    cm = canonical_record.get("contract_mapping") or {}
    for fmap in cm.get("field_maps") or []:
        if not isinstance(fmap, Mapping):
            continue
        found, val = _get_json_pointer(canonical_record, str(fmap.get("source_path") or ""))
        if found and (val is not None or fmap.get("preserve_null", True)):
            _set_json_pointer(projected, str(fmap.get("target_path") or ""), val)

    # Copy matching top-level fields already named by contract if not yet projected
    for target_ptr, _ in _extract_contract_required_paths(contract):
        exists, _ = _get_json_pointer(projected, target_ptr)
        if not exists:
            found_src, src_val = _get_json_pointer(canonical_record, target_ptr)
            if found_src:
                _set_json_pointer(projected, target_ptr, src_val)
    return projected


def is_canonical_record(data: Mapping[str, Any]) -> bool:
    """Distinguish canonical Schema 1.0.0 records from projected Harbor output_contract payloads."""
    return "schema_version" in data or {"fact_ledger", "paper_cards", "contract_mapping"} <= set(data.keys())


def verify_output_contract(
    result_data: Mapping[str, Any],
    case_data: Mapping[str, Any] | None,
    report: VerificationReport,
) -> None:
    """Validate case_id preservation, contract_mapping consistency, and dynamic output_contract requirements."""
    cm = result_data.get("contract_mapping")
    root_status = result_data.get("status")
    if isinstance(cm, Mapping):
        unmapped = cm.get("unmapped_required_fields") or []
        if unmapped and root_status == "complete":
            report.add_error(
                "CONTRACT_UNMAPPED_REQUIRED_FIELDS",
                "contract_mapping.unmapped_required_fields",
                f"Root status cannot be 'complete' when unmapped_required_fields is non-empty: {unmapped}.",
            )
        if cm.get("roundtrip_pass") is False and root_status == "complete":
            report.add_error(
                "CONTRACT_ROUNDTRIP_FAILED",
                "contract_mapping.roundtrip_pass",
                "Root status cannot be 'complete' when roundtrip_pass=false.",
            )

    if case_data is None:
        return

    if "case_id" in case_data and result_data.get("case_id") != case_data["case_id"]:
        report.add_error(
            "CASE_ID_MISMATCH",
            "case_id",
            f"Expected case_id={case_data['case_id']!r}, got {result_data.get('case_id')!r}.",
        )

    contract = case_data.get("output_contract")
    if contract is None:
        return

    if isinstance(cm, Mapping):
        expected_sha = hash_output_contract(contract)
        recorded_sha = cm.get("output_contract_sha256")
        if recorded_sha and recorded_sha != ("0" * 64) and recorded_sha != expected_sha:
            report.add_error(
                "CONTRACT_HASH_MISMATCH",
                "contract_mapping.output_contract_sha256",
                f"Recorded contract sha256 {recorded_sha} != actual {expected_sha}.",
            )

    target_doc = project_to_contract(result_data, case_data) if is_canonical_record(result_data) else result_data
    for target_ptr, expected_t in _extract_contract_required_paths(contract):
        exists, val = _get_json_pointer(target_doc, target_ptr)
        if not exists:
            report.add_error("CONTRACT_MISSING_FIELD", target_ptr, f"Missing required output_contract field '{target_ptr}'.")
        elif expected_t and not _matches_json_type(val, expected_t):
            report.add_error(
                "CONTRACT_TYPE_MISMATCH",
                target_ptr,
                f"Field '{target_ptr}' expected '{expected_t}', got {type(val).__name__}.",
            )


def safe_partial_result(
    case_data: Mapping[str, Any],
    error_code: str,
    error_message: str,
    run_dict: Mapping[str, Any],
) -> dict[str, Any]:
    """Construct a schema-valid partial/failed fallback record preserving case_id without hallucination."""
    case_id = str(case_data.get("case_id") or "unknown_case")
    contract = case_data.get("output_contract")
    return {
        "schema_version": "1.0.0",
        "case_id": case_id,
        "status": "failed",
        "sources": [],
        "paper_cards": [],
        "knowledge_items": [],
        "fact_ledger": [],
        "anchors": [],
        "uncertainties": [
            {
                "uncertainty_id": "unc:fatal",
                "scope": "run",
                "code": error_code,
                "message": error_message,
                "severity": "blocking",
                "affected_ids": [case_id],
            }
        ],
        "modifications": [],
        "contract_mapping": {
            "output_contract_sha256": hash_output_contract(contract) if contract is not None else ("0" * 64),
            "field_maps": [],
            "unmapped_required_fields": [p for p, _ in _extract_contract_required_paths(contract)] if contract is not None else [],
            "roundtrip_pass": False,
        },
        "run": dict(run_dict),
        "extensions": {},
    }
