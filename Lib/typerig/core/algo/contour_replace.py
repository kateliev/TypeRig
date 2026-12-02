# MODULE: TypeRig / Core / Algo / Contour Replace
# -----------------------------------------------------------
# Plan the replacement of N selected contours with N other
# contours (for example from the clipboard), so that a layer
# stays compatible with its masters.
#
# The plan is made once, on one reference layer, and applied
# the same way on every layer:
#   - pairing: which source contour replaces which target
#     (matchmaker.match_contour_order: nesting depth, relative
#     position, area, aspect, node count);
#   - direction: reverse the source if its winding differs
#     from the target it replaces;
#   - start: move the source start to its on-curve node nearest
#     to the target start, if one is near enough.
# Pairs that cost too much are rejected (left unchanged).
# -----------------------------------------------------------
# (C) Vassil Kateliev, 2026       (http://www.kateliev.com)
# (C) Karandash Type Foundry      (http://www.karandash.eu)
# -----------------------------------------------------------
# www.typerig.com
# SPDX-License-Identifier: AGPL-3.0-only
#
# No warranties. By using this you agree
# that you use it at your own risk!

# - Dependencies ------------------------
from __future__ import absolute_import, print_function, division
import math
from collections import namedtuple

from typerig.core.objects.node import Node
from typerig.core.objects.contour import Contour
from typerig.core.algo.matchmaker import match_contour_order

# - Init --------------------------------
__version__ = '1.0'

# A pair cost above this is "a bad match". Cost scale: see
# matchmaker._order_pair_cost (0 = same relative layout and shape;
# a nesting mismatch alone costs 100).
DEFAULT_MAX_COST = 1.0

# The start moves only if a source on-curve node is closer to the
# target start than this fraction of the target bounds diagonal.
DEFAULT_START_TOLERANCE = 0.25

ReplaceStep = namedtuple('ReplaceStep', 'target source reverse start cost')
ReplaceStep.__doc__ = '''One accepted pair.
	target (int): index in the target list.
	source (int): index in the source list.
	reverse (bool): reverse the source before use.
	start (int or None): node index (after reverse) to become the start;
		None keeps the source start.
	cost (float): pairing cost, lower is better.'''

# - Functions ---------------------------
def _detached_copy(contour):
	'''Copy of a contour without its parents. Contour.clone() deep-copies
	the whole parent chain (shape, layer, glyph), which is slow.'''
	nodes = [Node(node.x, node.y, type=node.type, smooth=node.smooth) for node in contour.nodes]
	return Contour(nodes, closed=contour.closed, proxy=False)

def _diagonal(contour):
	b = contour.bounds
	return math.hypot(b.width, b.height)

def _nearest_on_index(contour, x, y):
	best = None
	for idx, node in enumerate(contour.nodes):
		if not node.is_on: continue
		dist = math.hypot(node.x - x, node.y - y)
		if best is None or dist < best[0]:
			best = (dist, idx)
	return best

def plan_contour_replace(targets, sources, max_cost=DEFAULT_MAX_COST, start_tolerance=DEFAULT_START_TOLERANCE):
	'''Plan which source contour replaces which target contour.

	Arguments:
		targets (list(Contour)): contours to be replaced, on the reference layer.
		sources (list(Contour)): new contours on the same layer, already
			placed where they will go (after any fit, flip or align).
		max_cost (float): pairs above this cost are rejected.
		start_tolerance (float): see DEFAULT_START_TOLERANCE.

	Returns:
		(steps, rejected)
			steps (list(ReplaceStep)) sorted by target index.
			rejected (list(tuple(target, source, cost))).

	Raises:
		ValueError: different contour counts, or different nesting
			(for example outer + hole against two separate contours).
	'''
	_, pairs, costs = match_contour_order(list(targets), list(sources))

	steps, rejected = [], []

	for (t_idx, s_idx), cost in zip(pairs, costs):
		if cost > max_cost:
			rejected.append((t_idx, s_idx, cost))
			continue

		target, source = targets[t_idx], sources[s_idx]
		reverse = bool(target.is_ccw != source.is_ccw)

		# - Start point: measured on the source as it will be (reversed or not)
		work = _detached_copy(source)
		if reverse: work.reverse()

		start = None
		old_start = target.nodes[0]
		nearest = _nearest_on_index(work, old_start.x, old_start.y)

		if nearest is not None and nearest[0] <= start_tolerance * _diagonal(target):
			start = nearest[1]

		steps.append(ReplaceStep(t_idx, s_idx, reverse, start, cost))

	steps.sort(key=lambda s: s.target)
	return steps, rejected

def apply_replace_step(contour, step):
	'''Return a clone of contour with the step's direction and start applied.
	Use the same step on every layer: the layers stay compatible.'''
	out = _detached_copy(contour)
	if step.reverse: out.reverse()
	if step.start is not None and step.start != 0: out.set_start(step.start)
	return out
