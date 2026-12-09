# MODULE: TypeRig / Core / Cubic Bezier (Object)
# -----------------------------------------------------------
# (C) Vassil Kateliev, 2016-2024 	(http://www.kateliev.com)
# (C) Karandash Type Foundry 		(http://www.karandash.eu)
#------------------------------------------------------------
# www.typerig.com
# SPDX-License-Identifier: AGPL-3.0-only

# No warranties. By using this you agree
# that you use it at your own risk!

# - Dependencies ------------------------
import math
from typerig.core.func.math import linInterp as lerp
from typerig.core.func.math import ratfrac
from typerig.core.func.utils import isMultiInstance
from typerig.core.objects.atom import PointsArithmetic
from typerig.core.objects.transform import Transform
from typerig.core.objects.point import Point
from typerig.core.objects.line import Line

# - Init -------------------------------
__version__ = '0.34.0'

# - Classes -----------------------------
class CubicBezier(PointsArithmetic):
	def __init__(self, *argv):
		if len(argv) == 1:
			if isinstance(argv[0], self.__class__): # Clone (deep copy — do not share Points)
				self.p0, self.p1, self.p2, self.p3 = [Point(p) for p in argv[0].points]

			elif isMultiInstance(argv[0], Point): # List/tuple of Points (operator results)
				self.p0, self.p1, self.p2, self.p3 = [Point(p) for p in argv[0]]

			elif isMultiInstance(argv[0], (tuple, list)):
				self.p0, self.p1, self.p2, self.p3 = [Point(item) for item in argv[0]]

		if len(argv) == 4:
			if isMultiInstance(argv, Point):
				self.p0, self.p1, self.p2, self.p3 = argv

			if isMultiInstance(argv, (tuple, list)):
				self.p0, self.p1, self.p2, self.p3 = [Point(item) for item in argv]

		if len(argv) == 8:
			if isMultiInstance(argv, (float, int)):
				# Interleaved scalars: x0, y0, x1, y1, x2, y2, x3, y3
				self.p0, self.p1, self.p2, self.p3 = [Point(argv[i], argv[i+1]) for i in range(0, 8, 2)]

		self.transform = Transform()

	def __and__(self, other):
		return self.intersect_line(other)

	def __len__(self):
		return len(self.tuple)

	def __repr__(self):
		return '<{}: {},{},{},{}>'.format(self.__class__.__name__, self.p0.tuple, self.p1.tuple, self.p2.tuple, self.p3.tuple)

	# -- Properties
	@property
	def tuple(self):
		return (self.p0.tuple, self.p1.tuple, self.p2.tuple, self.p3.tuple)

	@property
	def points(self):
		return [self.p0, self.p1, self.p2, self.p3]	
	
	@property
	def line(self):
		return Line(self.p0, self.p3)

	def asList(self):
		return list(self.points)

	def __eq__(self, other):
		if not isinstance(other, CubicBezier):
			return False
		return (self.p0 == other.p0 and 
				self.p1 == other.p1 and 
				self.p2 == other.p2 and 
				self.p3 == other.p3)

	def __ne__(self, other):
		return not self.__eq__(other)

	def __hash__(self):
		return hash((self.p0.tuple, self.p1.tuple, self.p2.tuple, self.p3.tuple))

	@property
	def x(self):
		return min(self.p0.x, self.p1.x, self.p2.x, self.p3.x)

	@property
	def y(self):
		return min(self.p0.y, self.p1.y, self.p2.y, self.p3.y)

	@property
	def x_max(self):
		return max(self.p0.x, self.p1.x, self.p2.x, self.p3.x)

	@property
	def y_max(self):
		return max(self.p0.y, self.p1.y, self.p2.y, self.p3.y)

	@property
	def width(self):
		return abs(self.x_max - self.x)

	@property
	def height(self):
		return abs(self.y_max - self.y)

	def flatten(self, tolerance=0.5):
		'''Flatten cubic bezier into list of Line segments using adaptive subdivision.
		
		Args:
			tolerance: Maximum deviation allowed from curve (user units)
		
		Returns:
			list[Line]: Sequence of line segments approximating the curve
		'''
		def _de_casteljau(p0, p1, p2, p3, t):
			q0 = Point((p0.x + (p1.x - p0.x) * t), (p0.y + (p1.y - p0.y) * t))
			q1 = Point((p1.x + (p2.x - p1.x) * t), (p1.y + (p2.y - p1.y) * t))
			q2 = Point((p2.x + (p3.x - p2.x) * t), (p2.y + (p3.y - p2.y) * t))
			
			r0 = Point((q0.x + (q1.x - q0.x) * t), (q0.y + (q1.y - q0.y) * t))
			r1 = Point((q1.x + (q2.x - q1.x) * t), (q1.y + (q2.y - q1.y) * t))
			
			s0 = Point((r0.x + (r1.x - r0.x) * t), (r0.y + (r1.y - r0.y) * t))
			
			return (
				(p0, q0, r0, s0),
				(s0, r1, q2, p3)
			)

		def _flatten_recursive(cp0, cp1, cp2, cp3):
			if self._is_flat(cp0, cp1, cp2, cp3, tolerance):
				return [Line((cp0.x, cp0.y), (cp3.x, cp3.y))]
			
			left_ctrl, right_ctrl = _de_casteljau(cp0, cp1, cp2, cp3, 0.5)
			return (_flatten_recursive(*left_ctrl) + 
					_flatten_recursive(*right_ctrl))

		return _flatten_recursive(self.p0, self.p1, self.p2, self.p3)

	def _is_flat(self, p0, p1, p2, p3, tol):
		'''Check if segment is flat enough to approximate as line using bounding box method.'''
		cross_x = (p0.x - 3*p1.x + 3*p2.x - p3.x) / 6.0
		cross_y = (p0.y - 3*p1.y + 3*p2.y - p3.y) / 6.0
		
		dist_to_chord = max(abs(cross_x), abs(cross_y))
		
		return dist_to_chord <= tol

	def interpolate(self, other, t):
		'''Linear interpolation between two CubicBezier curves at each control point.
		
		Args:
			other: Another CubicBezier to interpolate with
			t: Interpolation factor (0.0 = self, 1.0 = other)
		
		Returns:
			CubicBezier: Blended curve
		'''
		if not isinstance(other, CubicBezier):
			raise TypeError("Can only interpolate between CubicBezier objects")
		
		return CubicBezier(
			self.p0 * (1 - t) + other.p0 * t,
			self.p1 * (1 - t) + other.p1 * t,
			self.p2 * (1 - t) + other.p2 * t,
			self.p3 * (1 - t) + other.p3 * t
		)

	def point_on_curve(self, point, tolerance=1e-6):
		'''Check if a point lies on the curve within tolerance.
		
		Args:
			point: Point to test
			tolerance: Maximum distance to be considered "on" curve
		
		Returns:
			bool: True if point is on curve
		'''
		if isinstance(point, CubicBezier):
			dist = min(self.p0.diff_to(point.p0), self.p3.diff_to(point.p3))
		else:
			dist = self.project_point(point)[1]
		
		return dist <= tolerance

	def closest_point_on_curve(self, point):
		'''Find the closest point on the curve to an external point.
		
		Args:
			point: External Point object
		
		Returns:
			tuple: (closest_Point, t_parameter, distance)
		'''
		t, dist = self.project_point(point)
		closest = self.solve_point(t)
		return closest, t, dist

	def is_convex(self):
		'''Check if the bezier segment has no inflection points.
		
		Returns:
			bool: True if curve is convex (no sign change in cross product)
		'''
		extremes = self.solve_extremes()
		return len(extremes) <= 1

	def get_inflection_points(self):
		'''Find inflection points where curvature changes sign (closed form).

		Curvature sign flips where cross(B'(t), B''(t)) == 0. With the power-basis
		coefficients a, b, c (B(t) = a*t^3 + b*t^2 + c*t + d) this expands to the
		quadratic  -3(a x b) t^2 + 3(c x a) t + (c x b) = 0,  where (u x v) is the
		2D scalar cross product.

		Returns:
			list[tuple]: List of (Point, t) tuples for inflection points, 0 < t < 1
		'''
		a, b, c, _d = self.find_coeffs()

		cross = lambda u, v: u.x * v.y - u.y * v.x

		qa = -3. * cross(a, b)
		qb = 3. * cross(c, a)
		qc = cross(c, b)

		roots = []

		if abs(qa) < 1e-12:
			if abs(qb) > 1e-12:
				roots.append(-qc / qb)
		else:
			disc = qb * qb - 4. * qa * qc

			if disc >= 0:
				sqrt_disc = math.sqrt(disc)
				roots.append((-qb + sqrt_disc) / (2. * qa))
				roots.append((-qb - sqrt_disc) / (2. * qa))

		return [(self.solve_point(t), t) for t in roots if 0. < t < 1.]
	
	# -- Modifiers
	def align_to(self, other_line):
		tx = other_line.p0.x
		ty = other_line.p0.y
		angle = -other_line.angler
		result = []

		for p in self.points:
			x = (p.x - tx)*math.cos(angle) - (p.y - ty)*math.sin(angle)
			y = (p.x - tx)*math.sin(angle) + (p.y - ty)*math.cos(angle)
			result.append((x,y))

		return self.__class__(result)

	def doSwap(self):
		return self.__class__(self.p3.tuple, self.p2.tuple, self.p1.tuple, self.p0.tuple)

	def doTransform(self, transform=None):
		if transform is None: transform = self.transform
		self.p0.doTransform(transform)
		self.p1.doTransform(transform)
		self.p2.doTransform(transform)
		self.p3.doTransform(transform)
		
	# -- Solvers
	def find_coeffs(self):
		a = -self.p0 + 3. * self.p1 - 3. * self.p2 + self.p3
		b = 3. * self.p0 - 6. * self.p1 + 3. * self.p2
		c = -3. * self.p0 + 3. * self.p1
		d = self.p0

		return (a, b, c, d)

	def find_roots(self):
		'''Find roots of cubic bezier.
		Adapted from bezier.js library by Pomax : https://github.com/Pomax/bezierjs
		'''
		
		# - Helpers
		def crt(v):
			# A real-cuberoots-only helper function
			if v < 0: 
				return -math.pow(-v, 1./3.)
			return math.pow(v, 1./3.)

		def root_dim(a, b, c, d):
			# Finds roots in one dimension of d*t^3 + a*t^2 + b*t + c = 0
			# (d is the cubic coefficient, Pomax convention).
			if abs(d) < 1e-12:
				# Degrade gracefully: quadratic a*t^2 + b*t + c = 0
				if abs(a) < 1e-12:
					# Linear b*t + c = 0
					if abs(b) < 1e-12:
						return []

					t = -c / b
					return [t] if 0 <= t <= 1. else []

				disc = b*b - 4.*a*c

				if disc < 0:
					return []

				sqrt_disc = math.sqrt(disc)
				t1 = (-b + sqrt_disc) / (2.*a)
				t2 = (-b - sqrt_disc) / (2.*a)
				return [t for t in (t1, t2) if 0 <= t <= 1.]

			a /= d
			b /= d
			c /= d

			p = (3.*b - a*a)/3.
			p3 = p/3.
			q = (2.*a*a*a - 9.*a*b + 27.*c) / 27.
			q2 = q/2.
			discriminant = q2*q2 + p3*p3*p3

			if discriminant < 0:
				mp3 = -p/3.
				mp33 = mp3*mp3*mp3
				r = math.sqrt(mp33)
				t = -q/(2*r)
				
				if t < -1:
					cosphi = -1
				elif t > 1:
					cosphi = 1
				else:
					cosphi = t

				phi = math.acos(cosphi)
				crtr = crt(r)
				
				t1 = 2.*crtr
				x1 = t1*math.cos(phi/3.) - a/3.
				x2 = t1*math.cos((phi + tau)/3.) - a/3.
				x3 = t1*math.cos((phi + 2.*tau)/3.) - a/3.
				
				return [x for x in [x1, x2, x3] if 0 <= x <= 1.]

			elif discriminant == 0:
				u1 = crt(-q2) if q2 < 0 else -crt(q2)
				x1 = 2.*u1 - a/3.
				x2 = -u1 - a/3.
				
				return [x for x in [x1, x2] if 0 <= x <= 1.]

			else:
				sd = math.sqrt(discriminant)
				u1 = crt(-q2 + sd)
				v1 = crt(q2 + sd)
				res = u1 - v1 - a/3
				
				return [res] if 0 <= res <= 1. else []

		# - Init
		pi = math.pi
		tau = 2 * pi
		
		# find_coeffs returns (cubic, quad, lin, const); root_dim takes the cubic
		# coefficient LAST (Pomax convention), hence the shifted unpack below.
		# Degenerate dimensions (vanishing cubic coefficient) are handled
		# per-dimension inside root_dim via the quadratic/linear fallback.
		d, a, b, c = self.find_coeffs()

		# - Calculate
		return root_dim(a.x, b.x, c.x, d.x), root_dim(a.y, b.y, c.y, d.y)
		
	def intersect_line(self, other_line):
		'''Find Curve and line intersection
		Adapted from bezier.js library by Pomax : https://github.com/Pomax/bezierjs
		'''
		aligned_bezier = self.align_to(other_line)
		intersect_times_x, intersect_times_y = aligned_bezier.find_roots()
		intersect_points_x = [self.solve_point(t) for t in intersect_times_x]
		intersect_points_y = [self.solve_point(t) for t in intersect_times_y]
		intersect_points_x = [p for p in intersect_points_x if other_line.hasPoint(p)]
		intersect_points_y = [p for p in intersect_points_y if other_line.hasPoint(p)]
		
		return (intersect_times_x, intersect_times_y), (intersect_points_x, intersect_points_y)

	def intersect_line_on_segment(self, other_line):
		'''Intersection times of this curve with a line SEGMENT.

		Unlike intersect_line (which returns raw x- and y-root lists, including
		spurious roots that do not lie on the finite segment), this returns a
		single sorted list of curve times t in [0,1] whose point actually lies
		on other_line's segment (tested via hasPoint), de-duplicated. This is
		what most callers of a curve-vs-segment test actually want.
		'''
		(times_x, times_y), _ = self.intersect_line(other_line)
		result = []

		for t in list(times_x) + list(times_y):
			if not (0. <= t <= 1.):
				continue
			if other_line.hasPoint(self.solve_point(t)):
				if not any(abs(t - u) < 1e-6 for u in result):
					result.append(t)

		return sorted(result)

	def intersect_curve(self, other, tolerance=0.1):
		'''Find intersections with another CubicBezier.

		Bezier clipping via algo.intersect — see curve_curve_intersections()
		for precision/coincident-curve caveats.

		Args:
			other (CubicBezier): curve to intersect with
			tolerance (float): spatial precision of reported points

		Returns:
			(t_pairs, points): list of (t_self, t_other) and list of Point —
			mirrors intersect_line's (times, points) shape.
		'''
		from typerig.core.algo.intersect import curve_curve_intersections

		hits = curve_curve_intersections(self.tuple, other.tuple, tolerance)
		t_pairs = [(t1, t2) for t1, t2, _pt in hits]
		points = [Point(pt) for _t1, _t2, pt in hits]

		return t_pairs, points

	def intersect_curve_extended(self, other, limit=4.):
		'''Intersections with another CubicBezier WITHOUT clamping t to [0,1].

		intersect_curve() reports only crossings inside both segments. This one
		solves on the analytic continuation of both curves, so it also finds the
		point where two arcs would have met had the corner between them not been
		rounded away - see corner_rebuild().

		Args:
			other (CubicBezier): curve to intersect with
			limit (float): reject parameters outside [-limit, 1 + limit]

		Returns:
			(t_pairs, points): list of (t_self, t_other) and list of Point.
			Mirrors intersect_curve()'s shape; t may fall outside [0,1].
		'''
		from typerig.core.algo.intersect import curve_curve_intersections_extended

		hits = curve_curve_intersections_extended(self.tuple, other.tuple, limit=limit)
		t_pairs = [(t1, t2) for t1, t2, _pt in hits]
		points = [Point(pt) for _t1, _t2, pt in hits]

		return t_pairs, points

	def solve_point(self, time):
		'''Find point on cubic bezier at given time '''
		rtime = 1 - time
		pt = (rtime**3)*self.p0 + 3*(rtime**2)*time*self.p1 + 3*rtime*(time**2)*self.p2 + (time**3)*self.p3
		return pt

	@staticmethod
	def _nr_roots_unclamped(p0v, p1v, p2v, p3v, target):
		'''Newton-Raphson: find all real t where the 1D bezier component equals target.
		Unclamped — returns t outside [0,1] for extrapolation beyond segment endpoints.
		'''
		a =  -p0v + 3.*p1v - 3.*p2v + p3v
		b =  3.*p0v - 6.*p1v + 3.*p2v
		c = -3.*p0v + 3.*p1v
		d =  p0v - target
		results = []
		for t0 in (-0.5, 0.0, 0.25, 0.5, 0.75, 1.0, 1.5):
			t = float(t0)
			for _ in range(100):
				ft  = a*t**3 + b*t**2 + c*t + d
				ftp = 3.*a*t**2 + 2.*b*t + c
				if abs(ftp) < 1e-14:
					break
				dt = ft / ftp
				t -= dt
				if abs(dt) < 1e-9:
					if abs(a*t**3 + b*t**2 + c*t + d) < 1e-3:
						results.append(t)
					break
		unique = []
		for t in results:
			if not any(abs(t - u) < 1e-4 for u in unique):
				unique.append(t)
		return unique

	def find_t_for_y(self, target_y):
		'''All real t where B_y(t) == target_y. Includes extrapolation (t outside [0,1]).'''
		return self._nr_roots_unclamped(self.p0.y, self.p1.y, self.p2.y, self.p3.y, target_y)

	def find_t_for_x(self, target_x):
		'''All real t where B_x(t) == target_x. Includes extrapolation (t outside [0,1]).'''
		return self._nr_roots_unclamped(self.p0.x, self.p1.x, self.p2.x, self.p3.x, target_x)

	def solve_derivative_at_time(self, time):
		'''Returns point of on-curve point at given time and vector of 1st and 2nd derivative.'''
		a, b, c, d = self.find_coeffs()

		pt = a * time**3 + b * time**2 + c * time + d
		d1 = 3. * a * time**2 + 2. * b * time + c
		d2 = 6. * a * time + 2.* b
		
		return pt, d1, d2

	def solve_normal_at_time(self, time):
		'''Returns point that is the unit vector of normal at given time.

		Robust at endpoints with retracted handles: when the 1st derivative
		vanishes (|B'(t)| ~ 0) the tangent is undefined, so we fall back to the
		chord direction (p3 - p0). If that is also degenerate a zero Point is
		returned rather than raising ZeroDivisionError / producing NaN.
		'''
		_d, d1, _d2 = self.solve_derivative_at_time(time)
		q = math.sqrt(d1.x*d1.x + d1.y*d1.y)

		if q < 1e-12:
			dx, dy = self.p3.x - self.p0.x, self.p3.y - self.p0.y
			q = math.sqrt(dx*dx + dy*dy)
			if q < 1e-12:
				return Point(0., 0.)
			return Point(-dy/q, dx/q)

		return Point(-d1.y/q, d1.x/q)

	def solve_tangent_at_time(self, time):
		'''Returns point that is the unit vector of tangent at given time.'''
		_d, d1, _d2 = self.solve_derivative_at_time(time)
		return d1.unit

	def solve_curvature(self, time):
		'''Find Curvature of on-curve point at given time'''
		pt, d1, d2 = self.solve_derivative_at_time(time)
		denom = (d1.x**2 + d1.y**2)**1.5
		if abs(denom) < 1e-14:
			return 0.0
		return (d1.x * d2.y - d1.y * d2.x) / denom

	def solve_slice(self, time):
		'''Returns two segments representing cubic bezier sliced at given time. 
		Output: list [(Start), (Start_BCP_out), (Slice_BCP_in), (Slice), (Slice_BCP_out), (End_BCP_in), (End)] of tuples (x,y)
		'''
		x1, y1 = self.p0.x, self.p0.y
		x2, y2 = self.p1.x, self.p1.y
		x3, y3 = self.p2.x, self.p2.y
		x4, y4 = self.p3.x, self.p3.y

		x12 = (x2 - x1)*time + x1
		y12 = (y2 - y1)*time + y1

		x23 = (x3 - x2)*time + x2
		y23 = (y3 - y2)*time + y2

		x34 = (x4 - x3)*time + x3
		y34 = (y4 - y3)*time + y3

		x123 = (x23 - x12)*time + x12
		y123 = (y23 - y12)*time + y12

		x234 = (x34 - x23)*time + x23
		y234 = (y34 - y23)*time + y23

		x1234 = (x234 - x123)*time + x123
		y1234 = (y234 - y123)*time + y123

		slices = (self.__class__((x1,y1), (x12,y12), (x123,y123), (x1234,y1234)), 
				  self.__class__((x1234,y1234), (x234,y234), (x34,y34), (x4,y4)))
		
		return slices

	def solve_distance_start(self, distance, timeStep = .01):
		'''Returns time at which the given distance to beginning of bezier is met.
		Probing is executed withing timeStep in range from 0 to 1. The finer the step the preciser the results.
		NOTE: measures CHORD distance (straight line from the endpoint), NOT arc length.
		'''
		measure = 0
		time = 0

		while measure < distance and time < 1.:
			cNode = self.solve_point(time)
			measure = math.hypot(-self.p0.x + cNode.x, -self.p0.y + cNode.y)
			time += timeStep

		return min(1., max(0., time))

	def solve_distance_end(self, distance, timeStep = .01 ):
		'''Returns time at which the given distance to end of bezier is met.
		Probing is executed withing timeStep in range from 0 to 1. The finer the step the preciser the results.
		NOTE: measures CHORD distance (straight line from the endpoint), NOT arc length.
		'''
		measure = 0
		time = 1

		while measure < distance and time > 0:
			cNode = self.solve_point(time)
			measure = math.hypot(-self.p3.x + cNode.x, -self.p3.y + cNode.y)
			time -= timeStep

		return min(1., max(0., time))

	def solve_slice_distance(self, distance, from_start=True, timeStep = .001):
		'''Slices bezier at time which the given distance is met. 
		Output: list [(Start), (Start_BCP_out), (Slice_BCP_in), (Slice), (Slice_BCP_out), (End_BCP_in), (End)] of tuples (x,y)
		'''
		slice_time = self.solve_distance_start(distance, timeStep) if from_start else self.solve_distance_end(distance, timeStep)
		return self.solve_slice(slice_time)

	def solve_extremes(self):
		'''Finds curve extremes and returns [(extreme_01_x, extreme_01_y, extreme_01_t)...(extreme_n_x, extreme_n_y, extreme_n_t)]'''

		tvalues, points = [], []
		x0, y0 = self.p0.x, self.p0.y
		x1, y1 = self.p1.x, self.p1.y
		x2, y2 = self.p2.x, self.p2.y
		x3, y3 = self.p3.x, self.p3.y

		for i in range(0,2):
			if i == 0:
				b = float(6 * x0 - 12 * x1 + 6 * x2)
				a = float(-3 * x0 + 9 * x1 - 9 * x2 + 3 * x3)
				c = float(3 * x1 - 3 * x0)

			else:
				b = float(6 * y0 - 12 * y1 + 6 * y2)
				a = float(-3 * y0 + 9 * y1 - 9 * y2 + 3 * y3)
				c = float(3 * y1 - 3 * y0)

			if abs(a) < 1e-12:        # Numerical robustness
				if abs(b) < 1e-12:    # Numerical robustness
					continue

				t = -c / b

				if 0 < t and t < 1:
					tvalues.append(t)

				continue

			b2ac = float(b * b - 4 * c * a)

			if b2ac < 0:
				continue
			else:
				sqrtb2ac = math.sqrt(b2ac)

			t1 = (-b + sqrtb2ac) / (2 * a)
			if 0 < t1 and t1 < 1:
				tvalues.append(t1)

			t2 = (-b - sqrtb2ac) / (2 * a)
			if 0 < t2 and t2 < 1:
				tvalues.append(t2)

		for j in range(0,len(tvalues)):
			t = tvalues[j]
			mt = 1 - t
			x = (mt * mt * mt * x0) + (3 * mt * mt * t * x1) + (3 * mt * t * t * x2) + (t * t * t * x3)
			y = (mt * mt * mt * y0) + (3 * mt * mt * t * y1) + (3 * mt * t * t * y2) + (t * t * t * y3)

			points.append((Point(x, y), t))

		return points

	def solve_parallel(self, vector, fullOutput=False):
		'''Finds the t value along a cubic Bezier where the tangent (1st derivative)
		is parallel with the direction vector.
		vector: a pair of values representing the direction of interest (magnitude and sign are ignored).
		returns 0.0 <= t <= 1.0 or None (None also when the tangent direction occurs at two distinct t)

		The tangent B'(t) is parallel to V when their 2D cross product vanishes:
		    cross(B'(t), V) = B'x(t)*Vy - B'y(t)*Vx = 0
		With B'(t) = a*t^2 + b*t + c per dimension (a,b,c for X; g,h,i for Y) this
		is the quadratic  (a*Vy - g*Vx)*t^2 + (b*Vy - h*Vx)*t + (c*Vy - i*Vx) = 0.
		Same construction as QuadraticBezier.solve_parallel(), one degree up.
		'''
		def polyCoef(p): # Derivative coefficients: B'(t) = a*t^2 + b*t + c
			a = float(-3 * p[0] + 9 * p[1] - 9 * p[2] + 3 * p[3])
			b = float(6 * p[0] - 12 * p[1] + 6 * p[2])
			c = float(3 * p[1] - 3 * p[0])
			return a, b, c

		# - Get Coefs
		vx, vy = float(vector[0]), float(vector[1])
		a, b, c = polyCoef([self.p0.x, self.p1.x, self.p2.x, self.p3.x])
		g, h, i = polyCoef([self.p0.y, self.p1.y, self.p2.y, self.p3.y])

		# -- Quadratic coefficients of cross(B'(t), V)
		qa = a*vy - g*vx
		qb = b*vy - h*vx
		qc = c*vy - i*vx

		if abs(qa) < 1e-12:
			# Linear case
			if abs(qb) < 1e-12:
				return None

			t = -qc / qb
			if fullOutput:
				return [t]
			return t if 0 <= t <= 1 else None

		disc = qb*qb - 4.*qa*qc

		if disc < 0:
			return None

		sqrt_disc = math.sqrt(disc)
		ts = [(-qb + sqrt_disc) / (2.*qa), (-qb - sqrt_disc) / (2.*qa)]

		if fullOutput:
			return ts

		tc = [t for t in ts if 0 <= t <= 1]

		if len(tc) == 1:
			return tc[0]

		return None # No root in range, or ambiguous (two t's)

	def solve_proportional_handles(self, ratio=(.3,.3)):
		'''Equalizes handle length to given float(ratio_p1, ratio_p2 )'''

		def getNewPoint(targetPoint, referencePoint, alternateReferencePoint, distance):
			if targetPoint.y == referencePoint.y and targetPoint.x == referencePoint.x:
				phi = math.atan2(alternateReferencePoint.y - referencePoint.y, alternateReferencePoint.x - referencePoint.x)
			else:
				phi = math.atan2(targetPoint.y - referencePoint.y, targetPoint.x - referencePoint.x)
			
			x = referencePoint.x + math.cos(phi) * distance
			y = referencePoint.y + math.sin(phi) * distance

			return (x, y)
		
		# - Get distances
		a = math.hypot(self.p0.x - self.p1.x, self.p0.y - self.p1.y) 
		b = math.hypot(self.p1.x - self.p2.x, self.p1.y - self.p2.y)
		c = math.hypot(self.p2.x - self.p3.x, self.p2.y - self.p3.y)

		#- Calculate equal distance
		eqDistance_p1 = (a + b + c) * ratio[0]
		eqDistance_p2 = (a + b + c) * ratio[1]

		new_p1 = getNewPoint(self.p1, self.p0, self.p2, eqDistance_p1)
		new_p2 = getNewPoint(self.p2, self.p3, self.p1, eqDistance_p2)

		return self.__class__(self.p0.tuple, new_p1, new_p2, self.p3.tuple)

	def solve_handle_distance_from_base(self, ratio=(.5,.5)):
		'''Finds new handle positions for given ratio from base points.'''
		from typerig.core.func.geometry import line_intersect

		handle_intersection  = Point(line_intersect(*self.tuple))
		hl0i = Line(self.p0, handle_intersection)
		hl1i = Line(self.p3, handle_intersection)

		new_p1 = hl0i.solve_point(ratio[0])
		new_p2 = hl1i.solve_point(ratio[1])

		return self.__class__(self.p0.tuple, new_p1.tuple, new_p2.tuple, self.p3.tuple)

	def get_handle_length(self):
		'''Returns handle length and radii from base points.'''
		from typerig.core.func.geometry import line_intersect

		hl0 = Line(self.p0, self.p1)
		hl1 = Line(self.p2, self.p3)
		
		handle_intersection  = Point(line_intersect(*self.tuple))

		hl0i = Line(self.p0, handle_intersection)
		hl1i = Line(self.p3, handle_intersection)

		radius_0 = hl0i.length if not math.isnan(hl0i.length) else 0.
		radius_1 = hl1i.length if not math.isnan(hl1i.length) else 0.

		handle_0 = hl0.length if not math.isnan(hl0.length) else 0.
		handle_1 = hl1.length if not math.isnan(hl1.length) else 0.

		#ratio_0 = ratfrac(hl0.length, radius_0, 1.)
		#ratio_1 = ratfrac(hl1.length, radius_1, 1.)

		return (radius_0, handle_0), (radius_1, handle_1)

	def solve_hobby(self, curvature=(.9,.9)):
		'''Calculates and applies John Hobby's mock-curvature-smoothness by given curvature - tuple(float,float) or (float)
		Based on Metapolator's Hobby Spline by Juraj Sukop, Lasse Fister, Simon Egli
		'''
		from math import atan2, degrees, pi, sin, cos, radians, e, sqrt
		
		def arg(x): # Phase
			return math.atan2(x.imag, x.real)

		def hobby(theta, phi):
			'''John Hobby and METAFONT book: "Velocity" function'''
			st, ct = math.sin(theta), math.cos(theta)
			sp, cp = math.sin(phi), math.cos(phi)
			velocity = (2 + math.sqrt(2) * (st - 1/16*sp) * (sp - 1/16*st) * (ct - cp)) / (3 * (1 + 0.5*(math.sqrt(5) - 1) * ct + 0.5*(3 - math.sqrt(5)) * cp))
			return velocity

		def controls(z0, w0, alpha, beta, w1, z1):
			'''Given two points in a path, and the angles of departure and arrival
			at each one, this function finds the appropiate control points of the
			Bezier's curve, using John Hobby's algorithm'''
			theta = arg(w0 / (z1 - z0))
			phi = arg((z1 - z0) / w1)
			u = z0 + math.e**(0+1j * theta) * (z1 - z0) * hobby(theta, phi) / alpha
			v = z1 - math.e**(0-1j * phi) * (z1 - z0) * hobby(phi, theta) / beta
			return u, v
		
		delta0 = complex(self.p1.x, self.p1.y) - complex(self.p0.x, self.p0.y)
		if delta0 == 0: return self # Retracted handle, do not modify

		rad0 = atan2(delta0.real, delta0.imag)
		w0 = complex(math.sin(rad0), math.cos(rad0)) 
		
		delta1 = complex(self.p3.x, self.p3.y) - complex(self.p2.x, self.p2.y)
		if delta1 == 0: return self  # Retracted handle, do not modify

		rad1 = atan2(delta1.real, delta1.imag)
		w1 = complex(math.sin(rad1), math.cos(rad1))
		
		if isinstance(curvature, tuple):
			alpha, beta = curvature
		else:
			alpha = beta = curvature

		u, v = controls(complex(self.p0.x, self.p0.y), w0, alpha, beta, w1, complex(self.p3.x, self.p3.y))
		
		return self.__class__(self.p0.tuple, (u.real, u.imag), (v.real, v.imag), self.p3.tuple)		

	def solve_hobby_curvature(self):
		'''Returns current curvature coefficients (complex(alpha), complex(beta)) for 
		both handles according to John Hobby's mock-curvature calculation
		'''
		def arg(x): # Phase
			return math.atan2(x.imag, x.real)

		def hobby(theta, phi):
			'''John Hobby and METAFONT book: "Velocity" function'''
			st, ct = math.sin(theta), math.cos(theta)
			sp, cp = math.sin(phi), math.cos(phi)
			velocity = (2 + math.sqrt(2) * (st - 1/16*sp) * (sp - 1/16*st) * (ct - cp)) / (3 * (1 + 0.5*(math.sqrt(5) - 1) * ct + 0.5*(3 - math.sqrt(5)) * cp))
			return velocity

		def getCurvature(z0, w0, u, v, w1, z1):
			theta = arg(w0 / (z1 - z0))
			phi = arg((z1 - z0) / w1)
			alpha=  math.e**(0+1j * theta) * (z1 - z0) * hobby(theta, phi) / (u - z0)
			beta =  -math.e**(0-1j * phi) * (z1 - z0) * hobby(phi, theta) / (v - z1)
			return alpha, beta
		
		delta0 = complex(self.p1.x, self.p1.y) - complex(self.p0.x, self.p0.y)
		rad0 = math.atan2(delta0.real, delta0.imag)
		w0 = complex(math.sin(rad0), math.cos(rad0))
		
		delta1 = complex(self.p3.x, self.p3.y) - complex(self.p2.x, self.p2.y)
		rad1 = math.atan2(delta1.real, delta1.imag)
		w1 = complex(math.sin(rad1), math.cos(rad1))

		u = complex(self.p1.x, self.p1.y)
		v = complex(self.p2.x, self.p2.y)
		
		alpha, beta = getCurvature(complex(self.p0.x, self.p0.y), w0, u, v, w1, complex(self.p3.x, self.p3.y))
		return alpha, beta

	def solve_tunni(self):
		'''Make proportional handles keeping curvature and on-curve point positions 
		Based on modified Andres Torresi implementation of Eduardo Tunni's method for control points
		'''
		practicalInfinity = Point(100000, 100000)

		# - Helper functions
		def getCrossing(p0, p1, p2, p3):
			# - Init
			diffA = p1 - p0 						# p1.x - p0.x, p1.y - p0.y
			prodA = p1 & Point(p0.y,-p0.x) 			# p1.x * p0.y - p0.x * p1.y
			
			diffB = p3 - p2 								
			prodB = p3 & Point(p2.y,-p2.x) 

			# - Get intersection
			det = diffA & Point(diffB.y, -diffB.x) 	# diffA.x * diffB.y - diffB.x * diffA.y
			x = diffB.x * prodA - diffA.x * prodB
			y = diffB.y * prodA - diffA.y * prodB

			try:
				return Point(x / det, y / det)

			except ZeroDivisionError:
				return practicalInfinity

		def setProportion(pointA, pointB, prop):
			# - Set proportions according to Edaurdo Tunni
			sign = lambda x: (1, -1)[x < 0] # Helper function
			xDiff = max(pointA.x, pointB.x) - min(pointA.x, pointB.x)
			yDiff = max(pointA.y, pointB.y) - min(pointA.y, pointB.y)
			xEnd = pointA.x + xDiff * prop * sign(pointB.x - pointA.x)
			yEnd = pointA.y + yDiff * prop * sign(pointB.y - pointA.y)

			return Point(xEnd, yEnd)

		# - Run ------------------
		# -- Init
		crossing = getCrossing(self.p3, self.p2, self.p0, self.p1)
		
		if crossing != practicalInfinity:
			node2extrema = math.hypot(self.p3.x - crossing.x, self.p3.y - crossing.y)
			node2bcp = math.hypot(self.p3.x - self.p2.x, self.p3.y - self.p2.y)
			proportion = (node2bcp / node2extrema)

			# -- Calculate
			bcp2b = setProportion(self.p0, crossing, proportion)
			propA = math.hypot(self.p0.x - self.p1.x , self.p0.y - self.p1.y) / math.hypot(self.p0.x - crossing.x, self.p0.y - crossing.y)
			propB = math.hypot(self.p0.x - bcp2b.x, self.p0.y - bcp2b.y) / math.hypot(self.p0.x - crossing.x, self.p0.y - crossing.y)
			propMean = (propA + propB) / 2

			bcp2c = setProportion(self.p0, crossing, propMean)
			bcp1b = setProportion(self.p3, crossing, propMean)

			return self.__class__(self.p0.tuple, (bcp2c.x, bcp2c.y), (bcp1b.x, bcp1b.y), self.p3.tuple)
		else:
			return self

	# -- Arc Length (Gauss-Legendre Quadrature) -------------------------
	_GAUSS_LEGENDRE_T = [
		-.06405689286260563, .06405689286260563,
		-.1911188674736163, .1911188674736163,
		-.3150426796961634, .3150426796961634,
		-.4337935076260451, .4337935076260451,
		-.5454214713888396, .5454214713888396,
		-.6480936519369755, .6480936519369755,
		-.7401241915785544, .7401241915785544,
		-.820001985973903, .820001985973903,
		-.8864155270044011, .8864155270044011,
		-.9382745520027328, .9382745520027328,
		-.9747285559713095, .9747285559713095,
		-.9951872199970213, .9951872199970213
	]

	_GAUSS_LEGENDRE_C = [
		.12793819534675216, .12793819534675216,
		.1258374563468283, .1258374563468283,
		.12167047292780339, .12167047292780339,
		.1155056680537256, .1155056680537256,
		.10744427011596563, .10744427011596563,
		.09761865210411388, .09761865210411388,
		.08619016153195327, .08619016153195327,
		.0733464814110803, .0733464814110803,
		.05929858491543678, .05929858491543678,
		.04427743881741981, .04427743881741981,
		.028531388628933663, .028531388628933663,
		.0123412297999872, .0123412297999872
	]

	def _arc_length_integrand(self, t):
		pt, d1, _ = self.solve_derivative_at_time(t)
		return math.sqrt(d1.x**2 + d1.y**2)

	def _arc_length_between(self, t0, t1):
		'''Arc length of the curve segment between parameters t0 and t1.
		Gauss-Legendre quadrature with nodes remapped to [t0, t1].'''
		c = (t1 - t0) * 0.5
		m = (t1 + t0) * 0.5
		length = 0.0

		for i in range(len(self._GAUSS_LEGENDRE_T)):
			t = c * self._GAUSS_LEGENDRE_T[i] + m
			length += self._GAUSS_LEGENDRE_C[i] * self._arc_length_integrand(t)

		return length * c

	def get_arc_length(self):
		return self._arc_length_between(0., 1.)

	def get_arc_length_by_parts(self, parts=50):
		step = 1.0 / parts
		lengths = [0.0]
		total = 0.0

		for i in range(parts):
			total += self._arc_length_between(i * step, (i + 1) * step)
			lengths.append(total)

		return lengths

	def solve_t_at_length(self, length, tolerance=1e-6, max_iterations=32):
		'''Find t such that arc length from p0 to B(t) equals `length`.
		Newton on F(t) = arclen(0,t) - length; F'(t) = |B'(t)|.
		Clamps to [0,1]; falls back to bisection when Newton steps outside
		the bracket or |F'| < 1e-12.'''
		total = self._arc_length_between(0., 1.)

		if length <= 0.:
			return 0.

		if length >= total:
			return 1.

		lo, hi = 0., 1.
		t = length / total

		for _ in range(max_iterations):
			err = self._arc_length_between(0., t) - length

			if abs(err) <= tolerance:
				return t

			if err > 0.:
				hi = t
			else:
				lo = t

			deriv = self._arc_length_integrand(t)

			if deriv < 1e-12:
				t = (lo + hi) * 0.5
			else:
				t_new = t - err / deriv
				t = t_new if lo < t_new < hi else (lo + hi) * 0.5

		return t

	def get_bbox(self):
		extremes = self.solve_extremes()
		all_x = [self.p0.x, self.p3.x]
		all_y = [self.p0.y, self.p3.y]

		for pt, t in extremes:
			all_x.append(pt.x)
			all_y.append(pt.y)

		x = min(all_x)
		y = min(all_y)
		x_max = max(all_x)
		y_max = max(all_y)

		return {'x': x, 'y': y, 'x_max': x_max, 'y_max': y_max, 'width': x_max - x, 'height': y_max - y}

	def project_point(self, point, steps=50):
		# Step 1: coarse check using LUT
		lut = self.get_lut(steps)
		l = len(lut) - 1
		
		closest_idx = 0
		closest_dist = float('inf')
		
		for i, pt in enumerate(lut):
			dist = math.hypot(pt.x - point.x, pt.y - point.y)
			if dist < closest_dist:
				closest_dist = dist
				closest_idx = i
		
		# Step 2: fine check around closest segment
		mpos = closest_idx
		t1 = (mpos - 1) / l if mpos > 0 else 0
		t2 = (mpos + 1) / l if mpos < l else 1
		
		step = 0.1 / l
		mdist = closest_dist
		ft = t1
		
		t = t1
		while t < t2 + step:
			pt = self.solve_point(t)
			d = math.hypot(pt.x - point.x, pt.y - point.y)
			if d < mdist:
				mdist = d
				ft = t
			t += step
		
		# Clamp and refine with Newton-Raphson
		ft = max(0, min(1, ft))
		pt = self.solve_point(ft)
		
		# Newton-Raphson refinement
		for _ in range(10):
			d1 = self.solve_derivative_at_time(ft)[1]
			num = d1.x * (pt.x - point.x) + d1.y * (pt.y - point.y)
			denom = d1.x**2 + d1.y**2
			
			if abs(denom) < 1e-14:
				break
			
			t_new = ft - num / denom
			
			if t_new < 0 or t_new > 1:
				break
			
			pt_new = self.solve_point(t_new)
			d_new = math.hypot(pt_new.x - point.x, pt_new.y - point.y)
			
			if d_new < mdist:
				ft = t_new
				mdist = d_new
				pt = pt_new
			else:
				break
		
		return ft, mdist

	def scale(self, factor, origin=None):
		if origin is None:
			origin = self.p0

		return self.__class__(*[
			((p.x - origin.x) * factor + origin.x,
			 (p.y - origin.y) * factor + origin.y)
			for p in self.points
		])

	def get_lut(self, steps=50):
		return [self.solve_point(i / steps) for i in range(steps + 1)]

	def get_lut_with_lengths(self, steps=50):
		points = self.get_lut(steps)
		lengths = self.get_arc_length_by_parts(steps)
		return points, lengths

	def get_point_at_length(self, distance):
		'''Point at given arc length from p0 (clamped to the curve ends).'''
		return self.solve_point(self.solve_t_at_length(distance))

	def divide_at_length(self, distance):
		'''Slice the curve at given arc length from p0.'''
		total_length = self.get_arc_length()
		if distance <= 0:
			return self.__class__(self.p0, self.p0, self.p0, self.p0), self

		if distance >= total_length:
			return self, self.__class__(self.p3, self.p3, self.p3, self.p3)

		return self.solve_slice(self.solve_t_at_length(distance))


	def lerp_first(self, shift):
		diffBase = self.p3 - self.p0
		diffP1 = self.p3 - self.p1
		diffP2 = self.p3 - self.p2

		if diffBase.x != 0:
			self.p1.x += (diffP1.x/diffBase.x)*shift.x
			self.p2.x += (diffP2.x/diffBase.x)*shift.x

		if diffBase.y != 0:
			self.p1.y += (diffP1.y/diffBase.y)*shift.y
			self.p2.y += (diffP2.y/diffBase.y)*shift.y

		self.p0 += shift

		return self.__class__(self.p0.tuple, self.p1.tuple, self.p2.tuple, self.p3.tuple)

	def lerp_last(self, shift):
		diffBase = self.p0 - self.p3
		diffP1 = self.p0 - self.p1
		diffP2 = self.p0 - self.p2

		if diffBase.x != 0:
			self.p1.x += (diffP1.x/diffBase.x)*shift.x
			self.p2.x += (diffP2.x/diffBase.x)*shift.x
			
		if diffBase.y != 0:
			self.p1.y += (diffP1.y/diffBase.y)*shift.y
			self.p2.y += (diffP2.y/diffBase.y)*shift.y

		self.p3 += shift

		return self.__class__(self.p0.tuple, self.p1.tuple, self.p2.tuple, self.p3.tuple)

	# -- Collinearity / Channel Processing ---------------------------
	def match_direction_to(self, other):
		'''
		Check if this curve needs direction reversal to match another curve.
		
		Args:
			other: CubicBezier object to match
		
		Returns:
			(matched_curve, was_reversed): Tuple of matched curve and reversal flag
		'''
		dist_same = self.p0.diff_to(other.p0) + self.p3.diff_to(other.p3)
		dist_reversed = self.p0.diff_to(other.p3) + self.p3.diff_to(other.p0)
		
		if dist_reversed < dist_same:
			return self.doSwap(), True
		
		return self, False

	def _set_handle_polar(self, base_point, angle, length):
		'''
		Calculate handle position using polar coordinates.
		Internal helper method.
		
		Args:
			base_point: Point object (anchor point)
			angle: Angle in radians
			length: Handle length
		
		Returns:
			Point object (handle position)
		'''
		if math.isnan(angle) or math.isnan(length) or length == 0:
			return Point(base_point.x, base_point.y)
		
		return Point(
			base_point.x + length * math.cos(angle),
			base_point.y + length * math.sin(angle)
		)

	def _equalize_points(self, point_0, point_1, target_distance):
		'''
		Position two points equidistant from their centerline.
		Internal helper method.
		
		Args:
			point_0, point_1: Point objects
			target_distance: Desired distance between points
		
		Returns:
			(new_point_0, new_point_1): Tuple of repositioned points
		'''
		# Calculate centerline
		center_x = (point_0.x + point_1.x) / 2.0
		center_y = (point_0.y + point_1.y) / 2.0
		
		# Get angle from center to point_0
		dx = point_0.x - center_x
		dy = point_0.y - center_y
		angle = math.atan2(dy, dx)
		
		# Position points at half target distance from center
		half_dist = target_distance / 2.0
		
		new_point_0 = Point(
			center_x + half_dist * math.cos(angle),
			center_y + half_dist * math.sin(angle)
		)
		
		new_point_1 = Point(
			center_x - half_dist * math.cos(angle),
			center_y - half_dist * math.sin(angle)
		)

		return new_point_0, new_point_1

	def _perpendicular_width(self, point_a, point_b, tangent_angle):
		'''Signed perpendicular projection of (point_a - point_b) onto the
		normal of a unit tangent given by tangent_angle (radians).

		Returns:
			(width, n_hat, sign):
				width  - non-negative perpendicular distance
				n_hat  - unit normal Point (perpendicular to the tangent)
				sign   - +1 if point_a lies on the +n_hat side of point_b, else -1

		If tangent_angle is NaN the function falls back to chord distance with
		n_hat = unit(point_a - point_b) and sign = +1.
		'''
		if math.isnan(tangent_angle):
			delta = point_a - point_b
			n_hat = delta.unit if delta.magnitude > 0 else Point(0.0, 0.0)
			return point_a.diff_to(point_b), n_hat, 1

		n_hat = Point(-math.sin(tangent_angle), math.cos(tangent_angle))
		delta = point_a - point_b
		signed = delta.x * n_hat.x + delta.y * n_hat.y
		return abs(signed), n_hat, (1 if signed >= 0 else -1)

	def _snap_width(self, measured, target_width, snap_to, snap_tolerance):
		'''Decide the final width to use given a measured value, an optional
		explicit override, an optional list of preset widths to snap to, and
		a tolerance.

		Precedence:
			1. target_width (explicit override) wins if not None.
			2. snap_to: nearest preset within snap_tolerance * measured wins.
			3. measured value (no change).

		snap_tolerance is a fraction of measured (e.g. 0.25 = +/-25 percent).
		'''
		if target_width is not None:
			return target_width
		if snap_to and measured > 0:
			candidate = min(snap_to, key=lambda v: abs(v - measured))
			if abs(candidate - measured) <= snap_tolerance * measured:
				return candidate
		return measured

	def make_collinear(self, other, mode=0, equalize=False, target_width=None,
	                   snap_to=None, snap_tolerance=0.25):
		'''
		Make this curve collinear with another curve by aligning control point handles.
		Optionally equalize the distance between curves for uniform stems.
		
		Args:
			other: CubicBezier object to align with
			mode: 0 = use self angles, 1 = use other angles, -1 = average
			equalize: If True, make curves equidistant (uniform stem width)
			target_width: If set, use this specific distance. If None, use the
				measured perpendicular average (or snap_to, see below).
			snap_to: Optional iterable of preset widths. When equalize=True and
				target_width is None, the measured average is snapped to the
				nearest preset within snap_tolerance * measured. If outside the
				tolerance band, the measured average is used unchanged.
			snap_tolerance: Fraction of measured width that defines the snap
				band (default 0.25 = +/-25 percent).

		Returns:
			(modified_self, modified_other): Tuple of two aligned CubicBezier objects
		
		Example:
			>>> curve_a = CubicBezier(...)
			>>> curve_b = CubicBezier(...)
			>>> # Align with averaged angles
			>>> aligned_a, aligned_b = curve_a.make_collinear(curve_b, mode=-1)
			>>> # Align and equalize for uniform stem
			>>> aligned_a, aligned_b = curve_a.make_collinear(curve_b, mode=-1, equalize=True)
		'''
		
		# Match curve directions
		other_matched, was_reversed = other.match_direction_to(self)

		c0 = self
		c1 = other_matched

		# Original handle angles & lengths (add=0 gives raw direction angle)
		angle_0_out = c0.p0.angle_to(c0.p1, add=0)
		angle_1_out = c1.p0.angle_to(c1.p1, add=0)
		angle_0_in  = c0.p3.angle_to(c0.p2, add=0)
		angle_1_in  = c1.p3.angle_to(c1.p2, add=0)

		length_0_out = c0.p0.diff_to(c0.p1)
		length_1_out = c1.p0.diff_to(c1.p1)
		length_0_in  = c0.p3.diff_to(c0.p2)
		length_1_in  = c1.p3.diff_to(c1.p2)

		def _blend_angle(a0, a1):
			if math.isnan(a0) or math.isnan(a1):
				return float('nan')
			if mode == 0: return a0
			if mode == 1: return a1
			return (a0 + a1) / 2.0

		target_angle_out = _blend_angle(angle_0_out, angle_1_out)
		target_angle_in  = _blend_angle(angle_0_in,  angle_1_in)

		# Endpoint placement
		if equalize:
			# Stem width is measured perpendicular to the target tangent,
			# not as the chord between endpoints. Equalized endpoints are
			# placed on a true perpendicular cap line through their midpoint.
			w_start, n_start, sgn_start = self._perpendicular_width(c0.p0, c1.p0, target_angle_out)
			w_end,   n_end,   sgn_end   = self._perpendicular_width(c0.p3, c1.p3, target_angle_in)

			measured = (w_start + w_end) / 2.0
			chosen_width = self._snap_width(measured, target_width, snap_to, snap_tolerance)

			half = chosen_width / 2.0
			mid_start = Point((c0.p0.x + c1.p0.x) / 2.0, (c0.p0.y + c1.p0.y) / 2.0)
			mid_end   = Point((c0.p3.x + c1.p3.x) / 2.0, (c0.p3.y + c1.p3.y) / 2.0)

			new_p0_0 = Point(mid_start.x + sgn_start * half * n_start.x,
			                 mid_start.y + sgn_start * half * n_start.y)
			new_p0_1 = Point(mid_start.x - sgn_start * half * n_start.x,
			                 mid_start.y - sgn_start * half * n_start.y)
			new_p3_0 = Point(mid_end.x + sgn_end * half * n_end.x,
			                 mid_end.y + sgn_end * half * n_end.y)
			new_p3_1 = Point(mid_end.x - sgn_end * half * n_end.x,
			                 mid_end.y - sgn_end * half * n_end.y)
		else:
			# Keep original positions
			new_p0_0 = Point(c0.p0.x, c0.p0.y)
			new_p0_1 = Point(c1.p0.x, c1.p0.y)
			new_p3_0 = Point(c0.p3.x, c0.p3.y)
			new_p3_1 = Point(c1.p3.x, c1.p3.y)

		# Re-emit handles with target angles & original handle lengths
		if (not math.isnan(target_angle_out)
			and length_0_out > 0 and length_1_out > 0):
			new_p1_0 = c0._set_handle_polar(new_p0_0, target_angle_out, length_0_out)
			new_p1_1 = c0._set_handle_polar(new_p0_1, target_angle_out, length_1_out)
		else:
			new_p1_0 = Point(c0.p1.x, c0.p1.y)
			new_p1_1 = Point(c1.p1.x, c1.p1.y)

		if (not math.isnan(target_angle_in)
			and length_0_in > 0 and length_1_in > 0):
			new_p2_0 = c0._set_handle_polar(new_p3_0, target_angle_in, length_0_in)
			new_p2_1 = c0._set_handle_polar(new_p3_1, target_angle_in, length_1_in)
		else:
			new_p2_0 = Point(c0.p2.x, c0.p2.y)
			new_p2_1 = Point(c1.p2.x, c1.p2.y)

		# Create new curves
		result_0 = self.__class__(new_p0_0.tuple, new_p1_0.tuple, new_p2_0.tuple, new_p3_0.tuple)
		result_1 = self.__class__(new_p0_1.tuple, new_p1_1.tuple, new_p2_1.tuple, new_p3_1.tuple)

		# If other was reversed, reverse result back
		if was_reversed:
			result_1 = result_1.doSwap()

		return result_0, result_1

	def make_monoline(self, other, target_width=None, preserve_taper=False,
	                  snap_to=None, snap_tolerance=0.25):
		'''Regularize two side curves of a stem as exact +/- offsets of their
		control-polygon median.

		Treats the two curves as the envelope of an imaginary monoline pen
		drawn along their midline. The median is the per-control-point vector
		mean; the new sides are placed along the perpendicular stem normals
		at the median's two endpoints. Both output curves keep the median's
		handle angles; their handle lengths are fitted per side as offsets of
		the median (longer outside a bend, shorter inside), so the stem width
		stays constant along curved strokes too. See make_monoline_chain.

		Args:
			other          : CubicBezier - opposite side of the stem
			target_width   : float | None - explicit width override; wins over
			                 snap_to. If None, the measured perpendicular
			                 width is used (optionally snapped, see snap_to).
			preserve_taper : bool - if True, keep separate widths at start
			                 and end (use w_start at p0 side, w_end at p3 side)
			snap_to        : iterable[float] | None - preset widths to snap
			                 to. When target_width is None, the measured
			                 width is snapped to the nearest preset within
			                 snap_tolerance * measured. With preserve_taper
			                 the start and end snap independently.
			snap_tolerance : float - fraction of measured width that defines
			                 the snap band (default 0.25 = +/-25 percent).

		Returns:
			(new_self, new_other): two CubicBezier objects, both offsets
			of the shared skeleton

		Notes:
			- No `mode` argument: the median is symmetric by definition.
			- Drops per-side handle-length asymmetry. Use make_collinear
			  if the designer's per-side asymmetry must be preserved.
		'''
		# - Single-segment case of the chain solver
		result_a, result_b = self.__class__.make_monoline_chain(
			[self], [other], target_width=target_width, preserve_taper=preserve_taper,
			snap_to=snap_to, snap_tolerance=snap_tolerance)

		return result_a[0], result_b[0]

	@staticmethod
	def make_monoline_chain(chain_a, chain_b, target_width=None, preserve_taper=False,
	                        snap_to=None, snap_tolerance=0.25, smooth_tolerance=2.0):
		'''Monoline regularization of a stem whose two sides are runs of
		connected cubic segments (chains), e.g. a bent stroke drawn with two
		curves per side.

		The median control polygon is the per-point mean of the two chains,
		matched segment by segment; the new sides are its +/- offsets. Every
		on-curve of the median is a 'station' with its own normal and width.

		Handles keep the median's handle directions (so smooth joints stay
		smooth); their lengths are fitted per side: first scaled by the exact
		offset-curve end derivative (1 - d * curvature), then refined so the
		side passes through the true offset of the median at t = .5. Without
		this, equal handle lengths on both sides pinch the inside of a bend.

		Joints between segments:
			- smooth (both sides smooth within smooth_tolerance degrees):
			  the median handles are aligned to the bisector tangent, so
			  both output sides come out exactly smooth there.
			- corner: incoming and outgoing segments keep their own normals
			  and the joint is offset to the miter point.

		Args:
			chain_a, chain_b : list[CubicBezier] - connected segments of the
			                   two sides, same count. chain_b may run in the
			                   opposite direction (matched on chain ends).
			target_width, preserve_taper, snap_to, snap_tolerance:
			                   as make_monoline. The uniform width is the
			                   mean of all station widths; with
			                   preserve_taper each station keeps (snaps) its
			                   own width.
			smooth_tolerance : float - degrees; max kink at a side joint
			                   still treated as smooth.

		Returns:
			(new_chain_a, new_chain_b): lists of CubicBezier, in the input
			order and direction of each chain.

		make_monoline is the single-segment case of this method.
		'''
		count = len(chain_a)

		if count == 0 or count != len(chain_b):
			raise ValueError('make_monoline_chain: chains must be non-empty and of equal length ({} vs {})'.format(count, len(chain_b)))

		cls = chain_a[0].__class__

		# - Match direction on the chain ends
		a_start, a_end = chain_a[0].p0, chain_a[-1].p3
		b_start, b_end = chain_b[0].p0, chain_b[-1].p3
		dist_same = a_start.diff_to(b_start) + a_end.diff_to(b_end)
		dist_reversed = a_start.diff_to(b_end) + a_end.diff_to(b_start)
		was_reversed = dist_reversed < dist_same

		side_b = [segment.doSwap() for segment in reversed(chain_b)] if was_reversed else list(chain_b)
		side_a = list(chain_a)

		# - Plain float helpers (x, y tuples)
		def _xy(point):
			return (float(point.x), float(point.y))

		def _mid(p, q):
			return ((p[0] + q[0]) / 2.0, (p[1] + q[1]) / 2.0)

		def _sub(p, q):
			return (p[0] - q[0], p[1] - q[1])

		def _len(v):
			return math.hypot(v[0], v[1])

		def _unit(v):
			length = _len(v)
			return (v[0] / length, v[1] / length) if length > 0 else None

		def _normal(t):
			return (-t[1], t[0])

		def _kink(v_in, v_out):
			# - Angle (degrees) between incoming and outgoing directions; 0 if degenerate
			u_in, u_out = _unit(v_in), _unit(v_out)
			if u_in is None or u_out is None: return 0.
			dot = max(-1., min(1., u_in[0] * u_out[0] + u_in[1] * u_out[1]))
			return math.degrees(math.acos(dot))

		pts_a = [[_xy(p) for p in segment.points] for segment in side_a]
		pts_b = [[_xy(p) for p in segment.points] for segment in side_b]

		# - Median control polygon (per segment: p0, p1, p2, p3)
		med = [[_mid(pa, pb) for pa, pb in zip(seg_a, seg_b)] for seg_a, seg_b in zip(pts_a, pts_b)]

		# - Station side points (on-curves of each side)
		station_a = [seg[0] for seg in pts_a] + [pts_a[-1][3]]
		station_b = [seg[0] for seg in pts_b] + [pts_b[-1][3]]

		def _side_tangent_fallback(k, at_start):
			# - Average of the two side tangents at a chain end (make_monoline fallback)
			if at_start:
				va = _unit(_sub(pts_a[0][1], pts_a[0][0])); vb = _unit(_sub(pts_b[0][1], pts_b[0][0]))
			else:
				va = _unit(_sub(pts_a[-1][3], pts_a[-1][2])); vb = _unit(_sub(pts_b[-1][3], pts_b[-1][2]))
			if va is None or vb is None: return None
			return _unit((va[0] + vb[0], va[1] + vb[1]))

		# - Station normals: (n_in, n_out); smooth stations have n_in == n_out
		normals = []
		smooth = []

		for k in range(count + 1):
			if k == 0:
				t = _unit(_sub(med[0][1], med[0][0])) or _side_tangent_fallback(k, True)
				n = _normal(t) if t is not None else None
				normals.append((n, n)); smooth.append(True)

			elif k == count:
				t = _unit(_sub(med[-1][3], med[-1][2])) or _side_tangent_fallback(k, False)
				n = _normal(t) if t is not None else None
				normals.append((n, n)); smooth.append(True)

			else:
				joint = med[k][0]
				v_in = _sub(joint, med[k - 1][2])
				v_out = _sub(med[k][1], joint)

				kink_a = _kink(_sub(pts_a[k][0], pts_a[k - 1][2]), _sub(pts_a[k][1], pts_a[k][0]))
				kink_b = _kink(_sub(pts_b[k][0], pts_b[k - 1][2]), _sub(pts_b[k][1], pts_b[k][0]))
				is_smooth = kink_a <= smooth_tolerance and kink_b <= smooth_tolerance

				u_in, u_out = _unit(v_in), _unit(v_out)

				if u_in is None and u_out is None:
					t_in = t_out = _unit(_sub(med[k][3], med[k - 1][0]))

				elif u_in is None or u_out is None:
					t_in = t_out = u_in or u_out

				elif is_smooth:
					t_in = t_out = _unit((u_in[0] + u_out[0], u_in[1] + u_out[1])) or u_out

				else:
					t_in, t_out = u_in, u_out

				if is_smooth and t_in is not None:
					# - Align the median handles to the shared tangent, keep their lengths
					len_in, len_out = _len(v_in), _len(v_out)
					med[k - 1][2] = (joint[0] - t_in[0] * len_in, joint[1] - t_in[1] * len_in)
					med[k][1] = (joint[0] + t_out[0] * len_out, joint[1] + t_out[1] * len_out)

				normals.append((_normal(t_in) if t_in is not None else None,
				                _normal(t_out) if t_out is not None else None))
				smooth.append(is_smooth)

		# - Station widths and signs (signed projection of a - b on the normal)
		def _project(k, n):
			if n is None:
				delta = _sub(station_a[k], station_b[k])
				return _len(delta), _unit(delta) or (0., 0.), 1
			delta = _sub(station_a[k], station_b[k])
			signed = delta[0] * n[0] + delta[1] * n[1]
			return abs(signed), n, (1 if signed >= 0 else -1)

		widths, frames = [], []

		for k in range(count + 1):
			n_in, n_out = normals[k]
			w_in, n_in, s_in = _project(k, n_in)
			w_out, n_out, s_out = _project(k, n_out)
			widths.append((w_in + w_out) / 2.0)
			frames.append(((n_in[0] * s_in, n_in[1] * s_in), (n_out[0] * s_out, n_out[1] * s_out)))

		snap_width = chain_a[0]._snap_width

		if preserve_taper:
			halves = [snap_width(w, target_width, snap_to, snap_tolerance) / 2.0 for w in widths]
		else:
			chosen = snap_width(sum(widths) / len(widths), target_width, snap_to, snap_tolerance)
			halves = [chosen / 2.0] * len(widths)

		# - Offset vectors (pointing from the median towards side a)
		def _station_offset(k):
			(n_in, n_out), half = frames[k], halves[k]
			dot = n_in[0] * n_out[0] + n_in[1] * n_out[1]

			if smooth[k] or 1. + dot < 1e-6:
				return (n_out[0] * half, n_out[1] * half)

			# - Miter: point at distance half from both offset lines
			scale = half / (1. + dot)
			return ((n_in[0] + n_out[0]) * scale, (n_in[1] + n_out[1]) * scale)

		def _shift(point, vec, sign):
			return (point[0] + sign * vec[0], point[1] + sign * vec[1])

		def _cross(u, v):
			return u[0] * v[1] - u[1] * v[0]

		def _handle(on_point, handle_vec, tangent, offset, curvature):
			# - Offset-curve end derivative: |C_d'| = |C'| * (1 - d * k), d signed
			# - along the left normal of the forward tangent. Keeps the handle
			# - direction, scales its length (longer outside a bend, shorter inside).
			if tangent is None:
				factor = 1.
			else:
				distance = _cross(tangent, offset)
				factor = max(1. - distance * curvature, 0.05)

			return (on_point[0] + handle_vec[0] * factor, on_point[1] + handle_vec[1] * factor)

		result_a, result_b = [], []

		for k in range(count):
			off_start = _station_offset(k)
			off_end = _station_offset(k + 1)
			off_out = (frames[k][1][0] * halves[k], frames[k][1][1] * halves[k])
			off_in = (frames[k + 1][0][0] * halves[k + 1], frames[k + 1][0][1] * halves[k + 1])
			m_p0, m_p1, m_p2, m_p3 = med[k]

			# - Median end tangents and signed curvatures: k = 2/3 * cross / |v|^3
			v1, v2, v3 = _sub(m_p1, m_p0), _sub(m_p2, m_p1), _sub(m_p3, m_p2)
			t_start, t_end = _unit(v1), _unit(v3)
			k_start = 2. / 3. * _cross(v1, v2) / _len(v1) ** 3 if t_start is not None else 0.
			k_end = 2. / 3. * _cross(v2, v3) / _len(v3) ** 3 if t_end is not None else 0.
			h_start = v1
			h_end = _sub(m_p2, m_p3)

			# - Median point and left normal at t = .5
			m_mid = ((m_p0[0] + 3 * m_p1[0] + 3 * m_p2[0] + m_p3[0]) / 8., (m_p0[1] + 3 * m_p1[1] + 3 * m_p2[1] + m_p3[1]) / 8.)
			t_mid = _unit(_sub(_sub(m_p3, m_p0), _sub(m_p1, m_p2)))	# B'(.5) ~ p3 + p2 - p1 - p0

			for sign, result in ((1, result_a), (-1, result_b)):
				seg_off_out = (sign * off_out[0], sign * off_out[1])
				seg_off_in = (sign * off_in[0], sign * off_in[1])
				p0 = _shift(m_p0, off_start, sign)
				p3 = _shift(m_p3, off_end, sign)
				p1 = _handle(p0, h_start, t_start, seg_off_out, k_start)
				p2 = _handle(p3, h_end, t_end, seg_off_in, k_end)

				u, v = t_start, _unit(h_end)

				if u is not None and v is not None:
					det = _cross(u, v)
					chord = _sub(p3, p0)

					# - Tunni point: where the two end tangents meet. A handle
					# - reaching past it makes the side overshoot (inner side of
					# - a tight bend), so lengths are capped there.
					limit = None
					if abs(det) > 1e-3:
						reach_start, reach_end = _cross(chord, v) / det, _cross(chord, u) / det
						if reach_start > 0 and reach_end > 0:
							limit = (reach_start, reach_end)

					def _fits(len_start, len_end):
						if len_start <= 0 or len_end <= 0: return False
						return limit is None or (len_start <= limit[0] and len_end <= limit[1])

					# - Refine: solve both lengths so the side passes through the
					# - true offset of the median at t = .5:
					# - B(.5) = (4 p0 + 4 p3) / 8 + 3/8 (a * u + b * v)
					solved = False
					if t_mid is not None and abs(det) > 1e-3:
						distance = (_cross(t_start, seg_off_out) + _cross(t_end, seg_off_in)) / 2.
						target = (m_mid[0] - t_mid[1] * distance, m_mid[1] + t_mid[0] * distance)
						rhs = ((8 * target[0] - 4 * p0[0] - 4 * p3[0]) / 3., (8 * target[1] - 4 * p0[1] - 4 * p3[1]) / 3.)
						len_start, len_end = _cross(rhs, v) / det, _cross(u, rhs) / det

						if _fits(len_start, len_end):
							p1 = (p0[0] + u[0] * len_start, p0[1] + u[1] * len_start)
							p2 = (p3[0] + v[0] * len_end, p3[1] + v[1] * len_end)
							solved = True

					if not solved and limit is not None:
						# - Curvature-scaled lengths, capped at the Tunni point
						len_start = min(_len(_sub(p1, p0)), limit[0])
						len_end = min(_len(_sub(p2, p3)), limit[1])
						p1 = (p0[0] + u[0] * len_start, p0[1] + u[1] * len_start)
						p2 = (p3[0] + v[0] * len_end, p3[1] + v[1] * len_end)

				result.append(cls(p0, p1, p2, p3))

		if was_reversed:
			result_b = [segment.doSwap() for segment in reversed(result_b)]

		return result_a, result_b


	# -- Corner operations -----------------------------------------
	def solve_distance_extended(self, distance, from_start=True, timeStep=.001):
		'''Find time t at which chord distance from an endpoint equals given distance.
		Supports extrapolation (t outside [0,1]) for extension beyond curve endpoints.
		Uses de Casteljau via solve_slice for proper handle adjustment.
		
		Args:
			distance: Positive = inward along curve, negative = outward (extrapolation beyond endpoint)
			from_start: If True measure from p0, if False measure from p3
			timeStep: Probing resolution
		
		Returns:
			float: t parameter (may be outside [0,1] for extrapolation)
		'''
		if from_start:
			ref = self.p0
			t = 0.
			step = timeStep if distance >= 0 else -timeStep
		else:
			ref = self.p3
			t = 1.
			step = -timeStep if distance >= 0 else timeStep

		target = abs(distance)
		measure = 0.

		while measure < target:
			t += step

			# - Safety: do not extrapolate too far
			if abs(t) > 3. or abs(1. - t) > 3.:
				break

			pt = self.solve_point(t)
			measure = math.hypot(pt.x - ref.x, pt.y - ref.y)

		return t

	def trim_at_start(self, distance, timeStep=.001):
		'''Trim (positive) or extend (negative) the curve from the p0 side.
		Uses de Casteljau splitting to properly adjust control point handles.
		Positive distance moves p0 towards p3 (shorter curve).
		Negative distance extends p0 away from p3 (longer curve, extrapolated).
		
		Returns:
			CubicBezier: New curve with adjusted start point and handles.
		'''
		t = self.solve_distance_extended(distance, from_start=True, timeStep=timeStep)
		_, result = self.solve_slice(t)
		return result

	def trim_at_end(self, distance, timeStep=.001):
		'''Trim (positive) or extend (negative) the curve from the p3 side.
		Uses de Casteljau splitting to properly adjust control point handles.
		Positive distance moves p3 towards p0 (shorter curve).
		Negative distance extends p3 away from p0 (longer curve, extrapolated).
		
		Returns:
			CubicBezier: New curve with adjusted end point and handles.
		'''
		t = self.solve_distance_extended(distance, from_start=False, timeStep=timeStep)
		result, _ = self.solve_slice(t)
		return result

	@staticmethod
	def corner_mitre(segment_in, segment_out, mitre_size, is_radius=False):
		'''Mitre or loop a corner between two segments meeting at a point.
		Works with both CubicBezier curves and Line segments, properly 
		extrapolating/interpolating along curves via de Casteljau.

		Args:
			segment_in: CubicBezier or Line ending at the corner (p3 for curves, p1 for lines)
			segment_out: CubicBezier or Line starting from the corner (p0 for curves and lines)
			mitre_size: Positive for mitre (trim inward), negative for loop/overlap (extend outward).
			is_radius: If True, |mitre_size| is used directly as the shift distance along each segment.
					   If False, mitre_size is the desired mitre edge length and shift is calculated
					   from the angle between the tangent directions at the corner.

		Returns:
			tuple: (new_segment_in, new_segment_out) - modified segments.
				   CubicBezier inputs yield CubicBezier outputs with proper handles.
				   Line inputs yield Line outputs.
		'''
		# - Determine tangent directions at the corner point
		# -- Direction pointing AWAY from the corner, back along the incoming segment
		if isinstance(segment_in, CubicBezier):
			in_tangent = segment_in.p3 - segment_in.p2

			# Handle retracted BCPs (p2 == p3): fall back to chord direction
			if math.hypot(in_tangent.x, in_tangent.y) < 1e-10:
				in_tangent = segment_in.p3 - segment_in.p0

			prev_dir = Point(-in_tangent.x, -in_tangent.y)
		else:
			# Line: p0 -> p1 where p1 is at the corner
			prev_dir = segment_in.p0 - segment_in.p1

		# -- Direction pointing AWAY from the corner, forward along the outgoing segment
		if isinstance(segment_out, CubicBezier):
			out_tangent = segment_out.p1 - segment_out.p0

			# Handle retracted BCPs (p0 == p1): fall back to chord direction
			if math.hypot(out_tangent.x, out_tangent.y) < 1e-10:
				out_tangent = segment_out.p3 - segment_out.p0

			next_dir = Point(out_tangent.x, out_tangent.y)
		else:
			# Line: p0 is at the corner, p1 is away
			next_dir = segment_out.p1 - segment_out.p0

		# - Normalize to unit vectors
		prev_len = math.hypot(prev_dir.x, prev_dir.y)
		next_len = math.hypot(next_dir.x, next_dir.y)

		if prev_len < 1e-10 or next_len < 1e-10:
			return segment_in, segment_out  # Degenerate: coincident points

		prev_unit = Point(prev_dir.x / prev_len, prev_dir.y / prev_len)
		next_unit = Point(next_dir.x / next_len, next_dir.y / next_len)

		# - Calculate shift distance
		if not is_radius:
			# Angle between the two directions away from the corner
			cross = prev_unit.x * next_unit.y - prev_unit.y * next_unit.x
			dot = prev_unit.x * next_unit.x + prev_unit.y * next_unit.y
			angle = math.atan2(abs(cross), dot)

			if abs(math.sin(angle / 2.)) < 1e-10:
				return segment_in, segment_out  # Nearly straight, no mitre needed

			radius = abs((float(mitre_size) / 2.) / math.sin(angle / 2.))
		else:
			radius = abs(mitre_size)

		# - Apply sign: positive mitre_size = trim inward, negative = extend outward
		shift = radius if mitre_size >= 0 else -radius

		# - Trim/extend incoming segment at its end (p3 side)
		if isinstance(segment_in, CubicBezier):
			new_in = segment_in.trim_at_end(shift)
		else:
			new_end = Point(segment_in.p1.x + prev_unit.x * shift,
							segment_in.p1.y + prev_unit.y * shift)
			new_in = Line(segment_in.p0, new_end)

		# - Trim/extend outgoing segment at its start (p0 side)
		if isinstance(segment_out, CubicBezier):
			new_out = segment_out.trim_at_start(shift)
		else:
			new_start = Point(segment_out.p0.x + next_unit.x * shift,
							  segment_out.p0.y + next_unit.y * shift)
			new_out = Line(new_start, segment_out.p1)

		return new_in, new_out

	def intersect_line_extended(self, other_line):
		'''Find curve/line intersections allowing t outside [0,1] for extrapolation.
		Uses Newton-Raphson root finding on the curve aligned to the target line.
		
		Args:
			other_line: Line object to intersect with
		
		Returns:
			tuple: (t_values, intersection_points) — t may be outside [0,1]
		'''
		aligned_bezier = self.align_to(other_line)

		# Find all t where y=0 on aligned curve (unclamped)
		t_values = self._nr_roots_unclamped(
			aligned_bezier.p0.y, aligned_bezier.p1.y,
			aligned_bezier.p2.y, aligned_bezier.p3.y, 0.)

		intersection_points = [self.solve_point(t) for t in t_values]
		return t_values, intersection_points

	def extend_to_line(self, target_line, from_end=True):
		'''Extend the curve beyond one endpoint until it intersects a target line.
		Uses de Casteljau splitting at the intersection t for proper handle adjustment.
		
		Args:
			target_line: Line object to intersect with
			from_end: If True extend beyond p3, if False extend beyond p0
		
		Returns:
			CubicBezier: Extended curve with proper handles, or None if no intersection
		'''
		t_values, _ = self.intersect_line_extended(target_line)

		if not t_values:
			return None

		if from_end:
			# Extending beyond p3: prefer t > 1.0, fallback to closest to 1.0
			beyond = [t for t in t_values if t > 1.0 + 1e-6]
			best_t = min(beyond) if beyond else min(t_values, key=lambda t: abs(t - 1.0))
			result, _ = self.solve_slice(best_t)
		else:
			# Extending beyond p0: prefer t < 0.0, fallback to closest to 0.0
			beyond = [t for t in t_values if t < -1e-6]
			best_t = max(beyond) if beyond else min(t_values, key=lambda t: abs(t))
			_, result = self.solve_slice(best_t)

		return result

	@staticmethod
	def _line_line_intersect(a0, a1, b0, b1):
		'''Intersect two infinite lines (a0->a1) and (b0->b1).
		Returns Point or None if parallel.
		'''
		dx1 = a1.x - a0.x
		dy1 = a1.y - a0.y
		dx2 = b1.x - b0.x
		dy2 = b1.y - b0.y
		det = dx1 * dy2 - dy1 * dx2

		if abs(det) < 1e-10:
			return None

		t = ((b0.x - a0.x) * dy2 - (b0.y - a0.y) * dx2) / det
		return Point(a0.x + t * dx1, a0.y + t * dy1)

	@staticmethod
	def corner_loop_to_lines(segment_in, segment_out, target_in, target_out):
		'''Loop a corner by extending segments until they intersect target lines.
		Works with both CubicBezier curves and Line segments.
		For curve targets, pass Line(target_curve.p0, target_curve.p3) as the chord.

		Args:
			segment_in: CubicBezier or Line ending at the corner
			segment_out: CubicBezier or Line starting from the corner
			target_in: Line that the incoming extension should reach
			target_out: Line that the outgoing extension should reach

		Returns:
			tuple: (new_segment_in, new_segment_out) or (None, None) on failure
		'''
		# - Extend incoming segment beyond its endpoint (p3 for curves, p1 for lines)
		if isinstance(segment_in, CubicBezier):
			new_in = segment_in.extend_to_line(target_in, from_end=True)
		else:
			hit = CubicBezier._line_line_intersect(
				segment_in.p0, segment_in.p1,
				target_in.p0, target_in.p1)

			if hit is None:
				return None, None

			new_in = Line(segment_in.p0, hit)

		if new_in is None:
			return None, None

		# - Extend outgoing segment beyond its start (p0 for curves and lines)
		if isinstance(segment_out, CubicBezier):
			new_out = segment_out.extend_to_line(target_out, from_end=False)
		else:
			hit = CubicBezier._line_line_intersect(
				segment_out.p0, segment_out.p1,
				target_out.p0, target_out.p1)

			if hit is None:
				return None, None

			new_out = Line(hit, segment_out.p1)

		if new_out is None:
			return None, None

		return new_in, new_out


	@staticmethod
	def _as_cubic(segment):
		'''Normalise a segment for the corner solvers.

		QuadraticBezier is degree-elevated to cubic; CubicBezier and Line pass
		through untouched. Returns None for anything else.
		'''
		if isinstance(segment, CubicBezier) or isinstance(segment, Line):
			return segment

		to_cubic = getattr(segment, 'to_cubic', None)

		if callable(to_cubic):
			return CubicBezier(to_cubic().tuple)

		return None

	@staticmethod
	def _pick_corner_time(times, anchor, max_extension):
		'''Choose the parameter nearest the corner from a list of candidates.

		`anchor` is 1. for a segment that ends at the corner and 0. for one that
		starts there. A cubic continuation can cross a target several times far
		away from the corner; only the nearest crossing within max_extension of
		the anchor is the cusp the designer is after.
		'''
		candidates = [t for t in times if abs(t - anchor) <= max_extension]

		if not candidates:
			return None

		return min(candidates, key=lambda t: abs(t - anchor))

	@staticmethod
	def corner_rebuild(segment_in, segment_out, max_extension=2.):
		'''Rebuild a cusp corner from the two segments that survive it.

		Given LL--CC--AA, where CC is a rounded or multi-node corner that is to
		be discarded, this returns LL and AA extended (or trimmed) so that they
		meet at the crossing of their own continuations. Each side keeps its own
		nature: a line stays a line, an arc stays an arc with handles adjusted by
		de Casteljau splitting at the solved time, so the curvature of AA away
		from the corner is untouched.

		Handles every combination of Line / CubicBezier / QuadraticBezier:
			line/line     - intersection of the two infinite lines
			curve/line    - unclamped curve-line root nearest the corner
			line/curve    - same, solved on the outgoing curve
			curve/curve   - damped Newton on C_in(t) = C_out(u)

		Args:
			segment_in: segment ENDING at the corner (its p3/p1 is the old corner side)
			segment_out: segment STARTING at the corner
			max_extension (float): how far past its own endpoint a segment may be
				extended, in units of its own parameter range. 2. allows a corner
				up to two segment-lengths away; beyond that the result is refused
				rather than silently producing a spike.

		Returns:
			tuple(new_in, new_out, corner): new segments of the same types as the
			inputs and the cusp Point, or (None, None, None) when the two sides
			never meet (parallel tangents, or a crossing beyond max_extension).
		'''
		seg_in = CubicBezier._as_cubic(segment_in)
		seg_out = CubicBezier._as_cubic(segment_out)

		if seg_in is None or seg_out is None:
			return None, None, None

		curve_in = isinstance(seg_in, CubicBezier)
		curve_out = isinstance(seg_out, CubicBezier)

		# - Line / Line: plain projection of both onto their infinite lines
		if not curve_in and not curve_out:
			corner = CubicBezier._line_line_intersect(seg_in.p0, seg_in.p1, seg_out.p0, seg_out.p1)

			if corner is None:
				return None, None, None

			return (Line(Point(seg_in.p0), Point(corner)),
					Line(Point(corner), Point(seg_out.p1)),
					corner)

		# - Curve / Line: run the incoming curve out to the outgoing line
		if curve_in and not curve_out:
			times, _ = seg_in.intersect_line_extended(Line(seg_out.p0, seg_out.p1))
			time_in = CubicBezier._pick_corner_time(times, 1., max_extension)

			if time_in is None:
				return None, None, None

			new_in, _ = seg_in.solve_slice(time_in)
			corner = Point(new_in.p3)

			return new_in, Line(Point(corner), Point(seg_out.p1)), corner

		# - Line / Curve: run the outgoing curve back to the incoming line
		if not curve_in and curve_out:
			times, _ = seg_out.intersect_line_extended(Line(seg_in.p0, seg_in.p1))
			time_out = CubicBezier._pick_corner_time(times, 0., max_extension)

			if time_out is None:
				return None, None, None

			_, new_out = seg_out.solve_slice(time_out)
			corner = Point(new_out.p0)

			return Line(Point(seg_in.p0), Point(corner)), new_out, corner

		# - Curve / Curve: Newton on the two continuations
		t_pairs, _ = seg_in.intersect_curve_extended(seg_out, limit=max_extension + 1.)
		viable = [(t, u) for t, u in t_pairs
					if abs(t - 1.) <= max_extension and abs(u) <= max_extension]

		if not viable:
			return None, None, None

		time_in, time_out = min(viable, key=lambda tu: abs(tu[0] - 1.) + abs(tu[1]))

		new_in, _ = seg_in.solve_slice(time_in)
		_, new_out = seg_out.solve_slice(time_out)

		# - Both halves agree to solver tolerance; weld them onto one point so
		#   the rebuilt corner is a single coordinate, not two that nearly match
		corner = Point(new_in.p3)
		new_out.p0.x, new_out.p0.y = corner.x, corner.y

		return new_in, new_out, corner


if __name__ == "__main__":
	a = Line(((113.73076629638672, 283.6538391113281), (357.96154022216797, 415.3846130371094)))
	b = CubicBezier((145.7924041748047, 367.8679504394531), (222.71548461914062, 405.3679504394531), (317.9077911376953, 376.5217971801758), (328.48471450805664, 229.40641021728516))

	c = b.intersect_line(a)
	print(b.doSwap())
	
	f = CubicBezier((150, 370), (220, 400), (320, 380), (330, 230))
	print(f.lerp_last(Point(10,0)))

	curve_a = CubicBezier(Point(100, 100), Point(150, 120), Point(250, 130), Point(300, 110))
	curve_b = CubicBezier(Point(100, 200), Point(150, 180), Point(250, 170), Point(300, 190))
	
	# Just align handles (keep original positions)
	aligned_a, aligned_b = curve_a.make_collinear(curve_b, mode=-1)
	# Align handles + equalize distance (uniform stem)
	aligned_a, aligned_b = curve_a.make_collinear(curve_b, mode=-1, equalize=True)
	
	# Align + specific stem width
	aligned_a, aligned_b = curve_a.make_collinear(curve_b, mode=-1, equalize=True, target_width=120.0)