"""Renderer for the C++ backend output tree."""

import logging
import os
from typing import Dict

import template_utils

from . import model

logger = logging.getLogger(__name__)

TEMPLATE_ROOT = os.path.join(os.path.dirname(os.path.realpath(__file__)), "templates")

STATIC_TARGETS = (
    ("README.md", "README.md.tenjin"),
    ("CMakeLists.txt", "CMakeLists.txt.tenjin"),
    ("include/ofp/base.hpp", "include/ofp/base.hpp.tenjin"),
    ("include/ofp/types.hpp", "include/ofp/types.hpp.tenjin"),
    ("include/ofp/enums.hpp", "include/ofp/enums.hpp.tenjin"),
    ("include/ofp/messages.hpp", "include/ofp/messages.hpp.tenjin"),
    ("include/ofp/builders.hpp", "include/ofp/builders.hpp.tenjin"),
    ("include/ofp/match.hpp", "include/ofp/match.hpp.tenjin"),
    ("include/ofp/actions.hpp", "include/ofp/actions.hpp.tenjin"),
    ("include/ofp/instructions.hpp", "include/ofp/instructions.hpp.tenjin"),
    ("include/ofp/bsn_tlv.hpp", "include/ofp/bsn_tlv.hpp.tenjin"),
    ("include/ofp/table_feature_props.hpp", "include/ofp/table_feature_props.hpp.tenjin"),
    ("include/ofp/action_ids.hpp", "include/ofp/action_ids.hpp.tenjin"),
    ("include/ofp/experimenter.hpp", "include/ofp/experimenter.hpp.tenjin"),
    ("src/base.cpp", "src/base.cpp.tenjin"),
    ("src/messages.cpp", "src/messages.cpp.tenjin"),
    ("src/actions.cpp", "src/actions.cpp.tenjin"),
    ("src/instructions.cpp", "src/instructions.cpp.tenjin"),
    ("src/bsn_tlv.cpp", "src/bsn_tlv.cpp.tenjin"),
    ("src/table_feature_props.cpp", "src/table_feature_props.cpp.tenjin"),
    ("src/action_ids.cpp", "src/action_ids.cpp.tenjin"),
    ("src/match.cpp", "src/match.cpp.tenjin"),
    ("tests/basic_smoke.cpp", "tests/basic_smoke.cpp.tenjin"),
    ("tests/match_tests.cpp", "tests/match_tests.cpp.tenjin"),
    ("tests/action_tests.cpp", "tests/action_tests.cpp.tenjin"),
    ("tests/bsn_tlv_tests.cpp", "tests/bsn_tlv_tests.cpp.tenjin"),
)


def _render(template_name: str, out_path: str, context: Dict, install_dir: str):
    with template_utils.open_output(install_dir, out_path) as outfile:
        template_utils.render_template(outfile, template_name, [TEMPLATE_ROOT], context)


def generate_all(install_dir: str):
    """Generate the initial C++ output tree under install_dir/cpp_loxi."""

    base_dir = os.path.join(install_dir, "cpp_loxi")
    context = model.build_context()
    logger.info("Emitting C++ artifacts into %s", base_dir)
    for out_path, template_name in STATIC_TARGETS:
        rel_path = os.path.join("cpp_loxi", out_path)
        _render(template_name, rel_path, context, install_dir)
