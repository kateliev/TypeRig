# MODULE: TypeRig / Proxy / FontLab / Recorder / State
# -----------------------------------------------------------
# FontLab glyph -> recorder model state (core.recorder.model).
#
# Reads flGlyph / flLayer directly: one pass, plain values, no
# proxy objects per node. trGlyph.eject() gives the same geometry
# as core objects but measured about 45x slower in FontLab 9
# (1,547 nodes x 7 layers: 1.8 s against 37 ms), too slow for a
# read at every flush; it also has no layer flags and no metrics
# expressions. Read only: nothing here changes the font.
#
# Also: the cheap change signature of a glyph (all layers) for
# the settle timer, and the node selection of the active layer.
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

import fontlab as fl6

from typerig.core.recorder import model
from typerig.proxy.fl.gui.canvas_overlay import fl_layer_signature

# - Init --------------------------------
__version__ = '1.0.0'

# - Helpers -----------------------------
def qv(obj, name, default=None):
	'''Property-or-method read that never raises.'''
	try:
		value = getattr(obj, name)
		return value() if callable(value) else value
	except Exception:
		return default

def _transform(shape):
	try:
		t = shape.transform
		return (t.m11(), t.m12(), t.m21(), t.m22(), t.dx(), t.dy())
	except Exception:
		return None

def _ref(shape):
	'''Name of the glyph a component refers to, else the shape data name.'''
	sd = qv(shape, 'shapeData')
	if sd is None: return None
	try:
		if sd.isComponent:
			cg = qv(sd, 'componentGlyph')
			name = qv(cg, 'name') if cg is not None else None
			if name: return 'glyph:' + str(name)
	except Exception:
		pass
	name = qv(sd, 'name')
	return str(name) if name else None

def _point(obj):
	for attr in ('position', 'center', 'point'):
		p = qv(obj, attr)
		if p is not None:
			try:
				return p.x(), p.y()
			except Exception:
				continue
	return 0., 0.

# - Layer and glyph ---------------------
def layer_flags(layer):
	flags = []
	if qv(layer, 'isMasterLayer'): flags.append('master')
	if qv(layer, 'isMaskLayer'): flags.append('mask')
	if qv(layer, 'isService'): flags.append('service')
	if qv(layer, 'isWireframe'): flags.append('wireframe')
	return flags

def read_layer(layer):
	'''flLayer -> layer state dict (model.make_layer).'''
	elements = []
	for shape in layer.shapes:
		contours = []
		for contour in shape.contours:
			nodes = [model.make_node(n.x, n.y, n.type, n.smooth, n.name) for n in contour.nodes()]
			contours.append(model.make_contour(nodes, contour.closed))
		elements.append(model.make_element(contours, name=qv(shape, 'name', ''), ref=_ref(shape), tx=_transform(shape)))

	anchors = []
	for a in layer.anchors or []:
		p = a.point
		anchors.append((a.name, p.x(), p.y()))

	guides = []
	for g in layer.guidelines or []:
		x, y = _point(g)
		guides.append((qv(g, 'name', '') or '', x, y, qv(g, 'angle', 0.) or 0.))

	advh = layer.advanceHeight if qv(layer, 'hasAdvanceHeight') else None
	metrics = {'left': qv(layer, 'metricsLeft'), 'right': qv(layer, 'metricsRight'), 'width': qv(layer, 'metricsWidth')}
	return model.make_layer(layer.name, layer_flags(layer), layer.advanceWidth, advh, metrics, elements, anchors, guides)

def fl_layers(glyph):
	'''[(key, flLayer)] of recorded layers in order (FontLab-generated ones skipped).'''
	layers = [l for l in glyph.layers if not model.is_generated_layer(l.name)]
	return list(zip(model.layer_keys([l.name for l in layers]), layers))

def _unicodes(glyph):
	'''Unicodes live on the FontGate glyph; flGlyph has none (FontLab 9).'''
	try:
		fg = glyph.fgPackage[glyph.name]
		return [int(u) for u in (fg.unicodes or [])]
	except Exception:
		return []

def read_glyph(glyph):
	'''flGlyph -> (state map, {hash: state}).'''
	pairs = fl_layers(glyph)
	layer_objs = {key: read_layer(l) for key, l in pairs}
	gobj = model.make_glyph(glyph.name, _unicodes(glyph), qv(glyph, 'mark', 0), [k for k, _ in pairs])
	return model.glyph_state(gobj, layer_objs)

def signature(glyph, active_only=False):
	'''Cheap change signature: fl_layer_signature of every recorded layer (or
	of the active layer only) plus the layer names. It misses start point,
	direction, smooth flags, anchors and metrics: flush() always compares the
	full state.'''
	try:
		if active_only:
			layer = glyph.activeLayer
			return (layer.name, fl_layer_signature(layer)) if layer is not None else None
		return tuple((l.name, fl_layer_signature(l)) for l in glyph.layers if not model.is_generated_layer(l.name))
	except Exception:
		return None

# - Selection ---------------------------
def selection(glyph, layer_name=None):
	'''[[element, contour, node]] of selected nodes of a layer (active by default).'''
	try:
		layer = glyph.activeLayer if layer_name is None else glyph.getLayerByName(layer_name)
	except Exception:
		return None
	if layer is None: return None
	out = []
	try:
		for ei, shape in enumerate(layer.shapes):
			for ci, contour in enumerate(shape.contours):
				for ni, n in enumerate(contour.nodes()):
					if n.selected: out.append([ei, ci, ni])
	except Exception:
		return None
	return out

def active_layer_name(glyph):
	layer = qv(glyph, 'activeLayer')
	return str(layer.name) if layer is not None else None

# - Locating glyphs ---------------------
def current():
	'''(fgFont, flGlyph) of the current glyph, or (None, None). Built the
	TypeRig way (pGlyph), so the flGlyph stays attached to its font.'''
	try:
		font, glyph = fl6.CurrentFont(), fl6.CurrentGlyph()
		if font is None or glyph is None: return None, None
		return font, fl6.flGlyph(glyph, font)
	except Exception:
		return None, None

def font_path(font):
	try:
		return str(font.path or '')
	except Exception:
		return ''

def find_glyph(font, name):
	'''flGlyph by name in an fgFont, or None.'''
	try:
		if not font.has_key(name): return None
	except Exception:
		pass
	try:
		g = font[name]
		return fl6.flGlyph(g, font) if g is not None else None
	except Exception:
		return None
