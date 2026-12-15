# Copyright (c) Microsoft Corporation. All rights reserved.
# Licensed under the MIT License. See LICENSE in the project root
# for license information.

"""Override annotations without an additional runtime dependency.

Static override validation requires a Python 3.12+ type-checking target.
Earlier runtimes use an identity decorator instead.
"""

import sys
from typing import TypeVar

_T = TypeVar("_T")

if sys.version_info >= (3, 12):
    from typing import override as override
else:

    def override(member: _T) -> _T:
        return member
