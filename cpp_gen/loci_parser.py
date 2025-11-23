"""Parser for LOCI header files to extract function signatures."""

import re
from pathlib import Path
from typing import Dict, Optional, Tuple


class LociSignature:
    """Represents a LOCI function signature."""

    def __init__(self, return_type: str, param_type: Optional[str] = None):
        self.return_type = return_type.strip()
        self.param_type = param_type.strip() if param_type else None
        self.returns_status = self.return_type == "int"

    def __repr__(self):
        return f"LociSignature(return={self.return_type}, param={self.param_type})"


def parse_loci_headers(loci_include_dir: str) -> Dict[str, LociSignature]:
    """
    Parse LOCI headers to extract function signatures.

    Returns a dict mapping function name to LociSignature.
    """
    signatures = {}
    loci_classes_h = Path(loci_include_dir) / "loci" / "loci_classes.h"

    if not loci_classes_h.exists():
        return signatures

    content = loci_classes_h.read_text()

    # Pattern to match function declarations:
    # extern <return_type> function_name(
    #     type1 *param1,
    #     type2 *param2);

    # Match getter functions that take output parameter: of_xxx_yyy_get(obj, *out_param)
    # Handles: extern (void|int) [WARN_UNUSED_RESULT] function_name(
    getter_pattern = re.compile(
        r'extern\s+(void|int)\s+(?:WARN_UNUSED_RESULT\s+)?(of_\w+_get)\s*\(\s*'
        r'[^,]+,\s*'  # first param (object pointer)
        r'(\w+)\s*\*',  # second param type (output parameter)
        re.MULTILINE
    )

    for match in getter_pattern.finditer(content):
        return_type = match.group(1)
        func_name = match.group(2)
        param_type = match.group(3)
        signatures[func_name] = LociSignature(return_type, param_type)

    # Match getter functions that return pointer: of_xxx_yyy_get(obj)
    # Handles: extern type* [WARN_UNUSED_RESULT] function_name(
    # Note: No space required between * and function name (C allows "*of_func_name")
    pointer_getter_pattern = re.compile(
        r'extern\s+(\w+\s*\*)\s*(?:WARN_UNUSED_RESULT\s+)?(of_\w+_get)\s*\(',
        re.MULTILINE
    )

    for match in pointer_getter_pattern.finditer(content):
        return_type = match.group(1).strip()  # e.g., "of_list_bsn_tlv_t *"
        func_name = match.group(2)
        # For pointer-returning getters, mark as special
        signatures[func_name] = LociSignature(return_type, None)

    # Match setter functions: of_xxx_yyy_set(obj, value)
    # Handles: extern (void|int) [WARN_UNUSED_RESULT] function_name(
    setter_pattern = re.compile(
        r'extern\s+(void|int)\s+(?:WARN_UNUSED_RESULT\s+)?(of_\w+_set)\s*\(',
        re.MULTILINE
    )

    for match in setter_pattern.finditer(content):
        return_type = match.group(1)
        func_name = match.group(2)
        signatures[func_name] = LociSignature(return_type)

    return signatures


def get_cpp_type_for_loci_type(loci_type: str) -> str:
    """Convert LOCI C type to C++ type."""
    type_map = {
        'uint8_t': 'std::uint8_t',
        'uint16_t': 'std::uint16_t',
        'uint32_t': 'std::uint32_t',
        'uint64_t': 'std::uint64_t',
        'int8_t': 'std::int8_t',
        'int16_t': 'std::int16_t',
        'int32_t': 'std::int32_t',
        'int64_t': 'std::int64_t',
    }
    return type_map.get(loci_type, 'std::uint32_t')  # Default to uint32_t
