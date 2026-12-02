"""Request hash and sealed-value check (FR-003, SC-003, FR-002; research R2)."""

import hashlib
import json

from software_factory.errors import FactoryError, ReasonCode


def request_hash(fields: dict) -> str:
    """Return ``sha256:<hex>`` over the canonical JSON of ``fields`` minus ``request_hash``."""
    sealed = {key: value for key, value in fields.items() if key != "request_hash"}
    raw = json.dumps(
        sealed, sort_keys=True, separators=(",", ":"), ensure_ascii=False, allow_nan=False
    ).encode("utf-8")
    return "sha256:" + hashlib.sha256(raw).hexdigest()


def check_sealed_values(fields: dict) -> None:
    """Refuse any float (including NaN/inf) or non-string key anywhere in ``fields``."""
    _walk(fields, "")


def _walk(value: object, path: str) -> None:
    if isinstance(value, float):
        raise FactoryError(ReasonCode.INVALID_FIELD, field=path or None)
    if isinstance(value, dict):
        if any(not isinstance(key, str) for key in value):
            raise FactoryError(ReasonCode.INVALID_FIELD, field=path or None)
        for key, item in value.items():
            _walk(item, f"{path}.{key}" if path else key)
    elif isinstance(value, list | tuple):
        for index, item in enumerate(value):
            _walk(item, f"{path}[{index}]")
