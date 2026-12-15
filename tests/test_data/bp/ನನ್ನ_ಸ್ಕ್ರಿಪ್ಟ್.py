# -*- coding: utf-8 -*-

import debuggee


debuggee.setup()


def ಏನಾದರೂ_ಮಾಡು():
    print("one")
    print("two")  # @bp


ಏನಾದರೂ_ಮಾಡು()
