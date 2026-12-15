"""Pure-stdlib JSON Schema Draft 2020-12 validator and dynamic Harbor output_contract mapper."""

from __future__ import annotations

import hashlib
from copy import deepcopy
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
        if not _validate_schema_node(value, target, root_schema, path, report):
            return False
        # Draft 2020-12 applies sibling constraints too (e.g. minimum on nullable integers).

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


def _escape(key: str) -> str:
    return key.replace("~", "~0").replace("/", "~1")


def _parts(pointer: str) -> list[str]:
    if not pointer:
        return []
    if not pointer.startswith("/"):
        raise ValueError(f"Expected JSON Pointer, got {pointer!r}")
    return [part.replace("~1", "/").replace("~0", "~") for part in pointer[1:].split("/")]


def _get_json_pointer(doc: Any, pointer: str) -> tuple[bool, Any]:
    cur = doc
    for part in _parts(pointer):
        if isinstance(cur, Mapping) and part in cur:
            cur = cur[part]
        elif isinstance(cur, list) and part.isdecimal() and int(part) < len(cur):
            cur = cur[int(part)]
        else:
            return False, None
    return True, cur


def _set_json_pointer(doc: dict[str, Any], pointer: str, value: Any) -> None:
    parts = _parts(pointer)
    if not parts:
        raise ValueError("Cannot replace the projection root")
    cur: Any = doc
    for idx, part in enumerate(parts):
        last = idx == len(parts) - 1
        child = deepcopy(value) if last else ([] if parts[idx + 1].isdecimal() else {})
        if isinstance(cur, dict):
            if last and part in cur and canonical_json(cur[part]) != canonical_json(value):
                raise ValueError(f"Conflicting field mappings at {pointer}")
            cur = cur.setdefault(part, child)
        elif isinstance(cur, list) and part.isdecimal() and int(part) <= len(cur):
            if int(part) == len(cur):
                cur.append(child)
            elif last and canonical_json(cur[int(part)]) != canonical_json(value):
                raise ValueError(f"Conflicting field mappings at {pointer}")
            cur = cur[int(part)]
        else:
            raise ValueError(f"Invalid or sparse target path {pointer}")


def _fields(contract: Any) -> dict[str, Any]:
    """The competition asks for every declared field, including optional properties."""
    if isinstance(contract, list):
        if not all(isinstance(k, str) for k in contract):
            raise ValueError("Contract field list must contain names")
        return dict.fromkeys(contract)
    if not isinstance(contract, Mapping):
        raise ValueError("Expected a contract object or field list")
    if any(k in contract for k in ("properties", "required", "required_fields", "fields")):
        names = contract.get("required") or contract.get("required_fields") or []
        props = contract.get("properties", contract.get("fields", {}))
        if isinstance(props, list):
            props = _fields(props)
        if not isinstance(props, Mapping) or not isinstance(names, list):
            raise ValueError("Invalid properties or required fields")
        return {**_fields(names), **props}
    return dict(contract)


def _extract_contract_required_paths(contract: Any, prefix: str = "") -> list[tuple[str, Any]]:
    paths = []
    for k, spec in _fields(contract).items():
        path = f"{prefix}/{_escape(k)}"
        if isinstance(spec, Mapping):
            t = spec.get("type", "object")
            paths.append((path, t))
            if t == "object" and ("type" not in spec or any(
                key in spec for key in ("properties", "required", "required_fields", "fields")
            )):
                paths.extend(_extract_contract_required_paths(spec, path))
        else:
            paths.append((path, spec if isinstance(spec, str) else None))
    return paths


def _check_contract_value(value: Any, spec: Any, path: str, report: VerificationReport) -> None:
    if isinstance(spec, Mapping):
        t = spec.get("type", "object" if spec else None)
    else:
        t = spec if isinstance(spec, str) else None
    if t and not any(_matches_json_type(value, kind) for kind in (t if isinstance(t, list) else [t])):
        report.add_error("CONTRACT_TYPE_MISMATCH", path, f"Expected {t}, got {type(value).__name__}.")
        return
    if not isinstance(spec, Mapping):
        return
    if "enum" in spec and value not in spec["enum"]:
        report.add_error("CONTRACT_ENUM_MISMATCH", path, f"Expected one of {spec['enum']}.")
    if isinstance(value, list) and isinstance(spec.get("items"), Mapping):
        for i, item in enumerate(value):
            _check_contract_value(item, spec["items"], f"{path}/{i}", report)
    if isinstance(value, Mapping) and ("type" not in spec or any(
        k in spec for k in ("properties", "fields", "required", "required_fields")
    )):
        _check_fields(value, spec, path, report)


def _check_fields(doc: Mapping[str, Any], contract: Any, prefix: str, report: VerificationReport) -> None:
    fields = _fields(contract)
    for key, spec in fields.items():
        path = f"{prefix}/{_escape(key)}"
        if key not in doc:
            report.add_error("CONTRACT_MISSING_FIELD", path, "Missing declared output field.")
        else:
            _check_contract_value(doc[key], spec, path, report)
    if isinstance(contract, Mapping) and contract.get("additionalProperties") is False:
        for key in doc.keys() - fields.keys() - ({"case_id"} if not prefix else set()):
            report.add_error("CONTRACT_EXTRA_FIELD", prefix + "/" + key, "Unexpected output field.")


def project_to_contract(canonical_record: Mapping[str, Any], case_data: Mapping[str, Any]) -> dict[str, Any]:
    contract = case_data.get("output_contract")
    projected = {"case_id": case_data["case_id"]} if "case_id" in case_data else {}
    cm = canonical_record.get("contract_mapping") or {}
    targets = []
    for fmap in cm.get("field_maps") or []:
        source, target = fmap["source_path"], fmap["target_path"]
        parts = _parts(target)
        if any(parts[:len(old)] == old or old[:len(parts)] == parts for old in targets):
            raise ValueError(f"Overlapping projection target {target}")
        targets.append(parts)
        found, val = _get_json_pointer(canonical_record, source)
        if found and (val is not None or fmap.get("preserve_null", True)):
            _set_json_pointer(projected, target, val)
        elif fmap.get("required"):
            raise ValueError(f"Required mapping cannot resolve {source} -> {target}")
    for target, _ in _extract_contract_required_paths(contract or {}):
        if not _get_json_pointer(projected, target)[0]:
            found, val = _get_json_pointer(canonical_record, target)
            if found:
                _set_json_pointer(projected, target, val)
    return projected


def is_canonical_record(data: Mapping[str, Any]) -> bool:
    return "contract_mapping" in data or {"schema_version", "run", "anchors"} <= data.keys()


def verify_output_contract(
    result_data: Mapping[str, Any],
    case_data: Mapping[str, Any] | None,
    report: VerificationReport,
    *,
    projected: bool | None = None,
) -> None:
    if projected is None:
        projected = not is_canonical_record(result_data)
    cm = None if projected else result_data.get("contract_mapping")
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
        if recorded_sha != expected_sha:
            report.add_error(
                "CONTRACT_HASH_MISMATCH",
                "contract_mapping.output_contract_sha256",
                f"Recorded contract sha256 {recorded_sha} != actual {expected_sha}.",
            )

    try:
        target_doc = result_data if projected else project_to_contract(result_data, case_data)
        _check_fields(target_doc, contract, "", report)
    except (ValueError, TypeError, KeyError, AttributeError) as exc:
        report.add_error("CONTRACT_MAPPING_ERROR", "contract_mapping", str(exc))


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
                "affected_ids": [],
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
