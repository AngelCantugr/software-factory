"""Plain records and events for store-level tests: the shapes the core hands a store."""

NOW = "2026-01-01T12:00:00+00:00"
ORDER_A = "ord_00000000000000a1"
ORDER_B = "ord_00000000000000b2"
HASH = "sha256:" + "ab" * 32


def record(order_id=ORDER_A, **fields):
    return {
        "order_id": order_id,
        "status": "draft",
        "repo": "repo-a",
        "created_at": NOW,
        "updated_at": NOW,
        "draft": {"intent": "x"},
        "approval": None,
        "launch_attempt": None,
        "response": None,
        "reason": None,
        **fields,
    }


def event(type_="created", from_status=None, to_status="draft", actor="operator", at=NOW, **extra):
    return {
        "type": type_,
        "actor": actor,
        "reason": None,
        "from_status": from_status,
        "to_status": to_status,
        "at": at,
        **extra,
    }


MARKER = {"pid": 4242, "process_token": "tok", "started_at": NOW, "pid_start": 99}


def seal(store, order_id=ORDER_A, request=None):
    """Create a draft order and seal it; returns the sealed record."""
    store.create_order(record(order_id), event())
    draft = store.read_order(order_id)
    body = request if request is not None else {"order_id": order_id, "request_hash": HASH}
    return store.commit(
        order_id,
        {**draft, "status": "sealed", "draft": None},
        event("sealed", "draft", "sealed"),
        1,
        request=body,
    )


def dispatch(store, order_id=ORDER_A, marker=MARKER):
    """Dispatch a sealed order: approval, attempt marker, launching."""
    order = store.read_order(order_id)
    return store.commit(
        order_id,
        {
            **order,
            "status": "launching",
            "approval": {"source": "operator_signal", "request_hash": HASH, "at": NOW},
            "launch_attempt": marker,
        },
        event(
            "dispatched", "sealed", "launching",
            request_hash=HASH, approval_source="operator_signal",
        ),
        order["version"],
    )
