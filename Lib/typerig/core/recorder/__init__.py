# MODULE: TypeRig / Core / Recorder
# -----------------------------------------------------------
# Editor-neutral part of the TypeRig Recorder: data model,
# session files, diff, review decisions, export and the local
# review page. No FontLab and no Qt imports here, so that other
# editor adapters (for example Glyphs) can reuse it.
#
#   python -m typerig.core.recorder review <session folder>
#   python -m typerig.core.recorder export <session folder>
#   python -m typerig.core.recorder check  <session folder>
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
