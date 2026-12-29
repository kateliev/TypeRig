# MODULE: TypeRig / Core / Recorder / Diff
# -----------------------------------------------------------
# Compact, readable differences between two layer states and
# between two glyph state maps.
#
# Equal moves are grouped: six nodes moved by the same (dx, dy)
# are one change, "6 nodes, x -8, layer Black". A start point
# change and a reversed contour are recognised as such, not as
# every node moving. Layers with the same changes are listed
# together.
#
# Structured changes (dicts with 'what') go to clean.json;
# text lines go to summary.md and the review page.
# -----------------------------------------------------------
# (C) Vassil Kateliev, 2026       (http://www.kateliev.com)
# (C) Karandash Type Foundry      (http://www.karandash.eu)
# -----------------------------------------------------------
# www.typerig.com
# SPDX-License-Identifier: AGPL-3.0-only
#
# No warranties. By using this you agree
# that you use it at your own risk!

# - Dependencies -------------------------
from __future__ import absolute_import, print_function

from collections import OrderedDict

from typerig.core.recorder import model

# - Init --------------------------------
__version__ = '1.0.0'

TOL = 1e-4
NEAR = 1.0		# font units: moves this close are listed together in the text (a dragged node and its handles)

# - Helpers -----------------------------
def _num(v):
	'''Short number text: 8, -8, 0.5'''
	v = round(float(v), model.ROUND)
	return ('%d' % v) if v == int(v) else ('%g' % v)

def _signed(v):
	t = _num(v)
	return t if t.startswith('-') else '+' + t

def _rotation(a, b):
	'''k such that b == a[k:] + a[:k], or None (k > 0 only).'''
	n = len(a)
	if n < 2 or n != len(b): return None
	for k in range(1, n):
		if a[k:] + a[:k] == b: return k
	return None

def _xyt(nodes):
	return [tuple(n[:3]) for n in nodes]

# - Layer diff --------------------------
def diff_layer(a, b):
	'''Structured changes between two layer states (either may be None).'''
	if a is None and b is None: return []
	if a is None: return [{'what': 'layer_added'}]
	if b is None: return [{'what': 'layer_removed'}]

	out = []
	for key, what in (('adv', 'advance'), ('advh', 'advance_height')):
		if a.get(key) != b.get(key):
			out.append({'what': what, 'from': a.get(key), 'to': b.get(key)})
	if a.get('flags') != b.get('flags'):
		out.append({'what': 'flags', 'from': a.get('flags'), 'to': b.get('flags')})
	ma, mb = a.get('metrics') or {}, b.get('metrics') or {}
	for k in sorted(set(ma) | set(mb)):
		if ma.get(k) != mb.get(k):
			out.append({'what': 'metrics', 'key': k, 'from': ma.get(k), 'to': mb.get(k)})

	ea, eb = a.get('elements') or [], b.get('elements') or []
	if len(ea) != len(eb):
		out.append({'what': 'elements', 'from': len(ea), 'to': len(eb)})

	moves = OrderedDict()		# (dx, dy) -> [[e, c, n]]
	retyped, smooth_on, smooth_off, renamed = [], [], [], []
	starts, reversed_ = [], []		# [[e, c, shift]], [[e, c]]

	for ei, (xa, xb) in enumerate(zip(ea, eb)):
		if xa.get('name') != xb.get('name'):
			out.append({'what': 'element_name', 'element': ei, 'from': xa.get('name'), 'to': xb.get('name')})
		if xa.get('ref') != xb.get('ref'):
			out.append({'what': 'element_ref', 'element': ei, 'from': xa.get('ref'), 'to': xb.get('ref')})
		if xa.get('tx') != xb.get('tx'):
			out.append({'what': 'transform', 'element': ei, 'from': xa.get('tx'), 'to': xb.get('tx')})

		ca, cb = xa.get('contours') or [], xb.get('contours') or []
		if len(ca) != len(cb):
			out.append({'what': 'contours', 'element': ei, 'from': len(ca), 'to': len(cb)})

		for ci, (pa, pb) in enumerate(zip(ca, cb)):
			if pa.get('closed') != pb.get('closed'):
				out.append({'what': 'closed', 'element': ei, 'contour': ci, 'to': pb.get('closed')})
			na, nb = pa.get('nodes') or [], pb.get('nodes') or []
			if len(na) != len(nb):
				out.append({'what': 'nodes', 'element': ei, 'contour': ci, 'from': len(na), 'to': len(nb)})
				continue
			if na == nb: continue

			ta, tb = _xyt(na), _xyt(nb)
			k = _rotation(ta, tb)
			if k is not None:
				starts.append([ei, ci, k])
				na = na[k:] + na[:k]		# compare flags after the rotation
			else:
				rev = list(reversed(ta))
				kr = 0 if rev == tb else _rotation(rev, tb)
				if kr is not None:
					reversed_.append([ei, ci])
					continue

			for ni, (pa_n, pb_n) in enumerate(zip(na, nb)):
				dx, dy = pb_n[0] - pa_n[0], pb_n[1] - pa_n[1]
				if abs(dx) > TOL or abs(dy) > TOL:
					moves.setdefault((model.rnd(dx), model.rnd(dy)), []).append([ei, ci, ni])
				if pa_n[2] != pb_n[2]: retyped.append([ei, ci, ni, pa_n[2], pb_n[2]])
				if pa_n[3] != pb_n[3]: (smooth_on if pb_n[3] else smooth_off).append([ei, ci, ni])
				name_a = pa_n[4] if len(pa_n) > 4 else None
				name_b = pb_n[4] if len(pb_n) > 4 else None
				if name_a != name_b: renamed.append([ei, ci, ni, name_a, name_b])

	if starts: out.append({'what': 'start', 'contours': starts})
	if reversed_: out.append({'what': 'direction', 'contours': reversed_})
	out.extend(_cluster_moves(moves))
	if retyped: out.append({'what': 'type', 'nodes': retyped})
	if smooth_on: out.append({'what': 'smooth', 'to': True, 'nodes': smooth_on})
	if smooth_off: out.append({'what': 'smooth', 'to': False, 'nodes': smooth_off})
	if renamed: out.append({'what': 'node_name', 'nodes': renamed})

	aa = {x[0]: x[1:] for x in a.get('anchors') or []}
	ab = {x[0]: x[1:] for x in b.get('anchors') or []}
	for name in sorted(set(aa) | set(ab)):
		if aa.get(name) != ab.get(name):
			out.append({'what': 'anchor', 'name': name, 'from': aa.get(name), 'to': ab.get(name)})
	if (a.get('guides') or []) != (b.get('guides') or []):
		out.append({'what': 'guides', 'from': len(a.get('guides') or []), 'to': len(b.get('guides') or [])})
	return out

def _cluster_moves(moves):
	'''Equal moves are one change. Moves within NEAR of each other (a dragged
	node and its handles, pixel rounding) are one approximate change with the
	mean offset; the exact offset of each node is kept in 'deltas'.'''
	clusters = []		# [[(dx, dy) of the largest group, [((dx, dy), nodes)]]]
	for (dx, dy), nodes in sorted(moves.items(), key=lambda kv: -len(kv[1])):
		for c in clusters:
			if abs(c[0][0] - dx) <= NEAR and abs(c[0][1] - dy) <= NEAR:
				c[1].append(((dx, dy), nodes))
				break
		else:
			clusters.append([(dx, dy), [((dx, dy), nodes)]])
	out = []
	for key, groups in clusters:
		if len(groups) == 1:
			out.append({'what': 'move', 'dx': key[0], 'dy': key[1], 'nodes': groups[0][1]})
			continue
		nodes, deltas = [], []
		for (dx, dy), ns in groups:
			nodes.extend(ns)
			deltas.extend([[dx, dy]] * len(ns))
		mx = model.rnd(sum(d[0] for d in deltas) / len(deltas))
		my = model.rnd(sum(d[1] for d in deltas) / len(deltas))
		out.append({'what': 'move', 'dx': mx, 'dy': my, 'approx': True, 'nodes': nodes, 'deltas': deltas})
	return out

def diff_glyph_data(a, b):
	'''Changes of the glyph-level state (name, unicodes, mark, layer list).'''
	if a is None or b is None: return [] if a is b else [{'what': 'glyph_data'}]
	out = []
	for key in ('name', 'unicodes', 'mark'):
		if a.get(key) != b.get(key):
			out.append({'what': key, 'from': a.get(key), 'to': b.get(key)})
	la, lb = a.get('layers') or [], b.get('layers') or []
	if la != lb:
		added = [k for k in lb if k not in la]
		removed = [k for k in la if k not in lb]
		out.append({'what': 'layers', 'added': added, 'removed': removed, 'order': not added and not removed})
	return out

# - Text --------------------------------
def _where(c):
	parts = []
	if 'element' in c: parts.append('e%d' % c['element'])
	if 'contour' in c: parts.append('c%d' % c['contour'])
	return ' '.join(parts)

def _list(items, limit=6):
	if len(items) <= limit: return ', '.join(items)
	return ', '.join(items[:limit]) + ' +{} more'.format(len(items) - limit)

def describe(c):
	'''One readable line for a structured change (without the layer).'''
	w = c['what']
	if w == 'move':
		n = len(c['nodes'])
		axes = []
		if c.get('approx'):
			sx, sy = ('x ~' + _signed(round(c['dx'], 1))), ('y ~' + _signed(round(c['dy'], 1)))
			if any(abs(d[0]) > TOL for d in c['deltas']): axes.append(sx)
			if any(abs(d[1]) > TOL for d in c['deltas']): axes.append(sy)
			return '{} nodes, {}'.format(n, ' '.join(axes))
		if abs(c['dx']) > TOL: axes.append('x ' + _signed(c['dx']))
		if abs(c['dy']) > TOL: axes.append('y ' + _signed(c['dy']))
		return '{} node{}, {}'.format(n, '' if n == 1 else 's', ' '.join(axes))
	if w == 'type': return '{} node type change{}'.format(len(c['nodes']), '' if len(c['nodes']) == 1 else 's')
	if w == 'smooth': return '{} node{} {}'.format(len(c['nodes']), '' if len(c['nodes']) == 1 else 's', 'smooth' if c['to'] else 'not smooth')
	if w == 'node_name': return '{} node name change{}'.format(len(c['nodes']), '' if len(c['nodes']) == 1 else 's')
	if w == 'start':
		parts = ['e%d c%d %+d' % (e, k, sh) for e, k, sh in c['contours']]
		return 'start point moved: ' + _list(parts)
	if w == 'direction':
		return 'direction reversed: ' + _list(['e%d c%d' % (e, k) for e, k in c['contours']])
	if w == 'nodes': return '{}: nodes {} -> {}'.format(_where(c), c['from'], c['to'])
	if w == 'contours': return '{}: contours {} -> {}'.format(_where(c), c['from'], c['to'])
	if w == 'elements': return 'elements {} -> {}'.format(c['from'], c['to'])
	if w == 'closed': return '{} {}'.format(_where(c), 'closed' if c['to'] else 'opened')
	if w == 'transform': return '{} transform changed'.format(_where(c))
	if w == 'element_name': return '{} renamed {!r} -> {!r}'.format(_where(c), c['from'], c['to'])
	if w == 'element_ref': return '{} reference {} -> {}'.format(_where(c), c['from'], c['to'])
	if w in ('advance', 'advance_height'):
		return '{} {} -> {}'.format(w.replace('_', ' '), _num(c['from']) if c['from'] is not None else '-', _num(c['to']) if c['to'] is not None else '-')
	if w == 'metrics': return 'metrics {} {!r} -> {!r}'.format(c['key'], c['from'], c['to'])
	if w == 'flags': return 'flags {} -> {}'.format(','.join(c['from'] or []) or '-', ','.join(c['to'] or []) or '-')
	if w == 'anchor':
		if c['from'] is None: return 'anchor {} added'.format(c['name'])
		if c['to'] is None: return 'anchor {} removed'.format(c['name'])
		return 'anchor {} x {} y {}'.format(c['name'], _signed(c['to'][0] - c['from'][0]), _signed(c['to'][1] - c['from'][1]))
	if w == 'guides': return 'guidelines changed ({} -> {})'.format(c['from'], c['to'])
	if w == 'layer_added': return 'layer added'
	if w == 'layer_removed': return 'layer removed'
	if w == 'layers':
		if c.get('order'): return 'layer order changed'
		parts = []
		if c['added']: parts.append('layers added: ' + ', '.join(c['added']))
		if c['removed']: parts.append('layers removed: ' + ', '.join(c['removed']))
		return '; '.join(parts)
	if w in ('name', 'unicodes', 'mark'): return '{} {!r} -> {!r}'.format(w, c['from'], c['to'])
	return w

# - Glyph diff --------------------------
def diff_glyph(states, before, after):
	'''Compact diff between two glyph state maps.
	states: {hash: state}. Returns
		{'layers': {key: [changes]}, 'glyph': [changes], 'text': [lines], 'unknown_before': bool}'''
	result = {'layers': OrderedDict(), 'glyph': [], 'text': [], 'unknown_before': before is None}
	if after is None: return result
	if before is None:
		result['text'].append('state recorded (no earlier state)')
		return result

	for key in model.changed_keys(before, after):
		a = states.get(before[key]) if key in before else None
		b = states.get(after[key]) if key in after else None
		if key == model.GLYPH_KEY:
			result['glyph'] = diff_glyph_data(a, b)
			continue
		changes = diff_layer(a, b)
		if changes: result['layers'][key] = changes

	# - Text: layers with identical change lines are listed together
	for c in result['glyph']:
		result['text'].append(describe(c))
	groups = OrderedDict()
	for key, changes in result['layers'].items():
		lines = tuple(describe(c) for c in changes)
		groups.setdefault(lines, []).append(key)
	for lines, keys in groups.items():
		label = ('layer ' if len(keys) == 1 else 'layers ') + ', '.join(keys)
		for line in lines:
			result['text'].append('{}, {}'.format(line, label))
	return result

def changed_nodes(changes):
	'''[[e, c, n]] of nodes touched by move / type / smooth / name changes.'''
	out = []
	for c in changes:
		if c['what'] in ('move', 'type', 'smooth', 'node_name'):
			out.extend([n[0], n[1], n[2]] for n in c['nodes'])
	return out

def summary_line(diff_result, limit=3):
	'''Short text for one glyph: the first `limit` lines, then "+N more".'''
	text = diff_result['text']
	if not text: return 'no change'
	if len(text) <= limit: return '; '.join(text)
	return '; '.join(text[:limit]) + '; +{} more'.format(len(text) - limit)
