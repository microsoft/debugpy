# Copyright (c) Microsoft Corporation. All rights reserved.
# Licensed under the MIT License. See LICENSE in the project root
# for license information.

import pytest


@pytest.mark.skip(reason="pydevd vendoring no longer applicable; debugpy v2 has no vendored dependencies")
def test_vendoring(pyfile):
    pass
