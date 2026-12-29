# MODULE: TypeRig / Core / Recorder / Model
# -----------------------------------------------------------
# Canonical data of the TypeRig Recorder: layer states, their
# hash, glyph state maps and events. Plain Python data only, no
# FontLab and no Qt, so that any editor adapter can feed it.
#
# Layer state (one dict per layer, hashed as a unit):
#   {'name': str,
#    'flags': ['master', 'mask', 'service', 'wireframe'],   (present ones)
#    'adv': float, 'advh': float | None,
#    'metrics': {'left': expr, 'right': expr, 'width': expr}, (set ones)
#    'elements': [{'name': str, 'ref': str | None, 'tx': [6 floats] | None,
#                  'contours': [{'closed': bool,
#                                'nodes': [[x, y, type, smooth(0|1)(, name)], ...]}]}],
#    'anchors': [[name, x, y], ...],
#    'guides': [[name, x, y, angle], ...]}
#
# Node types are FontLab's and TypeRig core's own (NOT the UFO
# names): 'on' on-curve point, 'curve' cubic off-curve handle
# (BCP), 'off' quadratic off-curve point. A cubic segment is
# on, curve, curve, on. See CONVENTIONS, written into clean.json.
#
# Node coordinates are element-local; 'tx' is the element
# transform (m11, m12, m21, m22, dx, dy). Node order carries the
# start point and the direction.
#
# Glyph-level data is a state of its own under the key GLYPH_KEY:
#   {'name': str, 'unicodes': [int], 'mark': int, 'layers': [layer keys in order]}
# A glyph state is then a map {layer key: hash, GLYPH_KEY: hash}.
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

import datetime
import hashlib
import json

# - Init --------------------------------
__version__ = '1.0.0'

FORMAT_VERSION = 1
ROUND = 4
GLYPH_KEY = '@glyph'

# Written into clean.json so a reader (an analyst or an LLM) needs no other source.
CONVENTIONS = {
	'node': '[x, y, type, smooth (0|1), name (only when set)]',
	'node_types': {
		'on': 'on-curve point',
		'curve': 'cubic off-curve handle (BCP); a cubic segment is on, curve, curve, on',
		'off': 'quadratic (TrueType) off-curve point',
	},
	'node_types_note': 'FontLab / TypeRig names, not UFO: in UFO "curve" is an on-curve point; here it is a handle',
	'coordinates': 'font units, element-local; element transform tx = [m11, m12, m21, m22, dx, dy]: x\' = m11*x + m21*y + dx, y\' = m12*x + m22*y + dy',
	'order': 'node order is the contour order: the first node is the start point; order gives the direction',
	'addresses': '[element, contour, node] indices into the layer state of the same step',
	'layer_state': 'states[hash]: {name, flags, adv, advh, metrics, elements[{name, ref, tx, contours[{closed, nodes}]}], anchors[[name, x, y]], guides[[name, x, y, angle]]}',
	'glyph_state': 'before / after: {layer key: hash, "@glyph": hash of {name, unicodes, mark, layers}}; duplicate layer names get " [2]"',
}

KINDS = ('start', 'action', 'button', 'script', 'command', 'manual', 'undo', 'redo', 'marker')
CHANGE_KINDS = ('action', 'button', 'script', 'command', 'manual', 'undo', 'redo')

# - Numbers -----------------------------
def rnd(value):
	'''Round a coordinate to ROUND decimals as a float; -0.0 becomes 0.0.'''
	v = round(float(value), ROUND)
	return v + 0. if v != 0 else 0.

def rnd_list(values):
	return [rnd(v) for v in values]

# - Canonical form and hash -------------
def canonical(obj):
	'''Canonical JSON text: sorted keys, no spaces, UTF-8 kept.'''
	return json.dumps(obj, sort_keys=True, separators=(',', ':'), ensure_ascii=False, allow_nan=False)

def state_hash(obj):
	'''SHA-1 (hex) of the canonical JSON of a state.'''
	return hashlib.sha1(canonical(obj).encode('utf-8')).hexdigest()

# - Layer keys --------------------------
def is_generated_layer(name):
	'''FontLab-generated layers (names starting with #) are not recorded.'''
	return str(name).startswith('#')

def layer_keys(names):
	'''Unique keys for layer names in order. A repeated name gets a
	suffix (" [2]", " [3]" ...), so duplicates never overwrite each other.'''
	names = [str(n) for n in names]
	real = set(names)
	used, counts, out = set(), {}, []
	for name in names:
		key = name
		if key in used:
			n = counts.get(name, 1)
			while True:
				n += 1
				key = u'{} [{}]'.format(name, n)
				if key not in used and key not in real: break
			counts[name] = n
		used.add(key)
		out.append(key)
	return out

# - Builders ----------------------------
def make_node(x, y, node_type, smooth=False, name=None):
	node = [rnd(x), rnd(y), str(node_type), 1 if smooth else 0]
	if name: node.append(str(name))
	return node

def make_layer(name, flags=(), adv=0., advh=None, metrics=None, elements=(), anchors=(), guides=()):
	'''Normalised layer state (see the module header).'''
	return {
		'name': str(name),
		'flags': sorted(set(flags)),
		'adv': rnd(adv),
		'advh': None if advh is None else rnd(advh),
		'metrics': {k: str(v) for k, v in sorted((metrics or {}).items()) if v not in (None, '')},
		'elements': list(elements),
		'anchors': sorted([[str(a[0]), rnd(a[1]), rnd(a[2])] for a in anchors]),
		'guides': [[str(g[0]), rnd(g[1]), rnd(g[2]), rnd(g[3])] for g in guides],
	}

def make_element(contours, name='', ref=None, tx=None):
	return {'name': str(name or ''), 'ref': None if ref in (None, '') else str(ref),
			'tx': None if tx is None else rnd_list(tx), 'contours': list(contours)}

def make_contour(nodes, closed=True):
	return {'closed': bool(closed), 'nodes': list(nodes)}

def make_glyph(name, unicodes=(), mark=0, layers=()):
	return {'name': str(name), 'unicodes': [int(u) for u in unicodes], 'mark': int(mark or 0),
			'layers': list(layers)}

# - Glyph state maps --------------------
def glyph_state(glyph_obj, layer_objs):
	'''(state map, {hash: object}) for a glyph object and {layer key: layer object}.'''
	objs = {}
	smap = {}
	for key, obj in layer_objs.items():
		h = state_hash(obj)
		objs[h] = obj
		smap[key] = h
	h = state_hash(glyph_obj)
	objs[h] = glyph_obj
	smap[GLYPH_KEY] = h
	return smap, objs

def same_state(a, b):
	'''True when two glyph state maps are equal (None is never equal).'''
	return a is not None and b is not None and a == b

def changed_keys(a, b):
	'''Layer keys whose hash differs between two state maps.'''
	a, b = a or {}, b or {}
	return sorted(k for k in set(a) | set(b) if a.get(k) != b.get(k))

# - Time --------------------------------
def now_iso():
	'''Local time with offset, millisecond precision.'''
	t = datetime.datetime.now().astimezone()
	return t.isoformat(timespec='milliseconds')

# - Event -------------------------------
def make_event(eid, kind, title='', t=None, t_end=None, source=None, args=None, ui=None, history=None,
			   glyphs=None, active_layer=None, selection_before=None, selection_after=None, note='',
			   error=None, truncated=False, extra=None):
	'''Event dict with every field present. Missing information is None, never a guess.'''
	if kind not in KINDS: raise ValueError('Unknown event kind {!r}'.format(kind))
	ev = {
		'id': int(eid),
		't': t or now_iso(),
		't_end': t_end,
		'kind': kind,
		'title': title or '',
		'source': source,
		'args': args,
		'ui': ui,
		'history': history,
		'glyphs': glyphs or [],
		'active_layer': active_layer,
		'selection_before': selection_before,
		'selection_after': selection_after,
		'note': note or '',
		'error': error,
		'truncated': bool(truncated),
	}
	if extra: ev.update(extra)
	return ev

def glyph_entry(name, before, after, extra=None):
	'''One glyph of an event: name, before map (or None), after map.'''
	entry = {'name': str(name), 'before': before, 'after': after}
	if extra: entry.update(extra)
	return entry

# - Values in arguments -----------------
_PRIMITIVES = (bool, int, float, str, type(None))

def describe_value(value, depth=0):
	'''JSON-safe description of an argument. Primitives, lists, tuples and
	dicts are kept; anything else becomes {'type': ..., 'name': ...} without
	calling repr (repr of a live editor object can be slow or unsafe).'''
	if isinstance(value, float):
		return value if value == value and value not in (float('inf'), float('-inf')) else str(value)
	if isinstance(value, _PRIMITIVES): return value
	if depth > 4: return {'type': type(value).__name__}
	if isinstance(value, (list, tuple)):
		return [describe_value(v, depth + 1) for v in list(value)[:200]]
	if isinstance(value, dict):
		return {str(k): describe_value(v, depth + 1) for k, v in list(value.items())[:200]}
	out = {'type': type(value).__name__}
	for attr in ('objectName', 'name'):
		try:
			v = getattr(value, attr, None)
			v = v() if callable(v) else v
			if isinstance(v, str) and v:
				out['name'] = v
				break
		except Exception:
			continue
	return out
