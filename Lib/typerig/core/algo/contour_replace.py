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
#   - start: if a start shift lines up the node structure (the
#     on/off sequence) with the target, take the shift whose
#     nodes lie nearest to the target nodes; else the on-curve
#     node nearest to the target start, if one is near enough.
# Pairs that cost too much are rejected (left unchanged).
#
# Compatibility when only some masters are replaced (as the
# Ganying Light Rebuild does it): give `required`, the node
# structure of each target in a master that is not replaced.
# A pair that cannot line up with it is rejected.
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
__version__ = '1.1'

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

def contour_structure(contour):
	'''Node structure of a contour: 'n' for an on-curve node, 'o' for an
	off-curve node, in node order. Two masters of a contour are compatible
	only if their structures are the same.'''
	return tuple('n' if node.is_on else 'o' for node in contour.nodes)

def _shape_dist(a, b):
	'''Mean node distance of a to b after removing the translation.'''
	n = float(len(a))
	dx = sum(p.x - q.x for p, q in zip(a, b)) / n
	dy = sum(p.y - q.y for p, q in zip(a, b)) / n
	return sum(math.hypot(p.x - q.x - dx, p.y - q.y - dy) for p, q in zip(a, b)) / n

def _structure_start(work, target, want):
	'''Best start shift of `work` that makes its structure equal `want`, or
	None. With the same node count as the target, the shift whose nodes lie
	nearest to the target nodes (shape, not place) wins; else the shift
	whose start node is nearest to the target start.'''
	nodes, have = work.nodes, contour_structure(work)
	if len(have) != len(want): return None

	old_start, best = target.nodes[0], None
	same_count = len(nodes) == len(target.nodes)

	for s in range(len(nodes)):
		if not nodes[s].is_on or have[s:] + have[:s] != want: continue
		if same_count:
			score = _shape_dist(nodes[s:] + nodes[:s], target.nodes)
		else:
			score = math.hypot(nodes[s].x - old_start.x, nodes[s].y - old_start.y)
		if best is None or score < best[0]:
			best = (score, s)

	return None if best is None else best[1]

def plan_contour_replace(targets, sources, max_cost=DEFAULT_MAX_COST, start_tolerance=DEFAULT_START_TOLERANCE, required=None):
	'''Plan which source contour replaces which target contour.

	Arguments:
		targets (list(Contour)): contours to be replaced, on the reference layer.
		sources (list(Contour)): new contours on the same layer, already
			placed where they will go (after any fit, flip or align).
		max_cost (float): pairs above this cost are rejected.
		start_tolerance (float): see DEFAULT_START_TOLERANCE.
		required (list(tuple) or None): per target, the node structure the
			new contour must have (see contour_structure), usually taken from
			a master that is not replaced. None (or a None item) = no rule.

	Returns:
		(steps, rejected)
			steps (list(ReplaceStep)) sorted by target index.
			rejected (list(tuple(target, source, cost, reason))),
				reason 'cost' (bad match) or 'structure' (cannot line up
				with the required structure).

	Raises:
		ValueError: different contour counts, or different nesting
			(for example outer + hole against two separate contours).
	'''
	_, pairs, costs = match_contour_order(list(targets), list(sources))

	steps, rejected = [], []

	for (t_idx, s_idx), cost in zip(pairs, costs):
		if cost > max_cost:
			rejected.append((t_idx, s_idx, cost, 'cost'))
			continue

		target, source = targets[t_idx], sources[s_idx]
		reverse = bool((target.get_signed_area('exact') > 0) != (source.get_signed_area('exact') > 0))
		want = required[t_idx] if required is not None else None

		# - Start point: measured on the source as it will be (reversed or not)
		work = _detached_copy(source)
		if reverse: work.reverse()

		start = _structure_start(work, target, tuple(want) if want is not None else contour_structure(target))

		if start is None:
			if want is not None:
				rejected.append((t_idx, s_idx, cost, 'structure'))
				continue

			# - No line-up and no rule: nearest on-curve node, if near enough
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
