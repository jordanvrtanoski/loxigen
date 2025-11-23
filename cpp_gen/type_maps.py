"""C++ type mapping helpers for IR scalar types."""

from __future__ import annotations

import re
from dataclasses import dataclass

import loxi_globals

from . import naming


@dataclass(frozen=True)
class TypeInfo:
    cpp_type: str
    include: str | None = None
    is_fallback: bool = False
    pass_by_const_ref: bool = False
    getter_accessor: str | None = None
    setter_argument: str | None = None
    is_enum: bool = False


_OCTETS_TYPE = TypeInfo(
    "Octets",
    include='"ofp/types.hpp"',
    pass_by_const_ref=True,
    getter_accessor="value.mutable_raw_for_get()",
    setter_argument="const_cast<of_octets_t*>(value.raw())",
)


_PRIMITIVE_MAP = {
    "uint8_t": TypeInfo("std::uint8_t", include="<cstdint>"),
    "uint16_t": TypeInfo("std::uint16_t", include="<cstdint>"),
    "uint32_t": TypeInfo("std::uint32_t", include="<cstdint>"),
    "uint64_t": TypeInfo("std::uint64_t", include="<cstdint>"),
    "int8_t": TypeInfo("std::int8_t", include="<cstdint>"),
    "int16_t": TypeInfo("std::int16_t", include="<cstdint>"),
    "int32_t": TypeInfo("std::int32_t", include="<cstdint>"),
    "int64_t": TypeInfo("std::int64_t", include="<cstdint>"),
    "bool": TypeInfo("bool"),
}

_SPECIAL_TYPES = {
    "of_match_t": TypeInfo("Match", include='"ofp/match.hpp"'),
    "of_mac_addr_t": TypeInfo(
        "MacAddress",
        include='"ofp/types.hpp"',
        pass_by_const_ref=True,
        getter_accessor="value.mutable_raw()",
        setter_argument="value.raw()",
    ),
    "of_ipv4_t": TypeInfo(
        "IPv4Address",
        include='"ofp/types.hpp"',
        getter_accessor="value.mutable_raw()",
        setter_argument="value.raw()",
    ),
    "of_ipv6_t": TypeInfo(
        "IPv6Address",
        include='"ofp/types.hpp"',
        pass_by_const_ref=True,
        getter_accessor="value.mutable_raw()",
        setter_argument="value.raw()",
    ),
    "of_port_no_t": TypeInfo(
        "PortNumber",
        include='"ofp/types.hpp"',
        pass_by_const_ref=True,
        getter_accessor="value.mutable_raw()",
        setter_argument="value.raw()",
    ),
    "of_checksum_128_t": TypeInfo(
        "Checksum128",
        include='"ofp/types.hpp"',
        pass_by_const_ref=True,
        getter_accessor="value.mutable_raw()",
        setter_argument="value.raw()",
    ),
    "of_octets_t": _OCTETS_TYPE,
}

_ARRAY_RE = re.compile(r"^(?P<base>[A-Za-z0-9_]+)\[(?P<size>\d+)\]$")
_LIST_RE = re.compile(r"^list\((?P<inner>[A-Za-z0-9_]+)\)$")
_ENUM_RE = re.compile(r"^enum\s+(?P<name>[A-Za-z0-9_]+)$")

_LIST_SPECIALS = {
    "of_instruction_t": TypeInfo("InstructionList", include='"ofp/instructions.hpp"'),
    "of_action_t": TypeInfo("ActionList", include='"ofp/actions.hpp"'),
    "of_bsn_tlv_t": TypeInfo("BsnTlvList", include='"ofp/bsn_tlv.hpp"'),
    "of_table_feature_prop_t": TypeInfo("TableFeaturePropList", include='"ofp/table_feature_props.hpp"'),
    "of_action_id_t": TypeInfo("ActionIdList", include='"ofp/action_ids.hpp"'),
}


def _stdint_guess(oftype: str) -> TypeInfo | None:
    match = re.match(r"u?int(8|16|32|64)_t", oftype)
    if match:
        width = match.group(1)
        prefix = "std::u" if oftype.startswith("u") else "std::"
        return TypeInfo(f"{prefix}int{width}_t", include="<cstdint>")
    return None


def _array_type(base: str, size: int) -> TypeInfo:
    base_info = resolve(base)
    return TypeInfo(
        f"std::array<{base_info.cpp_type}, {size}>",
        include="<array>",
        is_fallback=base_info.is_fallback,
    )


def resolve(oftype: str) -> TypeInfo:
    """Return the TypeInfo for the given IR scalar type string."""

    if not oftype:
        return TypeInfo("std::uint32_t", include="<cstdint>")

    normalized = oftype.strip()

    list_match = _LIST_RE.match(normalized)
    if list_match:
        inner = list_match.group("inner")
        special = _LIST_SPECIALS.get(inner)
        if special:
            return special

    array_match = _ARRAY_RE.match(normalized)
    if array_match:
        base = array_match.group("base")
        size = int(array_match.group("size"))
        return _array_type(base, size)

    if normalized in _SPECIAL_TYPES:
        return _SPECIAL_TYPES[normalized]

    enum_name = None
    enum_match = _ENUM_RE.match(normalized)
    if enum_match:
        enum_name = enum_match.group("name")
    elif normalized.startswith("ofp_"):
        enum_name = normalized
    if enum_name:
        resolved_enum = _resolve_enum_type(enum_name)
        if resolved_enum:
            return resolved_enum

    if normalized in _PRIMITIVE_MAP:
        return _PRIMITIVE_MAP[normalized]

    guessed = _stdint_guess(normalized)
    if guessed:
        return guessed

    # Default to unsigned 32-bit if no better match is known.
    return TypeInfo("std::uint32_t", include="<cstdint>", is_fallback=True)
def _resolve_enum_type(enum_name: str) -> TypeInfo | None:
    unified = getattr(loxi_globals, "unified", None)
    if unified is None:
        return None
    for enum in getattr(unified, "enums", ()):  # type: ignore[attr-defined]
        if enum.name == enum_name:
            return TypeInfo(
                naming.class_name(enum_name),
                include='"ofp/enums.hpp"',
                is_enum=True,
            )
    return None
