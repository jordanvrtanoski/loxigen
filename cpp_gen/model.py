"""High-level helpers that shape the IR for the C++ backend."""

from __future__ import annotations

from dataclasses import dataclass
import os
import re
from typing import Dict, Iterable, List, Sequence

import loxi_globals
from loxi_ir import (
    OFDataMember,
    OFDiscriminatorMember,
    OFEnum,
    OFEnumEntry,
    OFFieldLengthMember,
    OFLengthMember,
    OFPadMember,
    OFTypeMember,
)

from . import naming, type_maps
from . import loci_parser

# Global cache of LOCI function signatures
_LOCI_SIGNATURES: Dict[str, loci_parser.LociSignature] = {}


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
    is_enum: bool = False
    getter_returns_void: bool = False
    setter_returns_void: bool = True  # Most LOCI setters return void
    getter_returns_pointer: bool = False  # True if LOCI getter returns a pointer directly
    getter_param_type: str | None = None  # The C type expected by LOCI getter (e.g., "std::uint16_t")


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
    experimenter_ids: Sequence[int] = ()
    needs_buffer_id_init: bool = False  # True for FlowMod messages that need buffer_id=OFP_NO_BUFFER
    virtual: bool = False  # True for virtual messages that cannot be directly decoded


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
    experimenter_ids: Sequence[int] = ()


@dataclass(frozen=True)
class VendorMessage:
    message: MessageClass
    inject_experimenter: bool


@dataclass(frozen=True)
class ExperimenterVendor:
    name: str
    experimenter_id: int
    messages: Sequence[VendorMessage]
    actions: Sequence[GeneratedClass]
    instructions: Sequence[GeneratedClass]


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
    # TEMPORARY: Filter out OpenFlow 1.5+ until C generator supports it (see c_gen/match.py:173)
    return [
        TargetVersion(
            label=v.version,
            wire=v.wire_version,
            enum_name=f"v{v.version.replace('.', '_').replace('-', '_')}",
        )
        for v in versions if v.wire_version <= 5  # Only include OF 1.0-1.4
    ]


def _is_structural(member) -> bool:
    return isinstance(member, (OFPadMember, OFLengthMember, OFFieldLengthMember))


_LIST_RE = re.compile(r"^list\((?P<inner>[A-Za-z0-9_]+)\)$")


def _has_variable_value(member) -> bool:
    value = getattr(member, "value", None)
    if value is None:
        return True
    if isinstance(value, str) and value.strip() == "?":
        return True
    return False


def _visible_members(of_class):
    for member in of_class.members:
        if _is_structural(member):
            continue
        if isinstance(member, OFDataMember):
            yield member
        elif isinstance(member, (OFTypeMember, OFDiscriminatorMember)) and _has_variable_value(member):
            yield member


def _classify_member(member) -> str:
    oftype = (member.oftype or "").strip()
    if oftype == "of_octets_t":
        return "octets"
    if oftype == "of_match_t":
        return "match"
    match = _LIST_RE.match(oftype)
    if match:
        inner = match.group("inner")
        if inner == "of_instruction_t":
            return "instruction_list"
        if inner == "of_action_t":
            return "action_list"
        if inner == "of_bsn_tlv_t":
            return "bsn_tlv_list"
        if inner == "of_table_feature_prop_t":
            return "table_feature_prop_list"
        if inner == "of_action_id_t":
            return "action_id_list"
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
    c_getter_name = f"{prefix}_{member.name}_get"
    c_setter_name = f"{prefix}_{member.name}_set"

    # Look up LOCI function signatures
    getter_sig = _LOCI_SIGNATURES.get(c_getter_name)
    setter_sig = _LOCI_SIGNATURES.get(c_setter_name)

    # If LOCI functions don't exist, mark as not having accessor
    has_loci_functions = getter_sig is not None or setter_sig is not None

    getter_returns_void = getter_sig.return_type == "void" if getter_sig else False
    setter_returns_void = setter_sig.return_type == "void" if setter_sig else True
    getter_returns_pointer = False
    if getter_sig and getter_sig.return_type and '*' in getter_sig.return_type:
        getter_returns_pointer = True
    getter_param_type = None
    if getter_sig and getter_sig.param_type:
        getter_param_type = loci_parser.get_cpp_type_for_loci_type(getter_sig.param_type)

    # Type mismatch detection removed - BSN TLV lists now fully supported via BsnTlvList
    has_type_mismatch = False

    return Field(
        name=member.name,
        cpp_name=naming.field_accessor(member.name),
        setter_name=naming.field_setter(member.name),
        cpp_type=type_info.cpp_type,
        include=type_info.include,
        has_accessor=(not type_info.is_fallback) and has_loci_functions and (not has_type_mismatch),
        c_getter=c_getter_name,
        c_setter=c_setter_name,
        kind=kind,
        pass_by_const_ref=type_info.pass_by_const_ref,
        getter_accessor=type_info.getter_accessor,
        setter_argument=type_info.setter_argument,
        is_enum=type_info.is_enum,
        getter_returns_void=getter_returns_void,
        setter_returns_void=setter_returns_void,
        getter_returns_pointer=getter_returns_pointer,
        getter_param_type=getter_param_type,
    )


def _collect_experimenter_ids(of_class) -> list[int]:
    ids: list[int] = []
    for member in of_class.members:
        if isinstance(member, (OFTypeMember, OFDiscriminatorMember)):
            value = getattr(member, "value", None)
            if isinstance(value, int) and member.name in _EXPERIMENTER_ID_FIELD_NAMES:
                ids.append(value)
    return ids


_EXPERIMENTER_FIELD_NAMES = {"experimenter", "exp_id", "exp_type", "subtype"}
_EXPERIMENTER_ID_FIELD_NAMES = {"experimenter", "exp_id", "exp_type"}
_EXPERIMENTER_HEADER_FIELD_NAMES = {"xid"}
_COMMON_VENDOR_TOKENS = {
    "action",
    "actions",
    "instruction",
    "instructions",
    "experimenter",
    "stats",
    "stat",
    "request",
    "requests",
    "reply",
    "replies",
    "error",
    "errors",
    "msg",
    "message",
    "messages",
    "port",
    "ports",
    "prop",
    "props",
    "property",
    "properties",
    "table",
    "tables",
    "flow",
    "flows",
    "group",
    "groups",
    "id",
    "ids",
    "band",
    "bands",
    "meter",
    "meters",
    "set",
    "get",
    "header",
    "list",
    "state",
    "role",
    "roles",
    "controller",
    "control",
    "subtype",
    "type",
    "value",
    "values",
}
_EXPERIMENTER_BASE_MESSAGE_IRS = (
    "of_experimenter",
    "of_experimenter_stats_request",
    "of_experimenter_stats_reply",
    "of_experimenter_error_msg",
)


def _is_experimenter_class(name: str) -> bool:
    return "experimenter" in name


def _builder_param_kind(
    of_class,
    field: Field,
    experimenter_ids: Sequence[int] | None = None,
) -> bool:
    if field.kind in {"match", "instruction_list", "action_list"}:
        return True
    is_experimenter = _is_experimenter_class(of_class.name)
    if experimenter_ids:
        is_experimenter = True
    if not is_experimenter:
        return False
    if field.name in _EXPERIMENTER_HEADER_FIELD_NAMES:
        return False
    if field.name in _EXPERIMENTER_FIELD_NAMES:
        return True
    if field.kind == "octets":
        return True
    return True


def _extract_vendor_token(class_name: str) -> str | None:
    name = _strip_of_prefix(class_name)
    parts = [part for part in name.split("_") if part]
    for part in parts:
        token = part.lower()
        if token in _COMMON_VENDOR_TOKENS:
            continue
        if len(token) <= 1:
            continue
        return token
    return None


def _collect_experimenter_vendors(
    messages: Sequence[MessageClass],
    actions: Sequence[GeneratedClass],
    instructions: Sequence[GeneratedClass],
) -> List[ExperimenterVendor]:
    by_ir_name = {msg.ir_name: msg for msg in messages}
    id_to_classes: dict[int, list[str]] = {}

    def _record(name: str, ids: Sequence[int]):
        for exp_id in ids:
            id_to_classes.setdefault(exp_id, []).append(name)

    for cls in list(messages) + list(actions) + list(instructions):
        _record(cls.ir_name, cls.experimenter_ids)

    unified = getattr(loxi_globals, "unified", None)
    if unified is not None:
        for of_class in unified.classes:
            _record(of_class.name, _collect_experimenter_ids(of_class))

    vendors: List[ExperimenterVendor] = []
    for exp_id in sorted(id_to_classes):
        if exp_id < 0x1000:
            continue
        class_names = id_to_classes[exp_id]
        tokens: dict[str, int] = {}
        for name in class_names:
            token = _extract_vendor_token(name)
            if not token:
                continue
            tokens[token] = tokens.get(token, 0) + 1
        if tokens:
            vendor_token = max(tokens.items(), key=lambda item: (item[1], item[0]))[0]
            vendor_name = naming.snake_case(vendor_token)
        else:
            vendor_name = f"exp_{exp_id:08x}"

        vendor_msgs: List[VendorMessage] = []
        for ir_name in _EXPERIMENTER_BASE_MESSAGE_IRS:
            msg = by_ir_name.get(ir_name)
            if msg:
                vendor_msgs.append(VendorMessage(message=msg, inject_experimenter=True))

        specific_messages = [
            VendorMessage(message=msg, inject_experimenter=False)
            for msg in messages
            if exp_id in msg.experimenter_ids and msg.ir_name not in _EXPERIMENTER_BASE_MESSAGE_IRS
        ]
        vendor_msgs.extend(sorted(specific_messages, key=lambda helper: helper.message.cpp_name))

        vendor_actions = [action for action in actions if exp_id in action.experimenter_ids]
        vendor_instructions = [inst for inst in instructions if exp_id in inst.experimenter_ids]

        if vendor_msgs or vendor_actions or vendor_instructions:
            vendors.append(
                ExperimenterVendor(
                    name=vendor_name,
                    experimenter_id=exp_id,
                    messages=tuple(vendor_msgs),
                    actions=tuple(vendor_actions),
                    instructions=tuple(vendor_instructions),
                )
            )
    return vendors


def _is_class_in_target_versions(of_class) -> bool:
    """Check if a class exists in any of the target OpenFlow versions (1.0-1.4)."""
    if not hasattr(of_class, "version_classes"):
        return True  # If no version info, assume it's available
    # Check if any version wire_version <= 5 (OpenFlow 1.4)
    return any(version.wire_version <= 5 for version in of_class.version_classes.keys())


# Messages that need buffer_id initialized to OFP_NO_BUFFER (0xFFFFFFFF)
# These are FlowMod messages where the default buffer_id=0 from LOCI is incorrect
_FLOW_MOD_IR_NAMES = frozenset({
    "of_flow_add",
    "of_flow_modify",
    "of_flow_modify_strict",
    "of_flow_delete",
    "of_flow_delete_strict",
})


def collect_messages() -> List[MessageClass]:
    """Return unified OpenFlow message classes with their data members."""

    unified = getattr(loxi_globals, "unified", None)
    if unified is None:
        return []
    classes: List[MessageClass] = []
    for of_class in unified.classes:
        if not getattr(of_class, "is_message", False):
            continue
        # Skip classes only available in OpenFlow 1.5+
        if not _is_class_in_target_versions(of_class):
            continue

        experimenter_ids = tuple(_collect_experimenter_ids(of_class))
        fields: List[Field] = []
        builder_params: List[BuilderParam] = []
        for member in _visible_members(of_class):
            field = _build_field(of_class.name, member)
            fields.append(field)
            if field.has_accessor and _builder_param_kind(of_class, field, experimenter_ids):
                cpp_type = field.cpp_type
                if field.kind in {"match", "instruction_list", "action_list"} or field.pass_by_const_ref:
                    cpp_type = f"const {cpp_type}&"
                builder_params.append(
                    BuilderParam(
                        name=field.cpp_name,
                        cpp_type=cpp_type,
                        field=field,
                    )
                )

        # Determine if this message needs buffer_id initialization
        needs_buffer_id = of_class.name in _FLOW_MOD_IR_NAMES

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
                experimenter_ids=experimenter_ids,
                needs_buffer_id_init=needs_buffer_id,
                virtual=getattr(of_class, "virtual", False),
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
        # Skip classes only available in OpenFlow 1.5+
        if not _is_class_in_target_versions(of_class):
            continue
        fields = [
            _build_field(of_class.name, member)
            for member in _visible_members(of_class)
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
                experimenter_ids=tuple(_collect_experimenter_ids(of_class)),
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


def collect_bsn_tlvs() -> List[GeneratedClass]:
    return _collect_generated_classes(
        lambda cls: getattr(cls, "is_bsn_tlv", False),
        skip={"of_bsn_tlv"},
        helper_root="of_bsn_tlv",
    )


def collect_table_feature_props() -> List[GeneratedClass]:
    return _collect_generated_classes(
        lambda cls: getattr(cls, "is_table_feature_prop", False),
        skip={"of_table_feature_prop"},
        helper_root="of_table_feature_prop",
    )


def collect_action_ids() -> List[GeneratedClass]:
    return _collect_generated_classes(
        lambda cls: getattr(cls, "is_action_id", False),
        skip={"of_action_id"},
        helper_root="of_action_id",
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

    # Load LOCI function signatures for accurate type mapping
    global _LOCI_SIGNATURES
    loci_output_dir = os.path.join(os.path.dirname(__file__), "..", "loxi_output")
    loci_inc_dir = os.path.join(loci_output_dir, "loci", "inc")
    if os.path.exists(loci_inc_dir):
        _LOCI_SIGNATURES = loci_parser.parse_loci_headers(loci_inc_dir)

    versions = collect_versions()
    messages = collect_messages()
    actions = collect_actions()
    instructions = collect_instructions()
    bsn_tlvs = collect_bsn_tlvs()
    table_feature_props = collect_table_feature_props()
    action_ids = collect_action_ids()
    action_helpers = _build_helper_functions(actions)
    instruction_helpers = _build_helper_functions(instructions)
    table_feature_prop_helpers = _build_helper_functions(table_feature_props)
    action_id_helpers = _build_helper_functions(action_ids)
    experimenter_vendors = _collect_experimenter_vendors(messages, actions, instructions)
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
    bsn_tlv_includes = sorted(
        {
            field.include
            for tlv in bsn_tlvs
            for field in tlv.fields
            if field.include and field.has_accessor
        }
    )
    table_feature_prop_includes = sorted(
        {
            field.include
            for prop in table_feature_props
            for field in prop.fields
            if field.include and field.has_accessor
        }
    )
    action_id_includes = sorted(
        {
            field.include
            for aid in action_ids
            for field in aid.fields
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
        "bsn_tlvs": bsn_tlvs,
        "table_feature_props": table_feature_props,
        "action_ids": action_ids,
        "action_helpers": action_helpers,
        "instruction_helpers": instruction_helpers,
        "table_feature_prop_helpers": table_feature_prop_helpers,
        "action_id_helpers": action_id_helpers,
        "experimenter_vendors": experimenter_vendors,
        "experimenter_field_names": sorted(_EXPERIMENTER_FIELD_NAMES),
        "message_includes": message_includes,
        "action_includes": action_includes,
        "instruction_includes": instruction_includes,
        "bsn_tlv_includes": bsn_tlv_includes,
        "table_feature_prop_includes": table_feature_prop_includes,
        "action_id_includes": action_id_includes,
        "enums": enums,
        "enum_includes": enum_includes,
    }
