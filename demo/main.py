"""Minimal application for testing deployment before connecting hardware."""
import signal
import threading

stop = threading.Event()
for signum in (signal.SIGTERM, signal.SIGINT):
    signal.signal(signum, lambda *_: stop.set())

print("RPiAnsible demo started", flush=True)
stop.wait()
print("RPiAnsible demo stopped", flush=True)
