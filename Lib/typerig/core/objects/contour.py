# MODULE: TypeRig / Core / Contour (Object)
# -----------------------------------------------------------
# (C) Vassil Kateliev, 2017-2021 	(http://www.kateliev.com)
# (C) Karandash Type Foundry 		(http://www.karandash.eu)
#------------------------------------------------------------
# www.typerig.com
# SPDX-License-Identifier: AGPL-3.0-only

# No warranties. By using this you agree
# that you use it at your own risk!

# - Dependencies ------------------------
from collections import namedtuple
import math

from typerig.core.objects.point import Point
from typerig.core.objects.line import Line
from typerig.core.objects.array import PointArray
from typerig.core.objects.cubicbezier import CubicBezier
from typerig.core.objects.quadraticbezier import QuadraticBezier
from typerig.core.objects.transform import Transform, TransformOrigin
from typerig.core.objects.utils import Bounds
from typerig.core.func.math import slerp_angle, interpolate_directional

from typerig.core.fileio.xmlio import XMLSerializable, register_xml_class

from typerig.core.func.utils import isMultiInstance
from typerig.core.func.transform import adaptive_scale, lerp
from typerig.core.objects.atom import Container
from typerig.core.objects.node import Node, DirectionalNode, node_types

# - Init -------------------------------
__version__ = '0.9.0'

# 3-point Gauss-Legendre on [0, 1]: exact for polynomials up to degree 5
_GL3 = ((0.5 - math.sqrt(15.)/10., 5./18.), (0.5, 8./18.), (0.5 + math.sqrt(15.)/10., 5./18.))

# - Classes -----------------------------
CONTOUR_KIND_BEZIER = 'bezier'
CONTOUR_KIND_HOBBY = 'hobby'

@register_xml_class
class Contour(Container, XMLSerializable):
	__slots__ = ('name', 'closed', 'clockwise', 'transform', 'kind', '_offset_clean_converged')

	XML_TAG = 'contour'
	XML_ATTRS = ['name', 'identifier', 'kind', 'closed', 'clockwise']
	XML_CHILDREN = {'node': 'nodes'}
	XML_LIB_ATTRS = []
	XML_ATTR_DEFAULTS = {'closed': False}

	def __init__(self, nodes=None, **kwargs):
		# - Kind dispatch (bezier vs hobby)
		kind = kwargs.pop('kind', None)

		# Knots may arrive as `knots=[...]` (preferred for hobby) or under `nodes`.
		knots = kwargs.pop('knots', None)
		if knots is not None:
			nodes = knots
			if kind is None:
				kind = CONTOUR_KIND_HOBBY

		if kind is None:
			kind = CONTOUR_KIND_BEZIER

		# Pick the right element factory for the contour kind.
		if 'default_factory' in kwargs:
			factory = kwargs.pop('default_factory')
		elif kind == CONTOUR_KIND_HOBBY:
			from typerig.core.objects.hobbyspline import HobbyKnot
			factory = HobbyKnot
		else:
			factory = Node

		super(Contour, self).__init__(nodes, default_factory=factory, **kwargs)

		self.kind = kind
		self.transform = kwargs.pop('transform', Transform())

		# - offset_outline_clean diagnostics (not serialized; read by hosts
		#   via getattr(contour, '_offset_clean_converged', None))
		self._offset_clean_converged = None

		# - Metadata
		if not kwargs.pop('proxy', False): # Initialize in proxy mode
			self.name = kwargs.pop('name', '')
			self.closed = kwargs.pop('closed', False)
			self.clockwise = kwargs.pop('clockwise', self.get_winding())

	# -- XML serialization (kind dispatch) ------
	@classmethod
	def from_XML(cls, element):
		'''Parse a contour element. Dispatches on `kind` attribute:
		hobby contours read <knot> children, bezier contours read <node>.
		Missing `kind` defaults to bezier for backwards compatibility.
		'''
		from xml.etree import ElementTree as ET
		from typerig.core.fileio.xmlio import (
			_convert_xml_attr, _parse_plist_dict
		)

		if isinstance(element, str):
			element = ET.fromstring(element)

		attrs = {}
		for attr_name in cls.XML_ATTRS:
			value = element.get(attr_name)
			if value is not None:
				attrs[attr_name] = _convert_xml_attr(value)

		kind = attrs.get('kind', CONTOUR_KIND_BEZIER)

		if kind == CONTOUR_KIND_HOBBY:
			from typerig.core.objects.hobbyspline import HobbyKnot
			knot_elems = element.findall('knot')
			if knot_elems:
				attrs['knots'] = [HobbyKnot.from_XML(e) for e in knot_elems]
		else:
			node_elems = element.findall('node')
			if node_elems:
				attrs['nodes'] = [Node.from_XML(e) for e in node_elems]

		# - lib section (preserve existing behaviour)
		lib_elem = element.find('lib')
		if lib_elem is not None:
			dict_elem = lib_elem.find('dict')
			if dict_elem is not None:
				lib_data = _parse_plist_dict(dict_elem)
				for attr_name in cls.XML_LIB_ATTRS:
					if attr_name in lib_data:
						attrs[attr_name] = lib_data.pop(attr_name)
				if lib_data:
					attrs['lib'] = lib_data

		return cls(**attrs)

	# -- Properties -----------------------------
	@property
	def is_hobby(self):
		return getattr(self, 'kind', CONTOUR_KIND_BEZIER) == CONTOUR_KIND_HOBBY

	@property
	def is_bezier(self):
		return getattr(self, 'kind', CONTOUR_KIND_BEZIER) == CONTOUR_KIND_BEZIER

	@property
	def nodes(self):
		return self.data

	@nodes.setter
	def nodes(self, other):
		if isinstance(other, self.__class__):
			self.data = other.data
		elif isinstance(other, (tuple, list)):
			self.data = [self._coerce(item) for item in other]

	@property
	def knots(self):
		'''Hobby knots (alias of self.data when kind == "hobby").'''
		return self.data

	@knots.setter
	def knots(self, other):
		if isinstance(other, self.__class__):
			self.data = other.data
		elif isinstance(other, (tuple, list)):
			self.data = [self._coerce(item) for item in other]

	@property
	def selected_nodes(self):
		return [node for node in self.nodes if node.selected]

	@property
	def selected_indices(self):
		return [idx for idx in range(len(self.nodes)) if self.nodes[idx].selected]
	
	@property
	def bounds(self):
		assert len(self.data) > 0, 'Cannot return bounds for <{}> with length {}'.format(self.__class__.__name__, len(self.data))
		return Bounds([node.point.tuple for node in self.data])

	@property
	def tight_bounds(self):
		'''True (curve-accurate) bounding box.

		Unlike `bounds` (control box: all nodes INCLUDING off-curve BCPs),
		this walks the segments and takes curve extrema via get_bbox(),
		so overshooting handles do not inflate the box. `bounds` keeps its
		control-box semantics — panels and delta code depend on it.
		'''
		assert len(self.data) > 0, 'Cannot return bounds for <{}> with length {}'.format(self.__class__.__name__, len(self.data))

		if len(self.data) < 2:
			return self.bounds

		corners = []

		for segment in self.segments:
			if isinstance(segment, Line):
				corners.append((segment.p0.x, segment.p0.y))
				corners.append((segment.p1.x, segment.p1.y))
			else:
				bbox = segment.get_bbox()
				corners.append((bbox['x'], bbox['y']))
				corners.append((bbox['x_max'], bbox['y_max']))

		if not corners:
			return self.bounds

		return Bounds(corners)

	@property
	def node_segments(self):
		return self.get_segments(get_point=False)

	@property
	def point_segments(self):
		return self.get_segments(get_point=True)

	@property
	def segments(self):
		obj_segments = []

		for node_seg in self.node_segments:
			points = [n.point for n in node_seg]
			num = len(node_seg)

			if num == 2:
				obj_segments.append(Line(*points))

			elif num == 4 and node_seg[1].type == node_types['curve']:
				# Cubic bezier: on, curve, curve, on
				obj_segments.append(CubicBezier(*points))

			elif num >= 3:
				# TT quadratic (simple or complex)
				# Expand complex TT runs via implicit on-curves at midpoints
				off_points = points[1:-1]
				p_start = points[0]

				for i in range(len(off_points)):
					q = off_points[i]

					if i < len(off_points) - 1:
						# Implicit on-curve at midpoint to next off-curve
						q_next = off_points[i + 1]
						p_end = Point((q.x + q_next.x) * 0.5, (q.y + q_next.y) * 0.5)
					else:
						# Last off-curve connects to final on-curve
						p_end = points[-1]

					obj_segments.append(QuadraticBezier(p_start, q, p_end))
					p_start = p_end

		return obj_segments

	@property
	def point_array(self):
		return PointArray([node.point for node in self.nodes])

	@point_array.setter
	def point_array(self, other):
		contour_nodes = self.nodes

		if isinstance(other, PointArray) and len(other) == len(contour_nodes):
			for idx in range(len(contour_nodes)):
				contour_nodes[idx].point = other[idx]

	@property 
	def on_curve_points(self):
		'''Return list of on-curve points (segment start points).'''
		return [seg.p0 for seg in self.segments]

	@property
	def all_points_flat(self):
		'''Return flat list of all coordinates for polyline rendering.'''
		pts = self.sample(steps_per_segment=100)
		if pts:
			pts.append(pts[0])  # close
		return pts
		
	@property
	def signed_area(self):
		'''Signed area via shoelace on sampled polyline.
		Positive = CCW, Negative = CW.
		More accurate than get_on_area() for curved contours.
		Deprecated alias for get_signed_area('sampled').
		'''
		return self.get_signed_area('sampled')

	@property
	def is_ccw(self):
		'''True if contour winds counter-clockwise (outer in PS convention).'''
		return self.signed_area > 0

	@property
	def has_quadratic(self):
		'''True if contour contains any TT quadratic segments.'''
		for node in self.nodes:
			if node.type == node_types['off']:
				return True
		return False

	@property
	def is_mixed(self):
		'''True if contour contains both cubic and quadratic segments.'''
		has_cubic = any(n.type == node_types['curve'] for n in self.nodes)
		has_tt = any(n.type == node_types['off'] for n in self.nodes)
		return has_cubic and has_tt

	def _assert_cubic_only(self, method_name):
		'''Raise NotImplementedError if contour contains quadratic segments.'''
		if self.has_quadratic:
			raise NotImplementedError(
				'{}: TT quadratic contours are not supported. '
				'Use to_cubic_contour() to convert first.'.format(method_name)
			)

	# -- Functions ------------------------------
	@property
	def start_index(self):
		'''Index of the start node in self.data. Core/FL convention: first node.
		Host proxies with a different convention (GS3: last node) override this.'''
		return 0

	def set_start(self, index):
		index = self.nodes[index].prev_on.idx if not self.nodes[index].is_on else index
		self.data = self.data[index:] + self.data[:index] 

	def get_winding(self):
		'''Check if contour has clockwise winding direction'''
		if getattr(self, 'kind', CONTOUR_KIND_BEZIER) == CONTOUR_KIND_HOBBY:
			return self._get_knot_area() > 0
		return self.get_on_area() > 0

	def _exact_area(self):
		'''Closed-form signed area (Green's theorem) of a closed contour of
		lines and cubics, or None where it does not apply (open, Hobby,
		quadratic). For a cubic, x*y' - y*x' is a degree-5 polynomial, so
		3-point Gauss-Legendre is exact. Much faster than sampling.'''
		if not self.closed or self.is_hobby or self.has_quadratic or len(self.data) < 3:
			return None

		area = 0.
		for seg in self.get_segments(get_point=True):
			if len(seg) == 2:
				area += seg[0].x * seg[1].y - seg[1].x * seg[0].y

			elif len(seg) == 4:
				(x0, y0), (x1, y1), (x2, y2), (x3, y3) = [(p.x, p.y) for p in seg]
				for t, w in _GL3:
					mt = 1. - t
					b0, b1, b2, b3 = mt*mt*mt, 3.*mt*mt*t, 3.*mt*t*t, t*t*t
					d0, d1, d2 = 3.*mt*mt, 6.*mt*t, 3.*t*t
					x = b0*x0 + b1*x1 + b2*x2 + b3*x3
					y = b0*y0 + b1*y1 + b2*y2 + b3*y3
					dx = d0*(x1 - x0) + d1*(x2 - x1) + d2*(x3 - x2)
					dy = d0*(y1 - y0) + d1*(y2 - y1) + d2*(y3 - y2)
					area += w * (x*dy - y*dx)
			else:
				return None

		return area * 0.5

	def get_signed_area(self, mode='on'):
		'''Signed shoelace area. Positive = CCW (y-up).
		mode: 'on' (on-curve polygon), 'sampled' (curve-accurate, 100 steps/segment),
		'exact' (closed form for lines and cubics; falls back to 'sampled'),
		'knots' (hobby knot positions).
		Single shoelace core — only the point list varies with mode.
		'''
		if mode == 'exact':
			area = self._exact_area()
			return area if area is not None else self.get_signed_area('sampled')

		if mode == 'sampled':
			pts = self.sample(steps_per_segment=100)
		elif mode == 'knots':
			pts = [(item.x, item.y) for item in self.data]
		elif mode == 'on':
			pts = [(node.x, node.y) for node in self.data if node.is_on]
		else:
			raise ValueError('Unknown mode: {}'.format(mode))

		n = len(pts)
		if n < 3:
			return 0.

		area = 0.
		for i in range(n):
			j = (i + 1) % n
			area += pts[i][0]*pts[j][1] - pts[j][0]*pts[i][1]

		return area * 0.5

	def get_on_area(self):
		'''Get contour area using on curve points only.
		Historical sign convention: positive = clockwise (y-up) —
		get_winding() and reverse() depend on it.
		Deprecated alias for -get_signed_area('on').
		'''
		return -self.get_signed_area('on')

	def _get_knot_area(self):
		'''Shoelace area on hobby knot positions (no segment expansion).
		Historical sign convention: positive = clockwise (y-up).
		Deprecated alias for -get_signed_area('knots').
		'''
		return -self.get_signed_area('knots')

	def get_segments(self, get_point=False):
		assert len(self.data) > 1, 'Cannot return segments for contour with length {}'.format(len(self.data))
		contour_segments = []
		contour_nodes = self.data[:]
		if self.closed:
			# Walk from the first on-curve: a closed contour may start with
			# off-curves (Glyphs keeps the start node LAST). data is not reordered.
			start = next((i for i, n in enumerate(contour_nodes) if n.is_on), 0)
			contour_nodes = contour_nodes[start:] + contour_nodes[:start]
			contour_nodes.append(contour_nodes[0])

		while len(contour_nodes):
			node = contour_nodes[0]
			contour_nodes= contour_nodes[1:]
			segment = [node.point] if get_point else [node]

			for node in contour_nodes:
				segment.append(node.point if get_point else node)
				if node.is_on: break

			contour_segments.append(segment)
			contour_nodes = contour_nodes[len(segment)-2:]

		return contour_segments[:-1]

	def reverse(self):
		reversed_data = list(reversed(self.data))
		self.clockwise = not self.clockwise
		# - An offcurve could never be first node
		on_index = next(i for i, node in enumerate(reversed_data) if node.type == 'on')
		self.data = reversed_data[on_index:] + reversed_data[:on_index]

	def split(self, index, expanded=False):
		'''Split contour at on-curve node `index`.

		Closed contour: rotate to start at `index`, duplicate the cut node at end,
		set ``closed = False``. Returns ``None``.

		Open contour: split into two open pieces at `index`. Self becomes the
		first piece (nodes[0..index]); returns a new ``Contour`` with the second
		piece (copy of node[index] + nodes[index+1..end]). Both pieces share a
		copy of the cut node at the boundary.

		Mirrors ``flContour.breakContour(int)`` semantics:
		``flContour/Nothing`` — single contour or None.

		Arguments:
			index (int): on-curve node index to cut at.
			expanded (bool): if True, offset the duplicated cut-endpoint nodes
				by 1 unit apart along the segment tangent so the cut is
				visually visible. Mirrors
				``flContour.breakContourExpanded(idx, 1.0)``.

		Returns:
			Contour | None
		'''
		if index < 0 or index >= len(self.data):
			return None

		cut_node = self.data[index]
		if not cut_node.is_on:
			return None

		if self.closed:
			# Open the contour: rotate to start at index, duplicate cut node at end
			rotated = self.data[index:] + self.data[:index]
			end_copy = cut_node.clone()
			self.data = rotated + [end_copy]
			self.closed = False
			if expanded:
				self._expand_cut(self.data[0], self.data[-1])
			return None

		# Open contour: split into two pieces
		first_data = self.data[:index + 1]
		start_copy = cut_node.clone()
		second_data = [start_copy] + self.data[index + 1:]
		new_contour = self.__class__(second_data, closed=False,
		                             default_factory=self._subclass)
		self.data = first_data
		if expanded:
			self._expand_cut(self.data[-1], new_contour.data[0])
		return new_contour

	def glue(self, other):
		'''Append `other`'s nodes to self and close. Mutates self, returns self.

		Both contours should be open. The glued contour is set ``closed = True``.
		Mirrors the welding step in
		``TRContourActionCollector.contour_slice``.

		Arguments:
			other (Contour): contour whose nodes are appended.

		Returns:
			Contour: self.
		'''
		if other is None or not len(other.data):
			self.closed = True
			return self

		self.data = list(self.data) + list(other.data)
		self.closed = True
		return self

	def _expand_cut(self, node_a, node_b):
		'''Offset two coincident cut-endpoint nodes apart by 1 unit along the
		tangent direction at the cut.

		`node_a` is the last node of the first piece (its tangent points
		backward toward the previous node). `node_b` is the first node of the
		second piece (its tangent points forward toward the next node).
		Mirrors ``flContour.breakContourExpanded(idx, 1.0)``.
		'''
		try:
			prev_a = node_a.prev_on
			next_b = node_b.next_on
		except (AttributeError, IndexError):
			return

		if prev_a is None or next_b is None:
			return

		# Move node_a 1 unit toward prev_a, node_b 1 unit toward next_b
		for node, target in ((node_a, prev_a), (node_b, next_b)):
			dx = target.x - node.x
			dy = target.y - node.y
			length = math.hypot(dx, dy)
			if length < 1e-9:
				continue
			node.x += dx / length
			node.y += dy / length

	def cleanup_collinear(self, tolerance=1.0):
		'''Remove on-curve nodes that are collinear with both straight-line
		neighbors and therefore geometrically redundant.

		Intended to be called after an expanded split + close sequence
		to clean up leftover T-junction nodes (e.g. 3-4-5-6 becomes 3-6
		when 4 and 5 lie on the segment).

		Arguments:
			tolerance (float): max perpendicular distance (in units) to
				still count as collinear. Default 1.0.

		Returns:
			int: number of nodes removed.
		'''
		remove_indices = []

		for node in list(self.nodes):
			if not node.is_on:
				continue

			prev_n = node.prev
			next_n = node.next

			if prev_n is None or next_n is None:
				continue

			if not prev_n.is_on or not next_n.is_on:
				continue

			px, py = prev_n.x, prev_n.y
			nx, ny = next_n.x, next_n.y
			cx, cy = node.x, node.y

			dx, dy = nx - px, ny - py
			seg_len = math.hypot(dx, dy)

			if seg_len < 1e-9:
				remove_indices.append(node.idx)
				continue

			cross = abs((cx - px) * dy - (cy - py) * dx)
			distance = cross / seg_len

			if distance <= tolerance:
				remove_indices.append(node.idx)

		for i in sorted(remove_indices, reverse=True):
			self.pop(i)

		return len(remove_indices)

	def set_weight(self, wx, wy):
		'''Set x and y weights (a.k.a. stems) for all nodes'''
		for node in self.nodes:
			node.weight.x = wx
			node.weight.y = wy

	# - Compatibility ---------------------------
	def diff_compatibility(self, other):
		'''Diagnose WHERE interpolation compatibility breaks against `other`.

		Returns a list of dict records, empty when compatible:
			{'kind': 'node_count', 'self': n, 'other': m}          — and stops
			{'kind': 'node_type', 'index': i, 'self': t, 'other': t} — ALL mismatches

		is_compatible()-style hash checks stay the fast path; use this
		only when you need the exact break location (MM workflows).
		'''
		if len(self.nodes) != len(other.nodes):
			return [{'kind': 'node_count', 'self': len(self.nodes), 'other': len(other.nodes)}]

		result = []

		for i, (n0, n1) in enumerate(zip(self.nodes, other.nodes)):
			if n0.type != n1.type:
				result.append({'kind': 'node_type', 'index': i, 'self': n0.type, 'other': n1.type})

		return result

	# - Hit testing -----------------------------
	def contains_point(self, point, steps_per_segment=32):
		'''Winding-aware point-in-contour test.

		The contour is polygonized with sample() and tested with a ray
		caster (func.geometry.point_in_polygon). Points exactly ON the
		outline are UNDEFINED — the underlying ray-caster is half-open;
		do not rely on edge behavior.

		Args:
			point: Point, Node, or (x, y) tuple/list
			steps_per_segment (int): polygonization density

		Returns:
			bool
		'''
		from typerig.core.func.geometry import point_in_polygon

		# Duck-type .x/.y first (Point, Node, Anchor), fall back to indexing
		try:
			x, y = point.x, point.y
		except AttributeError:
			x, y = point[0], point[1]

		# Quick-reject on the curve-accurate box
		if not self.tight_bounds.contains(x, y):
			return False

		polygon = self.sample(steps_per_segment)

		if len(polygon) < 3:
			return False

		return point_in_polygon((x, y), polygon)

	# - Intersections ---------------------------
	@staticmethod
	def _segment_to_cubic_tuple(segment):
		'''Represent any segment as a 4-point cubic tuple for algo.intersect.
		Lines are elevated exactly; quadratics via lossless degree elevation.
		'''
		from typerig.core.algo.intersect import line_to_cubic

		if isinstance(segment, Line):
			return line_to_cubic(segment.p0.tuple, segment.p1.tuple)

		if isinstance(segment, QuadraticBezier):
			return segment.to_cubic().tuple

		return segment.tuple

	def intersections(self, other_contour, tolerance=0.1):
		'''All segment-pair intersections with another contour.

		Args:
			other_contour (Contour): contour to intersect with
			tolerance (float): spatial precision of reported points

		Returns:
			list of (seg_i, seg_j, t_i, t_j, (x, y)) where seg_i indexes
			self.segments and seg_j indexes other_contour.segments.
		'''
		from typerig.core.algo.intersect import curve_curve_intersections, curve_bbox

		self_cubics = [self._segment_to_cubic_tuple(seg) for seg in self.segments]
		other_cubics = [other_contour._segment_to_cubic_tuple(seg) for seg in other_contour.segments]

		self_boxes = [curve_bbox(c) for c in self_cubics]
		other_boxes = [curve_bbox(c) for c in other_cubics]

		result = []

		for i, (ci, bi) in enumerate(zip(self_cubics, self_boxes)):
			for j, (cj, bj) in enumerate(zip(other_cubics, other_boxes)):
				# Cheap segment-bbox reject before recursing
				if bi[0] > bj[2] or bj[0] > bi[2] or bi[1] > bj[3] or bj[1] > bi[3]:
					continue

				for t_i, t_j, pt in curve_curve_intersections(ci, cj, tolerance):
					result.append((i, j, t_i, t_j, pt))

		return result

	def self_intersections(self, tolerance=0.1):
		'''All self-intersections of this contour (segment pairs within it).

		Adjacent segments share an endpoint; hits near that shared endpoint
		(within a small t window, sized to the clipper's t-precision at the
		default tolerance) are dropped so only genuine crossings are reported.

		Args:
			tolerance (float): spatial precision of reported points

		Returns:
			list of (seg_i, seg_j, t_i, t_j, (x, y)) with seg_i < seg_j.
		'''
		from typerig.core.algo.intersect import curve_curve_intersections, curve_bbox

		cubics = [self._segment_to_cubic_tuple(seg) for seg in self.segments]
		boxes = [curve_bbox(c) for c in cubics]
		num = len(cubics)
		endpoint_t = 5e-3

		result = []

		for i in range(num):
			for j in range(i + 1, num):
				if boxes[i][0] > boxes[j][2] or boxes[j][0] > boxes[i][2] or boxes[i][1] > boxes[j][3] or boxes[j][1] > boxes[i][3]:
					continue

				# Which shared endpoints must be filtered out
				consecutive = (j == i + 1)
				wraparound = (self.closed and i == 0 and j == num - 1)

				for t_i, t_j, pt in curve_curve_intersections(cubics[i], cubics[j], tolerance):
					if consecutive and t_i > 1. - endpoint_t and t_j < endpoint_t:
						continue

					if wraparound and t_j > 1. - endpoint_t and t_i < endpoint_t:
						continue

					result.append((i, j, t_i, t_j, pt))

		return result

	# - Transformation --------------------------
	def apply_transform(self):
		for node in self.nodes:
			node.x, node.y = self.transform.applyTransformation(node.x, node.y)

	def shift(self, delta_x, delta_y):
		'''Shift the contour by given amout'''
		for node in self.nodes:
			node.point += Point(delta_x, delta_y)

	def align_to(self, entity, mode=(TransformOrigin.CENTER, TransformOrigin.CENTER), 
	             align=(True, True)):
		'''Align contour to another entity using transformation origins.
		
		Arguments:
			entity (Contour, Point, tuple(x,y)):
				Object to align to

			mode (tuple(TransformOrigin, TransformOrigin)):
				Alignment origins for (self, other). Must use TransformOrigin enum.

			align (tuple(bool, bool)):
				Align X, Align Y. Set to False to disable alignment on that axis.
		
		Returns:
			Nothing (modifies contour in place)
		'''
		align_matrix = self.bounds.align_matrix
		self_x, self_y = align_matrix[mode[0].code]

		if isinstance(entity, self.__class__):
			other_x, other_y = entity.bounds.align_matrix[mode[1].code]
			delta_x = other_x - self_x if align[0] else 0.
			delta_y = other_y - self_y if align[1] else 0.

		elif isinstance(entity, Point):
			delta_x = entity.x - self_x if align[0] else 0.
			delta_y = entity.y - self_y if align[1] else 0.

		elif isinstance(entity, (tuple, list)):
			delta_x = entity[0] - self_x if align[0] else 0.
			delta_y = entity[1] - self_y if align[1] else 0.

		self.shift(delta_x, delta_y)

	def lerp_function(self, other):
		'''Linear interpolation function to Node or Point
		Args:
			other -> Contour
			
		Returns:
			lerp function(tx, ty) with parameters:
			tx, ty (float, float) : Interpolation times (anisotropic X, Y) 
		'''
		node_array = [(n0.point, n1.point) for n0, n1 in zip(self.nodes, other.nodes)]

		def func(tx, ty):
			for idx in range(len(self.nodes)):
				self.nodes[idx].point = Point(lerp(node_array[idx][0].x, node_array[idx][1].x, tx), lerp(node_array[idx][0].y, node_array[idx][1].y, ty))

		return func	

	def delta_function(self, other):
		'''Adaptive scaling function to Node
		Args:
			other -> Contour

		Returns:
			Delta function(scale=(1.,1.), time=(0.,0.), transalte=(0.,0.), angle=0., compensate=(0.,0.)) with parameters:
				scale(sx, sy) -> tuple((float, float) : Scale factors (X, Y)
				time(tx, ty) -> tuple((float, float) : Interpolation times (anisotropic X, Y) 
				translate(dx, dy) -> tuple((float, float) : Translate values (X, Y) 
				angle -> (radians) : Angle of sharing (for italic designs)  
				compensate(cx, cy) -> tuple((float, float) : Compensation factor 0.0 (no compensation) to 1.0 (full compensation) (X,Y)
		'''
		node_array = [(n0.point.tuple, n1.point.tuple, n0.weight.tuple, n1.weight.tuple) for n0, n1 in zip(self.nodes, other.nodes)]
		
		def func(scale=(1.,1.), time=(0.,0.), transalte=(0.,0.), angle=0., compensate=(0.,0.)):
			for idx in range(len(self.nodes)):
				self.nodes[idx].point = Point(adaptive_scale((node_array[idx][0], node_array[idx][1]), scale, transalte, time, compensate, angle, (node_array[idx][2][0], node_array[idx][3][0], node_array[idx][2][1], node_array[idx][3][1])))

		return func

	# -- SDF / Offset related -------------------------
	def sample(self, steps_per_segment=64):
		'''Sample contour into a polyline of (x, y) tuples.
		Args:
			steps_per_segment (int): samples per bezier segment
		Returns:
			list of tuple(x, y)
		'''
		points = []

		for segment in self.segments:
			for j in range(steps_per_segment):
				t = j / float(steps_per_segment)
				pt = segment.solve_point(t)
				points.append((pt.x, pt.y))

		return points

	def sample_with_normals(self, steps_per_segment=64):
		'''Sample contour points paired with outward unit normals.

		Normal convention: right-hand normal (dy, -dx).
		For CCW (outer) contours this points outward.
		For CW (inner) contours this points inward into filled area.

		Args:
			steps_per_segment (int): samples per bezier segment

		Returns:
			list of ((px, py), (nx, ny))
		'''
		result = []

		for segment in self.segments:
			if isinstance(segment, CubicBezier):
				for j in range(steps_per_segment):
					t = j / float(steps_per_segment)
					pt = segment.solve_point(t)
					_pt, d1, _d2 = segment.solve_derivative_at_time(t)
					mag = math.sqrt(d1.x * d1.x + d1.y * d1.y)

					if mag > 1e-10:
						nx, ny = d1.y / mag, -d1.x / mag
					else:
						nx, ny = 0.0, 0.0

					result.append(((pt.x, pt.y), (nx, ny)))

			elif isinstance(segment, QuadraticBezier):
				for j in range(steps_per_segment):
					t = j / float(steps_per_segment)
					pt = segment.solve_point(t)
					_pt, d1, _d2 = segment.solve_derivative_at_time(t)
					mag = math.sqrt(d1.x * d1.x + d1.y * d1.y)

					if mag > 1e-10:
						nx, ny = d1.y / mag, -d1.x / mag
					else:
						nx, ny = 0.0, 0.0

					result.append(((pt.x, pt.y), (nx, ny)))

			elif isinstance(segment, Line):
				dx = segment.p1.x - segment.p0.x
				dy = segment.p1.y - segment.p0.y
				mag = math.sqrt(dx * dx + dy * dy)

				if mag > 1e-10:
					nx, ny = dy / mag, -dx / mag
				else:
					nx, ny = 0.0, 0.0

				for j in range(steps_per_segment):
					t = j / float(steps_per_segment)
					pt = segment.solve_point(t)
					result.append(((pt.x, pt.y), (nx, ny)))

		return result

	@staticmethod
	def _segment_normals(segment, epsilon=0.5):
		'''Compute outward normals and curvature at segment endpoints.

		Handles degenerate (zero-length / collapsed) segments gracefully:
		returns None for normals that cannot be determined, letting the 
		caller resolve them from neighboring segments.

		Args:
			segment: CubicBezier or Line object
			epsilon (float): Below this chord length, segment is degenerate.

		Returns:
			tuple: (n_start, n_end, k_start, k_end)
				n_start, n_end: (nx, ny) unit normal or None if degenerate
				k_start, k_end: curvature float (0.0 if degenerate)
		'''
		if isinstance(segment, CubicBezier):
			# Check if fully collapsed (all points within epsilon)
			chord = abs(segment.p3 - segment.p0)

			if chord < epsilon:
				# Also check if handles extend meaningfully
				h_out = abs(segment.p1 - segment.p0)
				h_in = abs(segment.p2 - segment.p3)

				if h_out < epsilon and h_in < epsilon:
					return None, None, 0., 0.

			# Start normal from P0->P1 tangent
			tan0 = segment.p1 - segment.p0
			m0 = abs(tan0)

			if m0 < 1e-10:
				tan0 = segment.p3 - segment.p0
				m0 = abs(tan0)

			n0 = (tan0.y / m0, -tan0.x / m0) if m0 > 1e-10 else None

			# End normal from P2->P3 tangent
			tan3 = segment.p3 - segment.p2
			m3 = abs(tan3)

			if m3 < 1e-10:
				tan3 = segment.p3 - segment.p0
				m3 = abs(tan3)

			n3 = (tan3.y / m3, -tan3.x / m3) if m3 > 1e-10 else None

			# Curvature: safe against zero-length
			k0 = 0.
			k3 = 0.

			if n0 is not None:
				try:
					k0 = segment.solve_curvature(0.0)
				except (ZeroDivisionError, ValueError):
					k0 = 0.

			if n3 is not None:
				try:
					k3 = segment.solve_curvature(1.0)
				except (ZeroDivisionError, ValueError):
					k3 = 0.

			return n0, n3, k0, k3

		elif isinstance(segment, QuadraticBezier):
			# Check if fully collapsed
			chord = abs(segment.p2 - segment.p0)

			if chord < epsilon:
				h_ctrl = abs(segment.p1 - segment.p0)

				if h_ctrl < epsilon:
					return None, None, 0., 0.

			# Start normal from P0->P1 tangent
			tan0 = segment.p1 - segment.p0
			m0 = abs(tan0)

			if m0 < 1e-10:
				tan0 = segment.p2 - segment.p0
				m0 = abs(tan0)

			n0 = (tan0.y / m0, -tan0.x / m0) if m0 > 1e-10 else None

			# End normal from P1->P2 tangent
			tan2 = segment.p2 - segment.p1
			m2 = abs(tan2)

			if m2 < 1e-10:
				tan2 = segment.p2 - segment.p0
				m2 = abs(tan2)

			n2 = (tan2.y / m2, -tan2.x / m2) if m2 > 1e-10 else None

			# Curvature
			k0 = 0.
			k2 = 0.

			if n0 is not None:
				try:
					k0 = segment.solve_curvature(0.0)
				except (ZeroDivisionError, ValueError):
					k0 = 0.

			if n2 is not None:
				try:
					k2 = segment.solve_curvature(1.0)
				except (ZeroDivisionError, ValueError):
					k2 = 0.

			return n0, n2, k0, k2

		elif isinstance(segment, Line):
			dx = segment.p1.x - segment.p0.x
			dy = segment.p1.y - segment.p0.y
			m = math.sqrt(dx * dx + dy * dy)

			if m < epsilon:
				return None, None, 0., 0.

			n = (dy / m, -dx / m)
			return n, n, 0., 0.

		return None, None, 0., 0.

	def _compute_miter_displacements(self, distance):
		'''Compute miter displacement vectors for all on-curve junction nodes.

		Handles degenerate (zero-length) segments: their None normals are 
		filtered out, and orphaned nodes inherit displacement from the 
		nearest resolved neighbor along the contour.

		Args:
			distance (float): Offset amount in font units.

		Returns:
			tuple: (seg_info, on_disp)
				seg_info: list of (n_start, n_end, k_start, k_end) per segment
				on_disp: dict {id(node): (dx, dy)} for all on-curve nodes
		'''
		segments = self.segments
		node_segs = self.node_segments
		num_seg = len(segments)

		# --- Pass 1: per-segment normals and curvature ---
		seg_info = []

		for segment in segments:
			seg_info.append(self._segment_normals(segment))

		# --- Pass 2: collect non-None normals per junction node ---
		on_normals = {}

		for si in range(num_seg):
			nodes = node_segs[si]
			n_start, n_end, _, _ = seg_info[si]

			for node, normal in [(nodes[0], n_start), (nodes[-1], n_end)]:
				nid = id(node)

				if nid not in on_normals:
					on_normals[nid] = []

				if normal is not None:
					on_normals[nid].append(normal)

		# --- Miter formula for nodes with normals ---
		on_disp = {}

		for nid, normals in on_normals.items():
			if len(normals) == 0:
				continue

			elif len(normals) == 1:
				n = normals[0]
				on_disp[nid] = (n[0] * distance, n[1] * distance)

			elif len(normals) == 2:
				n1, n2 = normals
				dot = n1[0] * n2[0] + n1[1] * n2[1]
				denom = 1.0 + dot

				if denom < 0.15:
					denom = 0.15

				sx = n1[0] + n2[0]
				sy = n1[1] + n2[1]
				on_disp[nid] = (distance * sx / denom, distance * sy / denom)

			else:
				sx = sum(n[0] for n in normals)
				sy = sum(n[1] for n in normals)
				mag = math.sqrt(sx * sx + sy * sy)

				if mag > 1e-10:
					on_disp[nid] = (sx / mag * distance, sy / mag * distance)
				else:
					on_disp[nid] = (0., 0.)

		# --- Propagate to orphaned nodes (degenerate segments only) ---
		if len(on_disp) < len(on_normals):
			junction_ids = []

			for si in range(num_seg):
				nodes = node_segs[si]
				nid = id(nodes[0])

				if not junction_ids or junction_ids[-1] != nid:
					junction_ids.append(nid)

			n_junctions = len(junction_ids)

			for ji, nid in enumerate(junction_ids):
				if nid in on_disp:
					continue

				fwd_disp = None
				bwd_disp = None

				for step in range(1, n_junctions):
					fwd_nid = junction_ids[(ji + step) % n_junctions]

					if fwd_nid in on_disp:
						fwd_disp = on_disp[fwd_nid]
						break

				for step in range(1, n_junctions):
					bwd_nid = junction_ids[(ji - step) % n_junctions]

					if bwd_nid in on_disp:
						bwd_disp = on_disp[bwd_nid]
						break

				if fwd_disp is not None and bwd_disp is not None:
					on_disp[nid] = (
						(fwd_disp[0] + bwd_disp[0]) * 0.5,
						(fwd_disp[1] + bwd_disp[1]) * 0.5
					)
				elif fwd_disp is not None:
					on_disp[nid] = fwd_disp
				elif bwd_disp is not None:
					on_disp[nid] = bwd_disp
				else:
					on_disp[nid] = (0., 0.)

		return seg_info, on_disp

	@staticmethod
	def _build_offset_nodes(segments, node_segs, seg_info, on_disp, distance, curvature_correction, closed):
		'''Build new node list from computed displacements.

		Shared by offset_outline, offset_outline_sdf, etc.

		Args:
			segments: list of segment objects
			node_segs: list of node lists per segment
			seg_info: list of (n_start, n_end, k_start, k_end) per segment
			on_disp: dict {id(node): (dx, dy)} displacement per on-curve node
			distance: original signed offset distance (for curvature sign)
			curvature_correction: bool
			closed: bool

		Returns:
			Contour: New offset contour.
		'''
		new_node_list = []

		for si in range(len(segments)):
			segment = segments[si]
			nodes = node_segs[si]
			_, _, k_start, k_end = seg_info[si]

			if isinstance(segment, CubicBezier) and len(nodes) == 4:
				p0, bcp_out, bcp_in, p3 = nodes
				d0 = on_disp.get(id(p0), (0., 0.))
				d3 = on_disp.get(id(p3), (0., 0.))

				new_p0x = p0.x + d0[0]
				new_p0y = p0.y + d0[1]
				new_bcp_out_x = bcp_out.x + d0[0]
				new_bcp_out_y = bcp_out.y + d0[1]
				new_bcp_in_x = bcp_in.x + d3[0]
				new_bcp_in_y = bcp_in.y + d3[1]

				if curvature_correction and (k_start != 0. or k_end != 0.):
					s0 = max(0.1, min(1.0 + distance * k_start, 5.0))

					if abs(s0 - 1.0) > 1e-6:
						hx = new_bcp_out_x - new_p0x
						hy = new_bcp_out_y - new_p0y
						new_bcp_out_x = new_p0x + hx * s0
						new_bcp_out_y = new_p0y + hy * s0

					s3 = max(0.1, min(1.0 + distance * k_end, 5.0))

					if abs(s3 - 1.0) > 1e-6:
						new_p3x = p3.x + d3[0]
						new_p3y = p3.y + d3[1]
						hx = new_bcp_in_x - new_p3x
						hy = new_bcp_in_y - new_p3y
						new_bcp_in_x = new_p3x + hx * s3
						new_bcp_in_y = new_p3y + hy * s3

				new_node_list.append(Node(new_p0x, new_p0y, type='on', smooth=p0.smooth))
				new_node_list.append(Node(new_bcp_out_x, new_bcp_out_y, type='curve', smooth=bcp_out.smooth))
				new_node_list.append(Node(new_bcp_in_x, new_bcp_in_y, type='curve', smooth=bcp_in.smooth))

			elif isinstance(segment, QuadraticBezier) and len(nodes) == 3:
				p0, qcp, p2 = nodes
				d0 = on_disp.get(id(p0), (0., 0.))
				d2 = on_disp.get(id(p2), (0., 0.))

				new_p0x = p0.x + d0[0]
				new_p0y = p0.y + d0[1]
				# Off-curve control point gets averaged displacement
				new_qcp_x = qcp.x + (d0[0] + d2[0]) * 0.5
				new_qcp_y = qcp.y + (d0[1] + d2[1]) * 0.5

				if curvature_correction and (k_start != 0. or k_end != 0.):
					s0 = max(0.1, min(1.0 + distance * k_start, 5.0))

					if abs(s0 - 1.0) > 1e-6:
						hx = new_qcp_x - new_p0x
						hy = new_qcp_y - new_p0y
						new_qcp_x = new_p0x + hx * s0
						new_qcp_y = new_p0y + hy * s0

				new_node_list.append(Node(new_p0x, new_p0y, type='on', smooth=p0.smooth))
				new_node_list.append(Node(new_qcp_x, new_qcp_y, type=node_types['off'], smooth=qcp.smooth))

			elif isinstance(segment, Line) and len(nodes) == 2:
				p0 = nodes[0]
				d0 = on_disp.get(id(p0), (0., 0.))
				new_node_list.append(Node(p0.x + d0[0], p0.y + d0[1], type='on', smooth=p0.smooth))

		return Contour(new_node_list, closed=closed, proxy=False)

	def offset_outline(self, distance, curvature_correction=True):
		'''Offset contour using analytical Bezier normals with miter joins.
		Returns a NEW Contour — does not modify the original.

		At each junction between segments, the miter formula is used:
		  disp = d * (n_in + n_out) / (1 + dot(n_in, n_out))
		This guarantees perpendicular distance = d to each adjacent edge,
		keeping lines parallel and curves at correct distance.

		Handles degenerate (zero-length / collapsed) segments: their nodes
		inherit displacement from the nearest non-degenerate neighbor,
		preserving point compatibility for Multiple Master workflows.

		Normal convention: right-hand normal (tan.y, -tan.x).
		  - Positive distance = expand (thicken strokes)
		  - Negative distance = contract (thin strokes)

		Args:
			distance (float): Offset amount in font units. 
			curvature_correction (bool): Scale handles by (1 + d * kappa).

		Returns:
			Contour: New offset contour with same node structure.
		'''
		self._assert_cubic_only('offset_outline')

		if len(self.segments) == 0:
			return self.clone()

		seg_info, on_disp = self._compute_miter_displacements(distance)

		return self._build_offset_nodes(
			self.segments, self.node_segments, seg_info, on_disp,
			distance, curvature_correction, self.closed
		)

	def offset_outline_inplace(self, distance, curvature_correction=True):
		'''Offset contour in place using analytical Bezier normals.

		Convenience wrapper: computes offset_outline() then applies 
		the result back to this contour's nodes.

		Args:
			distance (float): Offset amount in font units.
			curvature_correction (bool): Scale handles by (1 + d * kappa).
		'''
		new_contour = self.offset_outline(distance, curvature_correction)
		new_nodes = new_contour.nodes

		if len(new_nodes) == len(self.nodes):
			for i in range(len(self.nodes)):
				self.nodes[i].x = new_nodes[i].x
				self.nodes[i].y = new_nodes[i].y

	# -- Offset loop cleanup --------------------------
	@staticmethod
	def _split_segment_at(segment, t, weld_point=None):
		'''Split a Line or CubicBezier at parameter t. When weld_point is
		given, both halves' shared endpoint is snapped exactly onto it.
		Returns (head, tail) segment objects.
		'''
		if isinstance(segment, Line):
			mid = Point(weld_point) if weld_point is not None else segment.solve_point(t)
			return Line(Point(segment.p0), Point(mid)), Line(Point(mid), Point(segment.p1))

		head, tail = segment.solve_slice(t)

		if weld_point is not None:
			wx, wy = weld_point
			head.p3.x, head.p3.y = wx, wy
			tail.p0.x, tail.p0.y = wx, wy

		return head, tail

	@staticmethod
	def _segments_area(segments, steps=16):
		'''Unsigned shoelace area of a sampled segment run (treated closed).'''
		pts = []

		for segment in segments:
			for k in range(steps):
				pt = segment.solve_point(k / float(steps))
				pts.append((pt.x, pt.y))

		n = len(pts)

		if n < 3:
			return 0.

		area = 0.

		for i in range(n):
			j = (i + 1) % n
			area += pts[i][0] * pts[j][1] - pts[j][0] * pts[i][1]

		return abs(area * 0.5)

	@staticmethod
	def _segments_to_contour(segments, closed=True):
		'''Rebuild a Contour from an ordered run of Line/CubicBezier segments.
		Consecutive segments are assumed to share endpoints (welded).
		'''
		nodes = []

		for segment in segments:
			nodes.append(Node(segment.p0.x, segment.p0.y, type=node_types['on']))

			if isinstance(segment, CubicBezier):
				nodes.append(Node(segment.p1.x, segment.p1.y, type=node_types['curve']))
				nodes.append(Node(segment.p2.x, segment.p2.y, type=node_types['curve']))

		if not closed and segments:
			last = segments[-1]
			end = last.p3 if isinstance(last, CubicBezier) else last.p1
			nodes.append(Node(end.x, end.y, type=node_types['on']))

		return Contour(nodes, closed=closed, proxy=False)

	def offset_outline_clean(self, distance, curvature_correction=True, tolerance=0.5):
		'''Offset contour and prune the self-intersection loops that
		offset_outline() produces at concave joins for large distances.
		Returns a NEW Contour — does not modify the original.

		WARNING: the output DOES NOT PRESERVE NODE COUNT — welding removes
		the node runs that form the pruned loops, so the result is NOT
		point-compatible with the source (use plain offset_outline() when
		Multiple Master compatibility matters).

		At each crossing the two involved segments are split at the
		intersection, and of the two possible node runs between the split
		points the one with the LESSER sampled area (the collapse loop) is
		dropped; the split points are welded into one on-curve node.
		Repeats until clean or 10 passes; sets `_offset_clean_converged`
		(True/False) on the returned contour, mirroring the scale_with_axis
		diagnostics pattern.

		Args:
			distance (float): Offset amount in font units.
			curvature_correction (bool): Scale handles by (1 + d * kappa).
			tolerance (float): spatial precision of crossing detection.

		Returns:
			Contour: New offset contour with loops removed.
		'''
		result = self.offset_outline(distance, curvature_correction)
		result._offset_clean_converged = True

		for _pass in range(10):
			crossings = result.self_intersections(tolerance)

			if not crossings:
				return result

			seg_i, seg_j, t_i, t_j, pt = crossings[0]
			segments = result.segments

			i_head, i_tail = self._split_segment_at(segments[seg_i], t_i, pt)
			j_head, j_tail = self._split_segment_at(segments[seg_j], t_j, pt)

			# Two candidate loops formed by the crossing:
			#   between   : (seg_i after t_i) .. (seg_j up to t_j)
			#   complement: (seg_j after t_j) .. wrap .. (seg_i up to t_i)
			loop_between = [i_tail] + segments[seg_i + 1:seg_j] + [j_head]
			loop_complement = [j_tail] + segments[seg_j + 1:] + segments[:seg_i] + [i_head]

			if result.closed:
				# Keep the loop with the larger area, drop the collapse loop
				if self._segments_area(loop_between) >= self._segments_area(loop_complement):
					kept = loop_between
				else:
					kept = loop_complement

				new_contour = self._segments_to_contour(kept, closed=True)
			else:
				# Open contour: only the between-loop can be dropped
				kept = segments[:seg_i] + [i_head, j_tail] + segments[seg_j + 1:]
				new_contour = self._segments_to_contour(kept, closed=False)

			new_contour._offset_clean_converged = True
			result = new_contour

		# Pass cap reached — best effort, flag non-convergence
		if result.self_intersections(tolerance):
			result._offset_clean_converged = False

		return result

	def offset_outline_sdf(self, distance, sdf, curvature_correction=True, clamp_factor=0.9):
		'''Offset contour using analytical normals with SDF distance clamping.
		Returns a NEW Contour — does not modify the original.

		Direction: identical to offset_outline() — analytical normals with
		miter formula at junctions. This is geometrically exact.

		Distance: the SDF provides topology-aware clamping. At each on-curve
		node, the SDF value tells us the distance to the nearest OTHER 
		contour edge. If the requested offset would overshoot the medial 
		axis (i.e. collide with another stroke or counter), the displacement 
		is reduced to prevent self-intersection.

		Handles degenerate (zero-length / collapsed) segments identically
		to offset_outline().

		The clamp_factor (0.0-1.0) controls how much of the available space 
		to use: 0.9 means stop at 90% of the medial axis distance.

		Falls back to analytical offset if no SDF is available.

		Args:
			distance (float): Offset amount in font units.
			sdf (SignedDistanceField): Precomputed SDF for the layer.
			curvature_correction (bool): Scale handles by (1 + d * kappa).
			clamp_factor (float): Fraction of medial axis to allow (0.0-1.0).

		Returns:
			Contour: New offset contour.
		'''
		self._assert_cubic_only('offset_outline_sdf')

		if sdf is None or not sdf.is_computed:
			return self.offset_outline(distance, curvature_correction)

		if len(self.segments) == 0:
			return self.clone()

		# --- Passes 1-2: identical to offset_outline ---
		seg_info, on_disp = self._compute_miter_displacements(distance)

		# --- Pass 3: SDF distance clamping ---
		# Build nid -> node lookup for coordinate access
		node_segs = self.node_segments
		nid_to_node = {}

		for si in range(len(self.segments)):
			nodes = node_segs[si]

			for node in [nodes[0], nodes[-1]]:
				nid_to_node[id(node)] = node

		on_disp_clamped = {}

		for nid, disp in on_disp.items():
			disp_mag = math.sqrt(disp[0] * disp[0] + disp[1] * disp[1])

			if disp_mag < 1e-10:
				on_disp_clamped[nid] = disp
				continue

			node = nid_to_node.get(nid)

			if node is None:
				on_disp_clamped[nid] = disp
				continue

			dx_unit = disp[0] / disp_mag
			dy_unit = disp[1] / disp_mag
			max_safe = disp_mag

			for step_frac in (0.25, 0.5, 0.75, 1.0):
				test_x = node.x + dx_unit * disp_mag * step_frac
				test_y = node.y + dy_unit * disp_mag * step_frac
				sdf_val = sdf.query(test_x, test_y)

				if distance < 0 and sdf_val > 0:
					max_safe = min(max_safe, disp_mag * step_frac * clamp_factor)
					break

				if distance > 0 and sdf_val < 0:
					max_safe = min(max_safe, disp_mag * step_frac * clamp_factor)
					break

			if max_safe < disp_mag:
				scale = max_safe / disp_mag
				on_disp_clamped[nid] = (disp[0] * scale, disp[1] * scale)
			else:
				on_disp_clamped[nid] = disp

		# --- Pass 4: build new contour ---
		# Use clamped effective distance for curvature correction
		return self._build_offset_nodes(
			self.segments, node_segs, seg_info, on_disp_clamped,
			distance, curvature_correction, self.closed
		)

	# -- Angle-compensated scaling via corrective offset ----------------
	@staticmethod
	def _segment_tangent_angles(segment, epsilon=0.5):
		'''Compute tangent angles at segment endpoints.

		Convention:
			theta = 0      -> horizontal tangent
			theta = pi/2   -> vertical tangent

		Args:
			segment: CubicBezier or Line object
			epsilon (float): Below this chord length, segment is degenerate.

		Returns:
			tuple: (theta_start, theta_end) or (None, None) if degenerate
		'''
		if isinstance(segment, CubicBezier):
			chord = abs(segment.p3 - segment.p0)

			if chord < epsilon:
				h_out = abs(segment.p1 - segment.p0)
				h_in = abs(segment.p2 - segment.p3)

				if h_out < epsilon and h_in < epsilon:
					return None, None

			# Start tangent from P0->P1 (or chord as fallback)
			tan0 = segment.p1 - segment.p0
			m0 = abs(tan0)

			if m0 < 1e-10:
				tan0 = segment.p3 - segment.p0
				m0 = abs(tan0)

			theta0 = math.atan2(tan0.y, tan0.x) if m0 > 1e-10 else None

			# End tangent from P2->P3 (or chord as fallback)
			tan3 = segment.p3 - segment.p2
			m3 = abs(tan3)

			if m3 < 1e-10:
				tan3 = segment.p3 - segment.p0
				m3 = abs(tan3)

			theta3 = math.atan2(tan3.y, tan3.x) if m3 > 1e-10 else None

			return theta0, theta3

		elif isinstance(segment, QuadraticBezier):
			chord = abs(segment.p2 - segment.p0)

			if chord < epsilon:
				h_ctrl = abs(segment.p1 - segment.p0)

				if h_ctrl < epsilon:
					return None, None

			# Start tangent from P0->P1 (or chord as fallback)
			tan0 = segment.p1 - segment.p0
			m0 = abs(tan0)

			if m0 < 1e-10:
				tan0 = segment.p2 - segment.p0
				m0 = abs(tan0)

			theta0 = math.atan2(tan0.y, tan0.x) if m0 > 1e-10 else None

			# End tangent from P1->P2 (or chord as fallback)
			tan2 = segment.p2 - segment.p1
			m2 = abs(tan2)

			if m2 < 1e-10:
				tan2 = segment.p2 - segment.p0
				m2 = abs(tan2)

			theta2 = math.atan2(tan2.y, tan2.x) if m2 > 1e-10 else None

			return theta0, theta2

		elif isinstance(segment, Line):
			dx = segment.p1.x - segment.p0.x
			dy = segment.p1.y - segment.p0.y
			m = math.sqrt(dx * dx + dy * dy)

			if m < epsilon:
				return None, None

			theta = math.atan2(dy, dx)
			return theta, theta

		return None, None

	def scale_compensated(self, sx, sy, stx, sty, intensity=1.0):
		'''Scale contour with diagonal stroke weight compensation.
		Returns a NEW Contour — does not modify the original.

		Two-pass approach:
		  1. Naive affine scale by (sx, sy) — preserves Bezier topology
		  2. Corrective normal offset — fixes diagonal stroke weights

		The correction direction depends on the scaling:
		  Condensing (sx < sy): diagonals get thinned (they were too fat)
		  Expanding  (sx > sy): diagonals get grown (they were too thin)
		  Uniform    (sx == sy): no correction

		Uses the existing miter/normal infrastructure from offset_outline.

		Args:
			sx (float): Horizontal scale factor (must be > 0)
			sy (float): Vertical scale factor (must be > 0)
			stx (float): Horizontal stem width (vertical stroke width)
			sty (float): Vertical stem width (horizontal stroke width)
			intensity (float): Correction strength. Default 1.0.
				0.0 = no correction (pure naive scaling)
				1.0 = standard correction
				>1.0 = amplified correction
				Typical range: 0.5 to 2.0

		Returns:
			Contour: New contour with compensated scaling applied.
		'''
		from typerig.core.func.transform import diagonal_correction_offset

		self._assert_cubic_only('scale_compensated')

		if len(self.segments) == 0:
			return self.clone()

		segments = self.segments
		node_segs = self.node_segments
		num_seg = len(segments)

		# --- Pass 1: compute tangent angles from ORIGINAL geometry ---
		orig_angles = []

		for segment in segments:
			orig_angles.append(self._segment_tangent_angles(segment))

		# Resolve None angles from degenerate segments
		for si in range(num_seg):
			ts, te = orig_angles[si]

			if ts is None:
				for step in range(1, num_seg):
					ns, ne = orig_angles[(si + step) % num_seg]

					if ns is not None:
						ts = ns
						break

			if te is None:
				for step in range(1, num_seg):
					ns, ne = orig_angles[(si - step) % num_seg]

					if ne is not None:
						te = ne
						break

			orig_angles[si] = (ts if ts is not None else 0.,
							   te if te is not None else 0.)

		# --- Pass 2: clone and naive scale ---
		result = self.clone()

		for node in result.nodes:
			node.x *= sx
			node.y *= sy

		# Early out: no correction needed
		if abs(sx - sy) < 1e-12 or abs(intensity) < 1e-12:
			return result

		# --- Pass 3: compute normals from SCALED geometry ---
		scaled_segments = result.segments
		scaled_node_segs = result.node_segments

		scaled_seg_info = []

		for segment in scaled_segments:
			scaled_seg_info.append(self._segment_normals(segment))

		# --- Pass 4: per-node correction displacements ---
		on_data = {}  # nid -> list of (normal, correction_d)

		for si in range(num_seg):
			nodes = scaled_node_segs[si]
			n_start, n_end, _, _ = scaled_seg_info[si]
			theta_start, theta_end = orig_angles[si]

			d_start = diagonal_correction_offset(
				theta_start, sx, sy, stx, sty, intensity)
			d_end = diagonal_correction_offset(
				theta_end, sx, sy, stx, sty, intensity)

			for node, normal, d in [(nodes[0], n_start, d_start), 
									(nodes[-1], n_end, d_end)]:
				nid = id(node)

				if nid not in on_data:
					on_data[nid] = []

				if normal is not None:
					on_data[nid].append((normal, d))

		# Miter formula with per-node distance
		on_disp = {}

		for nid, entries in on_data.items():
			if len(entries) == 0:
				continue

			elif len(entries) == 1:
				n, d = entries[0]
				on_disp[nid] = (n[0] * d, n[1] * d)

			elif len(entries) == 2:
				(n1, d1), (n2, d2) = entries
				d_avg = (d1 + d2) * 0.5
				dot = n1[0] * n2[0] + n1[1] * n2[1]
				denom = 1.0 + dot

				if denom < 0.15:
					denom = 0.15

				mx = n1[0] + n2[0]
				my = n1[1] + n2[1]
				on_disp[nid] = (d_avg * mx / denom, d_avg * my / denom)

			else:
				d_avg = sum(e[1] for e in entries) / len(entries)
				mx = sum(e[0][0] for e in entries)
				my = sum(e[0][1] for e in entries)
				mag = math.sqrt(mx * mx + my * my)

				if mag > 1e-10:
					on_disp[nid] = (mx / mag * d_avg, my / mag * d_avg)
				else:
					on_disp[nid] = (0., 0.)

		# --- Propagate to orphaned nodes (degenerate segments) ---
		if len(on_disp) < len(on_data):
			junction_ids = []

			for si in range(num_seg):
				nodes = scaled_node_segs[si]
				nid = id(nodes[0])

				if not junction_ids or junction_ids[-1] != nid:
					junction_ids.append(nid)

			n_junctions = len(junction_ids)

			for ji, nid in enumerate(junction_ids):
				if nid in on_disp:
					continue

				fwd_disp = None
				bwd_disp = None

				for step in range(1, n_junctions):
					fwd_nid = junction_ids[(ji + step) % n_junctions]

					if fwd_nid in on_disp:
						fwd_disp = on_disp[fwd_nid]
						break

				for step in range(1, n_junctions):
					bwd_nid = junction_ids[(ji - step) % n_junctions]

					if bwd_nid in on_disp:
						bwd_disp = on_disp[bwd_nid]
						break

				if fwd_disp is not None and bwd_disp is not None:
					on_disp[nid] = (
						(fwd_disp[0] + bwd_disp[0]) * 0.5,
						(fwd_disp[1] + bwd_disp[1]) * 0.5)
				elif fwd_disp is not None:
					on_disp[nid] = fwd_disp
				elif bwd_disp is not None:
					on_disp[nid] = bwd_disp
				else:
					on_disp[nid] = (0., 0.)

		# --- Pass 5: apply correction offsets ---
		return self._build_offset_nodes(
			scaled_segments, scaled_node_segs, scaled_seg_info, on_disp,
			0., False, self.closed
		)

	def scale_compensated_inplace(self, sx, sy, stx, sty, intensity=1.0):
		'''Scale contour in place with diagonal stroke weight compensation.

		Args:
			sx, sy (float): Scale factors (must be > 0)
			stx (float): Horizontal stem width (vertical stroke width)
			sty (float): Vertical stem width (horizontal stroke width)
			intensity (float): Correction strength (0.0=none, 1.0=standard, >1.0=amplified)
		'''
		new_contour = self.scale_compensated(sx, sy, stx, sty, intensity)
		new_nodes = new_contour.nodes

		if len(new_nodes) == len(self.nodes):
			for i in range(len(self.nodes)):
				self.nodes[i].x = new_nodes[i].x
				self.nodes[i].y = new_nodes[i].y

	def delta_scale_compensated(self, delta, stems, scale,
								intensity=0.0, compensation=(0., 0.),
								shift=(0., 0.), italic_angle=False,
								extrapolate=False):
		'''Scale contour using DeltaMachine with diagonal compensation.
		Returns a NEW Contour — does not modify the original.

		Analyzes this contour's dominant stroke angle and adjusts
		the target stems before feeding to DeltaMachine:

		  Condensing (sx < sy): diagonal contours get lighter target stems
		  Expanding  (sx > sy): diagonal contours get heavier target stems
		  Cardinal contours (H/V strokes): no adjustment

		Args:
			delta (DeltaScale): DeltaScale object for this contour.
			stems (tuple): (stx, sty) target stem widths.
			scale (tuple): (sx, sy) scale factors.
			intensity (float): Diagonal compensation strength. Default 1.0.
			compensation (tuple): (cx, cy) DeltaMachine compensation factors.
			shift (tuple): (dx, dy) translation after scaling.
			italic_angle: Italic shear angle in radians, or False.
			extrapolate (bool): Allow extrapolation beyond master range.

		Returns:
			Contour: New contour with delta-scaled coordinates.
		'''
		from typerig.core.func.transform import contour_dominant_angle, adjust_stems_for_angle

		sx, sy = scale

		if intensity > 0.:
			target_stx, target_sty = stems
			
			# Analyze contour orientation from on-curve nodes
			on_curve = [(n.x, n.y) for n in self.nodes if n.type == 'on']
			angle = contour_dominant_angle(on_curve)

			# Adjust stems for this contour's angle
			adj_stx, adj_sty = adjust_stems_for_angle(
				target_stx, target_sty, angle, sx, sy, intensity)
		else:
			adj_stx, adj_sty = stems

		# Apply delta scaling with adjusted stems
		result = list(delta.scale_by_stem(
			(adj_stx, adj_sty),
			(sx, sy),
			compensation,
			shift,
			italic_angle,
			extrapolate
		))

		# Build new contour with scaled coordinates
		new_contour = self.clone()
		new_nodes = new_contour.nodes

		if len(result) == len(new_nodes):
			for i in range(len(new_nodes)):
				new_nodes[i].x = result[i][0]
				new_nodes[i].y = result[i][1]

		return new_contour

	def delta_scale_compensated_inplace(self, delta, stems, scale,
										intensity=0.0, compensation=(0., 0.),
										shift=(0., 0.), italic_angle=False,
										extrapolate=False):
		'''Scale contour in place using DeltaMachine with diagonal compensation.

		Args: Same as delta_scale_compensated().
		'''
		new_contour = self.delta_scale_compensated(
			delta, stems, scale, intensity,
			compensation, shift, italic_angle, extrapolate)

		new_nodes = new_contour.nodes

		if len(new_nodes) == len(self.nodes):
			for i in range(len(self.nodes)):
				self.nodes[i].x = new_nodes[i].x
				self.nodes[i].y = new_nodes[i].y


	# - TT to PS conversion --------------------------------
	def to_cubic_contour(self):
		'''Convert all TT quadratic segments to PS cubic beziers.
		Returns a NEW Contour — does not modify the original.

		Simple quadratic segments (on, off, on) are elevated via
		exact degree elevation. Complex TT runs (multiple off-curves)
		are first expanded into simple quadratics via implicit on-curve
		midpoints, then each is elevated to cubic.

		Pure cubic and line segments pass through unchanged.

		Returns:
			Contour: New contour with all-cubic geometry.
		'''
		new_nodes = []

		for node_seg in self.node_segments:
			num = len(node_seg)

			if num == 2:
				# Line: copy start node
				p0 = node_seg[0]
				new_nodes.append(Node(p0.x, p0.y, type=node_types['on'], smooth=p0.smooth))

			elif num == 4 and node_seg[1].type == node_types['curve']:
				# Cubic: copy on + both BCPs
				p0 = node_seg[0]
				new_nodes.append(Node(p0.x, p0.y, type=node_types['on'], smooth=p0.smooth))
				new_nodes.append(Node(node_seg[1].x, node_seg[1].y, type=node_types['curve'], smooth=node_seg[1].smooth))
				new_nodes.append(Node(node_seg[2].x, node_seg[2].y, type=node_types['curve'], smooth=node_seg[2].smooth))

			elif num >= 3:
				# TT quadratic (simple or complex) — expand and elevate
				points = [n.point for n in node_seg]
				off_points = points[1:-1]
				p_start = points[0]
				is_first = True

				for i in range(len(off_points)):
					q = off_points[i]

					if i < len(off_points) - 1:
						q_next = off_points[i + 1]
						p_end = Point((q.x + q_next.x) * 0.5, (q.y + q_next.y) * 0.5)
					else:
						p_end = points[-1]

					# Degree elevation: Q0->Q1->Q2 becomes C0->C1->C2->C3
					c1 = Point(
						(p_start.x + 2. * q.x) / 3.,
						(p_start.y + 2. * q.y) / 3.
					)
					c2 = Point(
						(2. * q.x + p_end.x) / 3.,
						(2. * q.y + p_end.y) / 3.
					)

					if is_first:
						# Emit on-curve from original node
						src = node_seg[0]
						new_nodes.append(Node(src.x, src.y, type=node_types['on'], smooth=src.smooth))
						is_first = False
					else:
						# Implicit on-curve from expansion
						new_nodes.append(Node(p_start.x, p_start.y, type=node_types['on'], smooth=True))

					new_nodes.append(Node(c1.x, c1.y, type=node_types['curve']))
					new_nodes.append(Node(c2.x, c2.y, type=node_types['curve']))

					p_start = p_end

		return Contour(new_nodes, closed=self.closed, proxy=False)

	def to_quadratic_contour(self, max_err=1.0, all_quadratic=True):
		'''Convert all cubic segments to TT quadratic splines.
		Returns a NEW Contour — does not modify the original.

		Uses fontTools.cu2qu for the lossy cubic-to-quadratic approximation.
		Line segments pass through unchanged. Existing quadratic segments
		are kept as-is.

		The returned contour uses TT convention with implied on-curve
		points between consecutive off-curves.

		Args:
			max_err (float): Maximum approximation error in font units.
				Recommended: UPEM / 1000 (i.e. 1.0 for a 1000 UPM font).
			all_quadratic (bool): If True (default), all cubics become
				quadratic splines. If False, cubics that are already
				close enough to a quadratic are kept as single quadratics,
				otherwise kept as cubics.

		Returns:
			Contour: New contour with TT quadratic geometry.

		Raises:
			ImportError: If fontTools is not installed.
		'''
		try:
			from fontTools.cu2qu import curve_to_quadratic
		except ImportError:
			raise ImportError(
				'to_quadratic_contour() requires fontTools. '
				'Install it with: pip install fonttools'
			)

		new_nodes = []

		for node_seg in self.node_segments:
			num = len(node_seg)

			if num == 2:
				# Line: copy start node
				p0 = node_seg[0]
				new_nodes.append(Node(p0.x, p0.y, type=node_types['on'], smooth=p0.smooth))

			elif num == 4 and node_seg[1].type == node_types['curve']:
				# Cubic: convert via cu2qu
				cubic = [(n.x, n.y) for n in node_seg]
				result = curve_to_quadratic(cubic, max_err, all_quadratic=all_quadratic)

				if result is None:
					# cu2qu couldn't fit — keep as cubic
					p0 = node_seg[0]
					new_nodes.append(Node(p0.x, p0.y, type=node_types['on'], smooth=p0.smooth))
					new_nodes.append(Node(node_seg[1].x, node_seg[1].y, type=node_types['curve'], smooth=node_seg[1].smooth))
					new_nodes.append(Node(node_seg[2].x, node_seg[2].y, type=node_types['curve'], smooth=node_seg[2].smooth))

				elif len(result) == 3:
					# Single quadratic: on, off, (next on implicit)
					new_nodes.append(Node(result[0][0], result[0][1], type=node_types['on'], smooth=node_seg[0].smooth))
					new_nodes.append(Node(result[1][0], result[1][1], type=node_types['off']))

				else:
					# TT spline with implied on-curves: first point is on,
					# all middle points are off (on-curves are implied at midpoints)
					new_nodes.append(Node(result[0][0], result[0][1], type=node_types['on'], smooth=node_seg[0].smooth))

					for pt in result[1:-1]:
						new_nodes.append(Node(pt[0], pt[1], type=node_types['off']))

			else:
				# Already quadratic (simple or complex) — keep as-is
				p0 = node_seg[0]
				new_nodes.append(Node(p0.x, p0.y, type=node_types['on'], smooth=p0.smooth))

				for n in node_seg[1:-1]:
					new_nodes.append(Node(n.x, n.y, type=node_types['off'], smooth=n.smooth))

		return Contour(new_nodes, closed=self.closed, proxy=False)

	# - Directional contour interface ----------------------------
	# Adobe-style representation: each on-curve node owns its
	# outgoing and incoming off-curve positions expressed as a
	# direction vector (angle + magnitude) rather than absolute
	# coordinates. This makes angular interpolation, stem-aware
	# scaling and smooth-node enforcement much more natural.

	def to_directional(self):
		'''Export contour geometry as a list of DirectionalNode entries,
		one per on-curve node.

		Each entry stores position plus outgoing and incoming handle vectors
		expressed as (angle_radians, magnitude) relative to the node.
		Line segments are represented with magnitude 0.0 and the angle
		toward the adjacent on-curve node, so the tangent information is
		never lost even for straight sides.

		This representation is useful for:
		  - Angular interpolation between masters
		  - Stem-aware scaling (magnitude encodes handle length)
		  - Smooth-node enforcement via angle arithmetic
		  - Round-trip reconstruction via from_directional()

		Returns:
			list[DirectionalNode]
		'''
		self._assert_cubic_only('to_directional')

		result = []

		for node_seg in self.node_segments:
			# node_seg is [on, ...off..., on] but get_segments stops at
			# the DESTINATION on-curve, so node_seg[0] is the source.
			p0 = node_seg[0]

			# -- Outgoing handle (from p0 toward next off-curve or next on-curve)
			if len(node_seg) == 4:
				# Cubic: p0, bcp_out, bcp_in, p1
				bcp_out = node_seg[1]
				dx = bcp_out.x - p0.x
				dy = bcp_out.y - p0.y
				a_out = math.atan2(dy, dx)
				m_out = math.hypot(dx, dy)
			elif len(node_seg) == 3:
				# Quadratic: p0, qcp, p1 — single shared off-curve
				qcp = node_seg[1]
				dx = qcp.x - p0.x
				dy = qcp.y - p0.y
				a_out = math.atan2(dy, dx)
				m_out = math.hypot(dx, dy)
			else:
				# Line: p0, p1 — encode tangent direction, zero magnitude
				p1 = node_seg[-1]
				a_out = math.atan2(p1.y - p0.y, p1.x - p0.x)
				m_out = 0.

			# -- Incoming handle (from p0 toward its own prev off-curve)
			# The incoming BCP of this node is the last off-curve in the
			# PREVIOUS segment, i.e. p0.prev when it is off-curve.
			prv = p0.prev

			if prv is not None and not prv.is_on:
				dx = prv.x - p0.x
				dy = prv.y - p0.y
				a_in = math.atan2(dy, dx)
				m_in = math.hypot(dx, dy)
			else:
				# Line arrival — encode reverse tangent, zero magnitude
				prev_on = p0.prev_on
				if prev_on is not None:
					a_in = math.atan2(p0.y - prev_on.y, p0.x - prev_on.x) + math.pi
				else:
					a_in = 0.
				m_in = 0.

			result.append(DirectionalNode(
				x=p0.x, y=p0.y,
				angle_out=a_out, mag_out=m_out,
				angle_in=a_in,   mag_in=m_in,
				smooth=p0.smooth,
			))

		return result

	@classmethod
	def from_directional(cls, data, closed=True):
		'''Reconstruct a Contour from a list of DirectionalNode entries.

		Inverse of to_directional(). Accepts the list returned by that
		method or any compatible sequence of DirectionalNode namedtuples.

		Segment type is inferred from magnitudes:
		  - Both sides have mag > 0  →  cubic bezier
		  - Either side has mag == 0 →  line on that side
		  - Mixed (one mag, one line) → degenerate BCP placed at on-curve

		Args:
			data  : list[DirectionalNode]
			closed: bool (default True)

		Returns:
			Contour
		'''
		nodes = []
		n = len(data)

		for i in range(n):
			curr = data[i]
			nxt  = data[(i + 1) % n]

			# On-curve node
			nodes.append(Node(curr.x, curr.y, type=node_types['on'], smooth=curr.smooth))

			# BCPs between curr and nxt
			# Outgoing BCP: lives at (curr.x + m*cos(a), curr.y + m*sin(a))
			# Incoming BCP: lives at (nxt.x  + m*cos(a), nxt.y  + m*sin(a))
			has_out = curr.mag_out > 0.
			has_in  = nxt.mag_in  > 0.

			if has_out or has_in:
				# Build outgoing BCP — use degenerate (on-curve position) if missing
				if has_out:
					bx = curr.x + curr.mag_out * math.cos(curr.angle_out)
					by = curr.y + curr.mag_out * math.sin(curr.angle_out)
				else:
					bx, by = curr.x, curr.y  # degenerate

				nodes.append(Node(bx, by, type=node_types['curve']))

				# Build incoming BCP — use degenerate if missing
				if has_in:
					bx = nxt.x + nxt.mag_in * math.cos(nxt.angle_in)
					by = nxt.y + nxt.mag_in * math.sin(nxt.angle_in)
				else:
					bx, by = nxt.x, nxt.y  # degenerate

				nodes.append(Node(bx, by, type=node_types['curve']))

		return cls(nodes, closed=closed)


if __name__ == '__main__':
	from pprint import pprint
	section = lambda s: '\n+{0}\n+ {1}\n+{0}'.format('-'*30, s)

	# - Test Sources
	src_frame = [	Node(200.0, 280.0, type='on'),
					Node(760.0, 280.0, type='on'),
					Node(804.0, 280.0, type='curve'),
					Node(840.0, 316.0, type='curve'),
					Node(840.0, 360.0, type='on'),
					Node(840.0, 600.0, type='on'),
					Node(840.0, 644.0, type='curve'),
					Node(804.0, 680.0, type='curve'),
					Node(760.0, 680.0, type='on', selected=True),
					Node(200.0, 680.0, type='on'),
					Node(156.0, 680.0, type='curve'),
					Node(120.0, 644.0, type='curve'),
					Node(120.0, 600.0, type='on'),
					Node(120.0, 360.0, type='on'),
					Node(120.0, 316.0, type='curve'),
					Node(156.0, 280.0, type='curve')]

	src_square = [	Node(200.0, 280.0, type='on'),
					Node(280.0, 280.0, type='on', selected=True),
					Node(280.0, 200.0, type='on'),
					Node(200.0, 200.0, type='on')]

	src_circle = [	Node(161.0, 567.0, type='on'),
					Node(161.0, 435.0, type='curve'),
					Node(268.0, 328.0, type='curve'),
					Node(400.0, 328.0, type='on', selected=True),
					Node(531.0, 328.0, type='curve'),
					Node(638.0, 435.0, type='curve'),
					Node(638.0, 567.0, type='on'),
					Node(638.0, 698.0, type='curve'),
					Node(531.0, 805.0, type='curve'),
					Node(400.0, 805.0, type='on'),
					Node(268.0, 805.0, type='curve'),
					Node(161.0, 698.0, type='curve')]

	# - Tests
	frame = Contour(src_frame, closed=True)
	square = Contour(src_square, closed=True)
	circle = Contour(src_circle, closed=True)
	print(section('Contour'))
	pprint(frame)
	
	# - rounded_frame segments
	print(section('Segments Nodes'))
	pprint(frame.node_segments)

	print(section('Object Segments'))
	pprint(frame.segments)

	print(section('Truth rounded_frames'))
	print(frame[0] == frame.node_segments[0][0] == frame.segments[0].p0)

	'''
	print(section('Value assignment'))
	tl = frame.segments[0]
	tl.p0.x = 999.999999999
	print(tl, c[0])

	print(section('Change assignment'))
	pprint(c)
	c[0].point -= 900

	print(section('Next and previous on curve finder'))
	print(c[1],c[1].next_on.prev_on)
	'''

	print(section('Bounds'))
	print(frame.bounds)

	print(section('Node operations'))
	print(frame.selected_nodes[0].clockwise)
	print(frame.selected_nodes[0].segment)

	'''
	print(section('Node operations'))
	print(c.selected_nodes[0].triad)
	c.selected_nodes[0].smart_shift(10,10)
	print(c.selected_nodes[0].triad)
	'''
	'''
	print(section('Corner Mitre'))
	pprint(c.nodes)
	print(c.selected_nodes[0].corner_mitre(10))
	pprint(c.nodes)

	print(section('Corner Round'))
	pprint(square.nodes)
	ss = square.selected_nodes[0].corner_round(10)
	pprint(square.nodes)
	'''
	'''
	print(section('Insert After'))
	#pprint(circle.nodes)
	print(circle[0].next)

	print(section('Contour winding'))
	print(frame)
	print(frame.clockwise)
	frame.reverse()
	print(frame.clockwise)
	print(frame)

	hobby_test = HobbySpline([(0,320), (320,640), (640,320), (320,0)])
	hobby_test.tension = 1.1
	print(hobby_test.knots)
	print(hobby_test.nodes)
	'''
	print(section('Serialization'))
	print(frame.to_XML())