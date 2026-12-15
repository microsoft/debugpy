# Copyright (c) Microsoft Corporation. All rights reserved.
# Licensed under the MIT License. See LICENSE in the project root
# for license information.

import os

import debuggee
import debugpy
from debuggee import backchannel

debuggee.setup()
backchannel.send([debugpy.__file__, __file__, os.getcwd(), os.getpid()])
print("resumed")  # @bp
