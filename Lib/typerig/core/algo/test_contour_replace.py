# SPDX-License-Identifier: AGPL-3.0-only
# MODULE: TypeRig / Core / Algo / Contour Replace — tests
# -----------------------------------------------------------
# Stand-alone tests for contour_replace.py — no FontLab, no Qt needed.
#   cd Lib/typerig/core/algo && python -m pytest test_contour_replace.py
# (or just `python test_contour_replace.py` to run the asserts directly)
# -----------------------------------------------------------

from __future__ import absolute_import, division

import pytest

from typerig.core.objects.node import Node
from typerig.core.objects.contour import Contour
from typerig.core.algo import contour_replace as cr


def _rect(x, y, w, h, ccw=True, start=0):
	if ccw:
		pts = [(x, y), (x + w, y), (x + w, y + h), (x, y + h)]
	else:
		pts = [(x, y), (x, y + h), (x + w, y + h), (x + w, y)]
	pts = pts[start:] + pts[:start]
	return Contour([Node(px, py) for (px, py) in pts], closed=True)

def _xy(contour):
	return [(n.x, n.y) for n in contour.nodes]


# - Pairing ---------------------------------------------------------------
def test_shuffled_sources_pair_by_position():
	targets = [_rect(0, 0, 100, 400), _rect(200, 0, 100, 100), _rect(200, 300, 100, 100)]
	sources = [_rect(200, 300, 100, 100), _rect(0, 0, 100, 400), _rect(200, 0, 100, 100)]
	steps, rejected = cr.plan_contour_replace(targets, sources)
	assert rejected == []
	assert sorted((s.target, s.source) for s in steps) == [(0, 1), (1, 2), (2, 0)]

def test_group_elsewhere_still_pairs_by_relative_layout():
	'''Sources lifted from another glyph: same layout, shifted far away.'''
	targets = [_rect(0, 0, 100, 400), _rect(200, 0, 100, 100)]
	sources = [_rect(1200, 500, 100, 100), _rect(1000, 500, 100, 400)]
	steps, rejected = cr.plan_contour_replace(targets, sources)
	assert rejected == []
	assert sorted((s.target, s.source) for s in steps) == [(0, 1), (1, 0)]

def test_count_mismatch_raises():
	with pytest.raises(ValueError):
		cr.plan_contour_replace([_rect(0, 0, 10, 10)], [_rect(0, 0, 10, 10), _rect(20, 0, 10, 10)])

def test_nesting_mismatch_raises():
	targets = [_rect(0, 0, 400, 400), _rect(100, 100, 100, 100, ccw=False)]		# outer + hole
	sources = [_rect(0, 0, 400, 400), _rect(500, 0, 100, 100)]					# two siblings
	with pytest.raises(ValueError):
		cr.plan_contour_replace(targets, sources)

def test_bad_pair_is_rejected_good_pair_kept():
	targets = [_rect(0, 0, 100, 100), _rect(300, 0, 100, 100)]
	sources = [_rect(0, 0, 100, 100), _rect(300, 0, 400, 20)]		# second is a flat bar
	steps, rejected = cr.plan_contour_replace(targets, sources, max_cost=0.5)
	assert [(s.target, s.source) for s in steps] == [(0, 0)]
	assert [(t, s) for t, s, _ in rejected] == [(1, 1)]


# - Direction and start ---------------------------------------------------
def test_reverse_when_winding_differs():
	targets = [_rect(0, 0, 100, 100, ccw=True)]
	sources = [_rect(0, 0, 100, 100, ccw=False)]
	steps, _ = cr.plan_contour_replace(targets, sources)
	assert steps[0].reverse is True
	out = cr.apply_replace_step(sources[0], steps[0])
	assert out.is_ccw == targets[0].is_ccw

def test_same_winding_not_reversed():
	steps, _ = cr.plan_contour_replace([_rect(0, 0, 100, 100)], [_rect(0, 0, 100, 100)])
	assert steps[0].reverse is False

def test_start_moves_to_node_nearest_old_start():
	targets = [_rect(0, 0, 100, 100, start=2)]		# starts at (100, 100)
	sources = [_rect(0, 0, 100, 100, start=0)]		# starts at (0, 0)
	steps, _ = cr.plan_contour_replace(targets, sources)
	out = cr.apply_replace_step(sources[0], steps[0])
	assert _xy(out)[0] == (100, 100)

def test_start_kept_when_no_node_is_near():
	targets = [_rect(0, 0, 100, 100, start=2)]
	sources = [_rect(5000, 5000, 100, 100, start=0)]	# far away: no close match
	steps, _ = cr.plan_contour_replace(targets, sources)
	assert steps[0].start is None
	out = cr.apply_replace_step(sources[0], steps[0])
	assert _xy(out) == _xy(sources[0])

def test_apply_does_not_mutate_source_and_keeps_closed():
	src = _rect(0, 0, 100, 100, ccw=False)
	before = _xy(src)
	steps, _ = cr.plan_contour_replace([_rect(0, 0, 100, 100, start=1)], [src])
	out = cr.apply_replace_step(src, steps[0])
	assert _xy(src) == before
	assert out.closed and out is not src

def test_same_step_gives_compatible_result_on_other_master():
	'''A step planned on one master, applied to a bolder master of the
	same source, gives the same node order (compatibility).'''
	targets = [_rect(0, 0, 100, 100, start=2)]
	light = _rect(0, 0, 100, 100, ccw=False)
	bold = _rect(-10, -10, 120, 120, ccw=False)
	steps, _ = cr.plan_contour_replace(targets, [light])
	a = cr.apply_replace_step(light, steps[0])
	b = cr.apply_replace_step(bold, steps[0])
	# Same corner order: each node of b is the corner of a pushed out by 10.
	for (ax, ay), (bx, by) in zip(_xy(a), _xy(b)):
		assert (bx - ax, by - ay) in [(-10, -10), (10, -10), (10, 10), (-10, 10)]
	assert _xy(a)[0] == (100, 100) and _xy(b)[0] == (110, 110)


if __name__ == '__main__':
	import sys
	sys.exit(pytest.main([__file__, '-q']))
