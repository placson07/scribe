"""Staged Notepad delivery; never automatically acknowledges a dispatched write."""
import time, uuid

def deliver(ledger, store, keys, destination, record_id, text):
    if not destination or not text or '\x00' in text or keys.dest is not destination or keys.capture() != destination or keys.dest is not destination:
        return 'blocked'
    row = store.db.execute('SELECT rev FROM records WHERE id=?', (record_id,)).fetchone()
    if row is None: return 'blocked'
    revision = row[0]
    request, ticket = uuid.uuid4().hex, uuid.uuid4().hex
    deadline = time.time() + 5
    if not ledger.claim(request, ticket, record_id, revision, deadline):
        return 'blocked'
    try:
        if keys.dest is not destination or keys.capture() != destination or keys.dest is not destination or time.time() >= deadline:
            ledger.cancel_reserved(request)
            return 'blocked'
        payload = ledger.begin(request)
        if payload is None:
            ledger.cancel_reserved(request)
            return 'blocked'
        if payload != text or keys.dest is not destination or keys.capture() != destination or keys.dest is not destination or time.time() >= deadline:
            return 'blocked' if ledger.cancel_before_dispatch(request) else 'uncertain'
        # From this point even an exception or a false result may be a late write.
        try:
            keys.insert(destination, payload, deadline)
        finally:
            ledger.finish(request, 'uncertain')
        return 'uncertain'
    except Exception:
        # Conservatively retain any attempt that reached the sending state.
        state = ledger.status(request)
        if state == 'reserved': ledger.cancel_reserved(request)
        elif state == 'sending': ledger.finish(request, 'uncertain')
        return 'uncertain' if state in ('sending', 'uncertain') else 'blocked'

