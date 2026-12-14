"""the set of tools jarvis knows about."""

from __future__ import annotations

from jarvis.tools.base import Tool


class ToolRegistry:
    def __init__(self) -> None:
        self._tools: dict[str, Tool] = {}

    def register(self, tool: Tool) -> Tool:
        if tool.name in self._tools:
            raise ValueError(f"a tool named {tool.name} is already registered")
        self._tools[tool.name] = tool
        return tool

    def unregister(self, name: str) -> bool:
        return self._tools.pop(name, None) is not None

    def get(self, name: str) -> Tool | None:
        return self._tools.get(name)

    def names(self) -> list[str]:
        return sorted(self._tools)

    def __len__(self) -> int:
        return len(self._tools)

    def __contains__(self, name: object) -> bool:
        return name in self._tools

    def specs(self) -> list[dict]:
        """the tool list in the common json-schema form that models understand."""
        out = []
        for name in self.names():
            tool = self._tools[name]
            props = {}
            for p in tool.params:
                prop: dict = {"type": p.type, "description": p.description}
                if p.enum is not None:
                    prop["enum"] = list(p.enum)
                props[p.name] = prop
            out.append({
                "name": tool.name,
                "description": tool.description,
                "parameters": {
                    "type": "object",
                    "properties": props,
                    "required": [p.name for p in tool.params if p.required and p.default is None],
                },
            })
        return out
