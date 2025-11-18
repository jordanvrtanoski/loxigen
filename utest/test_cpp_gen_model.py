import types

import loxi_globals
from loxi_ir import OFDataMember, OFEnum, OFEnumEntry

from cpp_gen import model


class DummyClass:
    def __init__(self, name: str, is_message: bool, members):
        self.name = name
        self.is_message = is_message
        self.members = members


def test_build_context_includes_messages_and_fields():
    prev_versions = list(loxi_globals.OFVersions.target_versions)
    prev_unified = getattr(loxi_globals, "unified", None)

    member = OFDataMember(name="buffer_id", oftype="uint32_t", is_fixed_length=True, base_length=4, offset=0)
    hello_class = DummyClass("of_hello", True, (member,))
    other = DummyClass("not_message", False, ())
    enum = OFEnum(
        name="of_port_reason",
        entries=(
            OFEnumEntry(name="OFPR_NO_MATCH", value=0, params={}),
            OFEnumEntry(name="OFPR_ACTION", value=1, params={}),
        ),
        params={"wire_type": "uint8_t"},
    )

    loxi_globals.OFVersions.target_versions = [loxi_globals.OFVersions.VERSION_1_0]
    loxi_globals.unified = types.SimpleNamespace(classes=(hello_class, other), enums=(enum,))

    try:
        ctx = model.build_context()
    finally:
        loxi_globals.OFVersions.target_versions = prev_versions
        loxi_globals.unified = prev_unified

    assert ctx["namespace"] == "ofp"
    assert ctx["versions"][0].label == "1.0"
    message = ctx["messages"][0]
    assert message.cpp_name == "Hello"
    assert message.fields[0].cpp_name == "bufferId"
    assert message.fields[0].setter_name == "setBufferId"
    assert message.fields[0].cpp_type == "std::uint32_t"
    assert message.builder_params == ()
    assert "<cstdint>" in ctx["message_includes"]
    enum_model = ctx["enums"][0]
    assert enum_model.cpp_name == "PortReason"
    assert enum_model.entries[0].cpp_name == "OFPR_NO_MATCH"
    assert enum_model.underlying == "std::uint8_t"


def test_builder_params_include_lists_and_match():
    prev_versions = list(loxi_globals.OFVersions.target_versions)
    prev_unified = getattr(loxi_globals, "unified", None)

    match_member = OFDataMember(name="match", oftype="of_match_t", is_fixed_length=True, base_length=0, offset=0)
    inst_member = OFDataMember(name="instructions", oftype="list(of_instruction_t)", is_fixed_length=True, base_length=0, offset=0)
    message_class = DummyClass("of_flow_add", True, (match_member, inst_member))
    enum = OFEnum(
        name="dummy_enum",
        entries=(OFEnumEntry(name="DUMMY", value=0, params={}),),
        params={"wire_type": "uint8_t"},
    )

    loxi_globals.OFVersions.target_versions = [loxi_globals.OFVersions.VERSION_1_3]
    loxi_globals.unified = types.SimpleNamespace(classes=(message_class,), enums=(enum,))

    try:
        ctx = model.build_context()
    finally:
        loxi_globals.OFVersions.target_versions = prev_versions
        loxi_globals.unified = prev_unified

    message = ctx["messages"][0]
    assert [param.name for param in message.builder_params] == ["match", "instructions"]
    assert message.builder_params[0].cpp_type == "const Match&"
    assert message.builder_params[1].cpp_type == "const InstructionList&"
