"""Runtime catalog discovery with independent optional-server failures."""

from concurrent.futures import ThreadPoolExecutor
from threading import Lock

from ai.mcp.runtime import LocalMCPManager


class MCPRuntimeCatalog:
    """Load without connecting; discover trusted servers on an external lookup."""

    def __init__(self, manager=None):
        if manager is None:
            self.manager, self.errors = LocalMCPManager.from_directory()
        else:
            self.manager, self.errors = manager, {}
        self._lock = Lock()
        self._attempted = set()
        self._intents = {}
        self._revisions = {}

    def discover(self, *, eager_only=False, cancel_event=None, server_id=None):
        with self._lock:
            current = {
                name: runtime.configuration_revision
                for name, runtime in self.manager._servers.items()
                if runtime.definition.trusted
                and getattr(runtime.definition, "enabled", True)
                and not getattr(runtime.definition, "bundle_error", None)
            }
            for name in tuple(self._attempted):
                if name not in current or self._revisions.get(name) != current[name]:
                    self._attempted.discard(name)
                    self._intents.pop(name, None)
                    self.errors.pop(name, None)
                    self._revisions.pop(name, None)
            servers = [
                name for name, runtime in self.manager._servers.items()
                if runtime.definition.trusted and name not in self._attempted
                and getattr(runtime.definition, "enabled", True)
                and not getattr(runtime.definition, "bundle_error", None)
                and (server_id is None or name == server_id)
                and (not eager_only or runtime.definition.startup_mode == "eager")
            ]
            if servers:
                with ThreadPoolExecutor(max_workers=min(len(servers), 8), thread_name_prefix="mcp-discovery") as pool:
                    futures = {name: pool.submit(self.manager.discover, name, cancel_event=cancel_event) for name in servers}
                    for name, future in futures.items():
                        result = future.result()
                        if cancel_event is not None and cancel_event.is_set():
                            continue
                        runtime = self.manager._servers.get(name)
                        if (runtime is None or runtime.configuration_revision != current[name]
                                or not runtime.definition.trusted
                                or not getattr(runtime.definition, "enabled", True)
                                or getattr(runtime.definition, "bundle_error", None)):
                            continue
                        self._attempted.add(name)
                        self._revisions[name] = current[name]
                        if result.success:
                            self._intents[name] = result.data
                        else:
                            self.errors[name] = result.error
            # A different server can be revoked while another discovery waits.
            # Recheck every cached group before returning the combined catalogue.
            valid = []
            for name, values in self._intents.items():
                runtime = self.manager._servers.get(name)
                if (runtime is not None and runtime.definition.trusted
                        and getattr(runtime.definition, "enabled", True)
                        and not getattr(runtime.definition, "bundle_error", None)
                        and runtime.configuration_revision == self._revisions.get(name)):
                    valid.extend(values)
            return tuple(valid)

    def snapshot(self):
        """Return current cached capabilities without starting discovery or I/O."""
        with self._lock:
            return tuple(
                intent for name, values in self._intents.items()
                if (name in self.manager._servers
                    and self.manager._servers[name].definition.trusted
                    and getattr(self.manager._servers[name].definition, "enabled", True)
                    and not getattr(self.manager._servers[name].definition, "bundle_error", None)
                    and self.manager._servers[name].configuration_revision == self._revisions.get(name))
                for intent in values
            )

    def close(self, *, timeout_seconds=10):
        return self.manager.close(timeout_seconds=timeout_seconds)
