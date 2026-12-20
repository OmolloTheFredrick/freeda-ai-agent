import iskg

print("iskg version:", getattr(iskg, "__version__", "unknown"))
print("Public API:", [n for n in dir(iskg) if not n.startswith("_")])
