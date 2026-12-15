import debuggee

debuggee.setup()

print("before")  # @before
print("after")  # @bp
