"""High-level helpers that shape the IR for the C++ backend."""

from __future__ import annotations

from dataclasses import dataclass
import re
from typing import Iterable, List, Sequence

import loxi_globals
from loxi_ir import (
    OFDataMember,
    OFEnum,
    OFEnumEntry,
    OFFieldLengthMember,
    OFLengthMember,
    OFPadMember,
    OFTypeMember,
)

from . import naming, type_maps


@dataclass(frozen=True)
class TargetVersion:
    """Minimal representation of a target OpenFlow version."""

    label: str
    wire: int
    enum_name: str


@dataclass(frozen=True)
class Field:
    """Description of a single data member exposed on a generated class."""

    name: str
    cpp_name: str
    setter_name: str
    cpp_type: str
    include: str | None
    has_accessor: bool
    c_getter: str
    c_setter: str
    kind: str = "scalar"
    pass_by_const_ref: bool = False
    getter_accessor: str | None = None
    setter_argument: str | None = None


@dataclass(frozen=True)
class BuilderParam:
    """Metadata about a single argument exposed on a builder helper."""

    name: str
    cpp_type: str
    field: Field


@dataclass(frozen=True)
class MessageClass:
    ir_name: str
    cpp_name: str
    fields: Sequence[Field]
    c_typedef: str
    c_new: str
    c_init: str
    object_id: str
    builder_name: str
    builder_params: Sequence[BuilderParam]


@dataclass(frozen=True)
class GeneratedClass:
    ir_name: str
    cpp_name: str
    fields: Sequence[Field]
    c_typedef: str
    c_new: str
    c_init: str
    object_id: str
    builder_name: str
    helper: HelperMetadata | None = None


@dataclass(frozen=True)
class HelperMetadata:
    path: Sequence[str]
    namespaces: Sequence[str]
    leaf: str

    @property
    def qualified(self) -> str:
        if not self.namespaces:
            return self.leaf
        return "::".join((*self.namespaces, self.leaf))


@dataclass(frozen=True)
class HelperFunction:
    namespaces: Sequence[str]
    name: str
    target: GeneratedClass


@dataclass(frozen=True)
class EnumEntryModel:
    cpp_name: str
    value: int


@dataclass(frozen=True)
class EnumModel:
    ir_name: str
    cpp_name: str
    entries: Sequence[EnumEntryModel]
    underlying: str
    include: str | None
    is_bitmask: bool


def collect_versions() -> List[TargetVersion]:
    """Return currently requested OF versions as TargetVersion objects."""

    versions: Iterable[loxi_globals.OFVersion] = loxi_globals.OFVersions.target_versions
    return [
        TargetVersion(
            label=v.version,
            wire=v.wire_version,
            enum_name=f"v{v.version.replace('.', '_').replace('-', '_')}",
        )
        for v in versions
    ]


def _is_structural(member) -> bool:
    return isinstance(member, (OFPadMember, OFLengthMember, OFFieldLengthMember))


_LIST_RE = re.compile(r"^list\((?P<inner>[A-Za-z0-9_]+)\)$")


def _classify_member(member: OFDataMember) -> str:
    oftype = (member.oftype or "").strip()
    if oftype == "of_match_t":
        return "match"
    match = _LIST_RE.match(oftype)
    if match:
        inner = match.group("inner")
        if inner == "of_instruction_t":
            return "instruction_list"
        if inner == "of_action_t":
            return "action_list"
        return "list"
    return "scalar"


def _strip_of_prefix(name: str) -> str:
    return name[3:] if name.startswith("of_") else name


def _normalize_helper_segment(segment: str) -> str:
    return naming.snake_case(segment)


def _helper_segment(current: str, parent: str | None, root: str) -> str | None:
    parent = parent or ""
    prefix = f"{parent}_" if parent else ""
    if prefix and current.startswith(prefix):
        fragment = current[len(prefix) :]
        if fragment:
            return _normalize_helper_segment(fragment)
    if parent and current.startswith(parent):
        fragment = current[len(parent) :].lstrip("_")
        if fragment:
            return _normalize_helper_segment(fragment)
    root_prefix = f"{root}_"
    if current.startswith(root_prefix):
        fragment = current[len(root_prefix) :]
        if fragment:
            return _normalize_helper_segment(fragment)
    if current == root:
        return None
    return _normalize_helper_segment(current)


def _helper_path(of_class, root_name: str) -> tuple[str, ...]:
    segments: List[str] = []
    current = of_class
    normalized_root = _strip_of_prefix(root_name)
    while current and current.name != root_name:
        parent = current.superclass
        if parent is None:
            break
        current_name = _strip_of_prefix(current.name)
        parent_name = _strip_of_prefix(parent.name) if parent else ""
        segment = _helper_segment(current_name, parent_name, normalized_root)
        if segment:
            segments.append(segment)
        current = parent
    segments.reverse()
    return tuple(segments)


def _build_helper_metadata(of_class, root_name: str) -> HelperMetadata | None:
    path = _helper_path(of_class, root_name)
    if not path:
        return None
    namespaces = tuple(path[:-1])
    leaf = path[-1]
    return HelperMetadata(path=path, namespaces=namespaces, leaf=leaf)


def _helper_sort_key(cls: GeneratedClass) -> tuple[str, ...]:
    helper = cls.helper
    if helper:
        return tuple(helper.path)
    return (cls.builder_name,)


def _build_helper_functions(classes: Sequence[GeneratedClass]) -> List[HelperFunction]:
    helpers: List[HelperFunction] = []
    for cls in sorted(classes, key=_helper_sort_key):
        helper = cls.helper
        if helper:
            namespaces = tuple(helper.namespaces)
            func_name = helper.leaf
        else:
            namespaces = ()
            func_name = cls.builder_name
        helpers.append(HelperFunction(namespaces=namespaces, name=func_name, target=cls))
    return helpers


def _build_field(owner_name: str, member: OFDataMember) -> Field:
    type_info = type_maps.resolve(member.oftype)
    prefix = owner_name
    kind = _classify_member(member)
    return Field(
        name=member.name,
        cpp_name=naming.field_accessor(member.name),
        setter_name=naming.field_setter(member.name),
        cpp_type=type_info.cpp_type,
        include=type_info.include,
        has_accessor=not type_info.is_fallback,
        c_getter=f"{prefix}_{member.name}_get",
        c_setter=f"{prefix}_{member.name}_set",
        kind=kind,
        pass_by_const_ref=type_info.pass_by_const_ref,
        getter_accessor=type_info.getter_accessor,
        setter_argument=type_info.setter_argument,
    )


def collect_messages() -> List[MessageClass]:
    """Return unified OpenFlow message classes with their data members."""

    unified = getattr(loxi_globals, "unified", None)
    if unified is None:
        return []
    classes: List[MessageClass] = []
    for of_class in unified.classes:
        if not getattr(of_class, "is_message", False):
            continue

        fields: List[Field] = []
        builder_params: List[BuilderParam] = []
        for member in of_class.members:
            if isinstance(member, OFDataMember) and not _is_structural(member):
                field = _build_field(of_class.name, member)
                fields.append(field)
                if field.kind in {"match", "instruction_list", "action_list"} and field.has_accessor:
                    cpp_type = field.cpp_type
                    if field.kind == "match":
                        cpp_type = f"const {cpp_type}&"
                    elif field.kind in {"instruction_list", "action_list"}:
                        cpp_type = f"const {cpp_type}&"
                    builder_params.append(
                        BuilderParam(
                            name=field.cpp_name,
                            cpp_type=cpp_type,
                            field=field,
                        )
                    )

        classes.append(
            MessageClass(
                ir_name=of_class.name,
                cpp_name=naming.class_name(of_class.name),
                fields=tuple(fields),
                c_typedef=f"{of_class.name}_t",
                c_new=f"{of_class.name}_new",
                c_init=f"{of_class.name}_init",
                object_id=naming.constant_name(of_class.name),
                builder_name=naming.snake_case(of_class.name[3:] if of_class.name.startswith("of_") else of_class.name),
                builder_params=tuple(builder_params),
            )
        )
    return classes


def _collect_generated_classes(
    predicate,
    skip: set[str] | None = None,
    helper_root: str | None = None,
) -> List[GeneratedClass]:
    unified = getattr(loxi_globals, "unified", None)
    if unified is None:
        return []
    classes: List[GeneratedClass] = []
    skip = skip or set()
    for of_class in unified.classes:
        if not predicate(of_class):
            continue
        if of_class.name in skip:
            continue
        fields = [
            _build_field(of_class.name, member)
            for member in of_class.members
            if isinstance(member, OFDataMember) and not _is_structural(member)
        ]
        helper = _build_helper_metadata(of_class, helper_root) if helper_root else None
        classes.append(
            GeneratedClass(
                ir_name=of_class.name,
                cpp_name=naming.class_name(of_class.name),
                fields=tuple(fields),
                c_typedef=f"{of_class.name}_t",
                c_new=f"{of_class.name}_new",
                c_init=f"{of_class.name}_init",
                object_id=naming.constant_name(of_class.name),
                builder_name=naming.snake_case(of_class.name[3:] if of_class.name.startswith("of_") else of_class.name),
                helper=helper,
            )
        )
    return classes


def collect_actions() -> List[GeneratedClass]:
    return _collect_generated_classes(
        lambda cls: getattr(cls, "is_action", False),
        skip={"of_action"},
        helper_root="of_action",
    )


def collect_instructions() -> List[GeneratedClass]:
    return _collect_generated_classes(
        lambda cls: getattr(cls, "is_instruction", False),
        skip={"of_instruction"},
        helper_root="of_instruction",
    )


def _build_enum_entry(entry: OFEnumEntry) -> EnumEntryModel:
    return EnumEntryModel(cpp_name=entry.name, value=entry.value)


_TYPE_LIMITS = {
    "std::uint8_t": (0, 0xFF),
    "std::uint16_t": (0, 0xFFFF),
    "std::uint32_t": (0, 0xFFFFFFFF),
    "std::int8_t": (-0x80, 0x7F),
    "std::int16_t": (-0x8000, 0x7FFF),
    "std::int32_t": (-0x80000000, 0x7FFFFFFF),
}


def _fits_in_type(value: int, cpp_type: str) -> bool:
    limits = _TYPE_LIMITS.get(cpp_type)
    if limits is None:
        return True
    low, high = limits
    return low <= value <= high


def collect_enums() -> List[EnumModel]:
    unified = getattr(loxi_globals, "unified", None)
    if unified is None:
        return []
    enums: List[EnumModel] = []
    for enum in unified.enums:
        type_info = type_maps.resolve(enum.params.get("wire_type", "uint32_t"))
        entries = tuple(_build_enum_entry(e) for e in enum.entries)
        if any(not _fits_in_type(entry.value, type_info.cpp_type) for entry in entries):
            type_info = type_maps.resolve("uint32_t")
        enums.append(
            EnumModel(
                ir_name=enum.name,
                cpp_name=naming.class_name(enum.name),
                entries=entries,
                underlying=type_info.cpp_type,
                include=type_info.include,
                is_bitmask=(enum.params.get("bitmask") == "True"),
            )
        )
    return enums


def build_context():
    """Return the default template context used for bootstrap templates."""

    versions = collect_versions()
    messages = collect_messages()
    actions = collect_actions()
    instructions = collect_instructions()
    action_helpers = _build_helper_functions(actions)
    instruction_helpers = _build_helper_functions(instructions)
    enums = collect_enums()
    message_includes = sorted(
        {
            field.include
            for msg in messages
            for field in msg.fields
            if field.include and field.has_accessor
        }
    )
    action_includes = sorted(
        {
            field.include
            for action in actions
            for field in action.fields
            if field.include and field.has_accessor
        }
    )
    instruction_includes = sorted(
        {
            field.include
            for inst in instructions
            for field in inst.fields
            if field.include and field.has_accessor
        }
    )
    enum_includes = sorted({enum.include for enum in enums if enum.include})
    default_version = versions[-1] if versions else None
    default_version_cpp = f"Version::{default_version.enum_name}" if default_version else None
    return {
        "versions": versions,
        "default_version": default_version,
        "default_version_cpp": default_version_cpp,
        "namespace": "ofp",
        "cmake_source_dir": "${CMAKE_CURRENT_SOURCE_DIR}",
        "messages": messages,
        "actions": actions,
        "instructions": instructions,
        "action_helpers": action_helpers,
        "instruction_helpers": instruction_helpers,
        "message_includes": message_includes,
        "action_includes": action_includes,
        "instruction_includes": instruction_includes,
        "enums": enums,
        "enum_includes": enum_includes,
    }
