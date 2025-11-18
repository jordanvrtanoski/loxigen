"""Naming utilities for the C++ backend."""

from __future__ import annotations


def _split_parts(identifier: str) -> list[str]:
    return [part for part in identifier.strip('_').split('_') if part]


def pascal_case(identifier: str) -> str:
    parts = _split_parts(identifier)
    return "".join(part.capitalize() for part in parts)


def camel_case(identifier: str) -> str:
    pascal = pascal_case(identifier)
    return pascal[:1].lower() + pascal[1:] if pascal else ""


def class_name(ir_name: str) -> str:
    """Convert an IR class name (e.g. of_hello) into PascalCase."""

    if ir_name.startswith("of_"):
        ir_name = ir_name[3:]
    return pascal_case(ir_name)


def field_accessor(name: str) -> str:
    return camel_case(name)


def field_setter(name: str) -> str:
    return f"set{pascal_case(name)}"


def snake_case(identifier: str) -> str:
    parts = _split_parts(identifier)
    return "_".join(part.lower() for part in parts)


def constant_name(identifier: str) -> str:
    return snake_case(identifier).upper()
