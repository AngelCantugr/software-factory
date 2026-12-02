"""Per-order store: path safety, creation, enumeration (scaffold)."""


class Store:
    def __init__(self, store_root, *, ids=None):
        raise NotImplementedError

    def create_order(self, record):
        raise NotImplementedError

    def read_order(self, order_id):
        raise NotImplementedError

    def list_order_ids(self):
        raise NotImplementedError
