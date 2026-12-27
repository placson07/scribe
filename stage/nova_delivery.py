"""Staged delivery-storage integration; not wired into the released worker.

The caller must close the owner after stopping all transports. No transcript is
sent or logged by this component. It is intentionally not a transport.
"""
from pathlib import Path
from delivery_ledger import Ledger, OwnerFence
from storage18 import Store

class IsolatedStore(Store):
    def import_old(self):
        return

class DeliveryStore:
    def __init__(self, root):
        root = Path(root).resolve()
        root.mkdir(parents=True, exist_ok=True)
        self.fence = OwnerFence(root / 'delivery.lock')
        self.store = None
        try:
            self.store = IsolatedStore(root)
            self.ledger = Ledger(self.store.db, self.fence)
            self.recovered = self.ledger.recover()
        except BaseException:
            if self.store is not None:
                self.store.db.close()
            self.fence.close()
            raise

    def close(self):
        try:
            if self.store is not None:
                self.store.db.close()
                self.store = None
        finally:
            self.fence.close()

    def __enter__(self):
        return self

    def __exit__(self, *args):
        self.close()
