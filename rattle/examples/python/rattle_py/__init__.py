# SPDX-License-Identifier: Apache-2.0
"""Rattle Python/NumPy example packaged as a PEP 427 abi3 wheel."""

import os
import sys

_dll_handle = None
if sys.platform == "win32":
    _dll_handle = os.add_dll_directory(os.path.dirname(__file__))

from ._rattle_py import dot, scale_inplace, squared_relu_into

__all__ = ["dot", "scale_inplace", "squared_relu_into"]
__version__ = "0.1.0"
