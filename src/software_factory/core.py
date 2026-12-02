"""Order core scaffold (no behavior; implemented by the GREEN tasks)."""


class OrderCore:
    def __init__(self, store_root, runners, *, clock=None, ids=None, launch_grace=60):
        pass

    def create_order(self, actor, fields):
        return None

    def update_draft(self, actor, order_id, fields):
        return None
