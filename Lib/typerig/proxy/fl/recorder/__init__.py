# MODULE: TypeRig / Proxy / FontLab / Recorder
# -----------------------------------------------------------
# FontLab capture side of the TypeRig Recorder: reads glyph
# states, taps TypeRig actions, panel buttons, FontLab menu
# commands and updateObject, watches for manual edits, and
# writes the session through typerig.core.recorder.
#
#   state   - FontLab glyph -> model state, signature, selection
#   taps    - action wrapper, updateObject, buttons, menus
#   watch   - timer, settle logic, history, glyph change
#   session - start / stop, flush rule, owner of all hooks
#
# The recorder never changes the font.
# -----------------------------------------------------------
# (C) Vassil Kateliev, 2026       (http://www.kateliev.com)
# (C) Karandash Type Foundry      (http://www.karandash.eu)
# -----------------------------------------------------------
# www.typerig.com
# SPDX-License-Identifier: AGPL-3.0-only
#
# No warranties. By using this you agree
# that you use it at your own risk!

__version__ = '1.0.0'
