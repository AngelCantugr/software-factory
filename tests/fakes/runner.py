"""Fake runner with a durable JSONL call log (research R6). Scaffold only; see T086."""


class FakeRunner:
    def __init__(self, log_path) -> None:
        self.log_path = log_path

    def launch(self, order_id, launch_description):
        return None

    def lookup(self, order_id):
        return None

    def launch_count(self, order_id):
        return None

    def lookup_count(self, order_id):
        return None

    def raise_on_launch(self, exc) -> None:
        return None

    def block_launch(self) -> None:
        return None

    def release(self) -> None:
        return None

    def exit_after_launch(self, code) -> None:
        return None
