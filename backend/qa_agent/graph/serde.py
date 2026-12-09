"""Checkpoint serializer that explicitly trusts our own model classes.

LangGraph warns (and will soon refuse) to load unregistered types from a checkpoint. Our
state holds pydantic models and enums from ``qa_agent.models``; list exactly those.
"""

import importlib
import inspect
import pkgutil
from enum import Enum

from langgraph.checkpoint.serde.jsonplus import JsonPlusSerializer
from pydantic import BaseModel

import qa_agent.models as models_pkg


def _own_types() -> list[tuple[str, str]]:
    found: list[tuple[str, str]] = []
    for info in pkgutil.iter_modules(models_pkg.__path__, prefix=f"{models_pkg.__name__}."):
        module = importlib.import_module(info.name)
        for name, obj in inspect.getmembers(module, inspect.isclass):
            if obj.__module__ == info.name and issubclass(obj, BaseModel | Enum):
                found.append((info.name, name))
    return found


def checkpoint_serde() -> JsonPlusSerializer:
    return JsonPlusSerializer(allowed_msgpack_modules=_own_types())
