"""The UI layer — everything that renders or serves.

One-directional rule: ui/ may import the kernels; the kernels never import
ui/. design_system.py lives here because it is the visual contract; the
board pack order lives kernel-side (board_pack.py) because it is domain
structure the workflows check completeness against.
"""
