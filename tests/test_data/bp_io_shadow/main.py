import debuggee

debuggee.setup()

from mypackage.io import foo

print(foo())  # @main
