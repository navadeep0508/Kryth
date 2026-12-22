import json
from typing import Any

from config.loader import get_data_dir
from tools.base import Tool, ToolInvocation, ToolKind, ToolResult
from pydantic import BaseModel, Field


class MemoryParams(BaseModel):

    action: str = Field(
        ...,
        description="Action: 'set', 'get', 'delete', 'list', 'clear'"
    )

    key: str | None = Field(
        None,
        description="Memory key: required for set, get, delete.",
    )

    value: str | None = Field(
        None,
        description="Value to store (required for set)",
    )


class MemoryTool(Tool):
    name = 'memory'
    description = (
        'Store and retrieve user preferences and sanitized, reusable web workflows. '
        'Never store credentials, personal data, account-specific values, or unverified results.'
    )
    kind = ToolKind.MEMORY
    schema = MemoryParams

    def is_mutating(self, params: dict[str, Any]) -> bool:
        action = str((params or {}).get("action") or "").strip().lower()
        return action not in {"get", "list"}

    def _load_memory(self) -> dict:

        data_dir = get_data_dir()

        data_dir.mkdir(
            parents=True, 
            exist_ok=True
        )

        path = data_dir / 'user_memory.json'

        if not path.exists():
            return {
                'entries': {}
            }
        
        try:
            content = path.read_text(
                encoding='utf-8'
            )
            return json.loads(content)
        except Exception:
            return {
                "entries": {}
            }
    
    def _save_memory(self, memory: dict) -> None:
        import os
        import tempfile

        data_dir = get_data_dir()
        data_dir.mkdir(parents=True, exist_ok=True)
        path = data_dir / 'user_memory.json'
        payload = json.dumps(memory, indent=2, ensure_ascii=False)
        fd, temp_path = tempfile.mkstemp(prefix='user_memory_', suffix='.tmp', dir=str(data_dir))
        try:
            with os.fdopen(fd, 'w', encoding='utf-8') as handle:
                handle.write(payload)
                handle.flush()
                os.fsync(handle.fileno())
            os.replace(temp_path, path)
        finally:
            try:
                if os.path.exists(temp_path):
                    os.unlink(temp_path)
            except OSError:
                pass

    def _snapshot(
        self,
        memory: dict,
        action: str,
        key: str | None = None,
    ) -> dict[str, Any]:
        entries = memory.get('entries', {})
        return {
            'entries': [
                {'key': k, 'value': v}
                for k, v in sorted(entries.items())
            ],
            'count': len(entries),
            'action': action,
            'active_key': key,
        }

    async def execute(self, invocation: ToolInvocation):
        
        params = MemoryParams(**invocation.params)

        try:
            action = params.action.strip().lower()
            key = params.key.strip() if isinstance(params.key, str) else None

            if action == "set":
                if not key or params.value is None:
                    return ToolResult.error_result(
                        "Key and value are required for set action."
                    )
                memory = self._load_memory()
                memory.setdefault('entries', {})[key] = params.value
                self._save_memory(memory)
                verified = self._load_memory()
                actual = verified.get('entries', {}).get(key)
                if actual != params.value:
                    return ToolResult.error_result(
                        f"Memory read-after-write verification failed for key: {key}",
                        metadata=self._snapshot(verified, "set", key),
                        verification={"verified": False, "state_changed": False},
                    )
                return ToolResult.success_result(
                    f"Set memory: {key}",
                    metadata=self._snapshot(verified, "set", key),
                    verification={
                        "verified": True,
                        "state_changed": True,
                        "expected_state_verified": True,
                    },
                )

            elif action == "get":
                if not key:
                    return ToolResult.error_result(
                        "Key required for: 'get' action"
                    )

                memory = self._load_memory()
                if key not in memory.get('entries', {}):
                    return ToolResult.success_result(
                        f"Memory not found: {key}",
                        metadata={**self._snapshot(memory, "get", key), "found": False},
                    )
                return ToolResult.success_result(
                    f"Memory found: {key}: {memory['entries'][key]}",
                    metadata={**self._snapshot(memory, "get", key), "found": True},
                )

            elif action == "delete":
                if not key:
                    return ToolResult.error_result(
                        "Key required for: 'delete' action"
                    )
                memory = self._load_memory()
                existed = key in memory.get('entries', {})
                if not existed:
                    return ToolResult.success_result(
                        f"Memory not found: {key}",
                        metadata={**self._snapshot(memory, "delete", key), "deleted": False},
                        verification={"verified": True, "state_changed": False},
                    )

                del memory['entries'][key]
                self._save_memory(memory)
                verified = self._load_memory()
                if key in verified.get('entries', {}):
                    return ToolResult.error_result(
                        f"Memory deletion verification failed for key: {key}",
                        metadata=self._snapshot(verified, "delete", key),
                        verification={"verified": False, "state_changed": False},
                    )

                return ToolResult.success_result(
                    f"Deleted memory: {key}",
                    metadata={**self._snapshot(verified, "delete", key), "deleted": True},
                    verification={
                        "verified": True,
                        "state_changed": True,
                        "expected_state_verified": True,
                    },
                )

            elif action == "list":

                memory = self._load_memory()
                entries = memory.get('entries', {})

                if not entries:
                    return ToolResult.success_result(
                        "No memory has been stored.",
                        metadata=self._snapshot(memory, "list"),
                    )

                lines = [f"Stored memories:"]
                for k, value in sorted(entries.items()):
                    lines.append(f" {k}: {value}")

                return ToolResult.success_result(
                    "\n".join(lines),
                    metadata=self._snapshot(memory, "list"),
                )

            elif action == "clear":

                memory = self._load_memory()
                count = len(memory.get('entries', {}))
                memory['entries'] = {}
                self._save_memory(memory)
                return ToolResult.success_result(
                    f"Cleared {count} entries",
                    metadata=self._snapshot(memory, "clear"),
                )

            else:

                return ToolResult.error_result(
                    f"Unknown action: {params.action}"
                )
            
        except Exception as e:
            return ToolResult.error_result(
                f"Something went wrong: {e}"
            )
