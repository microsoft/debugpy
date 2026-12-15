# Copyright (c) Microsoft Corporation. All rights reserved.
# Licensed under the MIT License. See LICENSE in the project root.


def leaf(value):
    adjusted = value * 2  # perf:leaf
    return adjusted + 3
