"""Small helpers that mirror the OpenSCAD primitives used by enclosure.scad on top of build123d / OpenCascade.

Conventions follow OpenSCAD so the port can be read side by side with the .scad source:
  cube(x, y, z)            corner at the origin
  cyl(h, d=, d1=, d2=, fn) along +Z from z = 0; fn <= 8 gives the same polygon prism as OpenSCAD ($fn = 6 hex
                           pockets, first vertex on +X), otherwise a true cylinder / cone (OpenSCAD: 36-gon)
  rot(a, b, c)             OpenSCAD rotate([a, b, c]) = Rz(c) * Ry(b) * Rx(a)
  tr(x, y, z), mx()        translate, mirror([1, 0, 0])
2D shapes are build123d Faces in the XY plane; ext(face, h) extrudes them to z = 0..h (linear_extrude).
"""
import math

import numpy as np
from build123d import (Align, Box, Circle, Cone, Cylinder, FontStyle, Kind, Location, Plane, Polygon, Rectangle,
                       RectangleRounded, Text, extrude, make_hull, offset)
from OCP.gp import gp_Trsf

from b3d import params as P

# ---------------------------------------------------------------- matrices

def tr(x=0.0, y=0.0, z=0.0):
    m = np.eye(4); m[:3, 3] = (x, y, z); return m


def rot(a=0.0, b=0.0, c=0.0):
    a, b, c = (math.radians(v) for v in (a, b, c))
    rx = np.array([[1, 0, 0], [0, math.cos(a), -math.sin(a)], [0, math.sin(a), math.cos(a)]])
    ry = np.array([[math.cos(b), 0, math.sin(b)], [0, 1, 0], [-math.sin(b), 0, math.cos(b)]])
    rz = np.array([[math.cos(c), -math.sin(c), 0], [math.sin(c), math.cos(c), 0], [0, 0, 1]])
    m = np.eye(4); m[:3, :3] = rz @ ry @ rx; return m


def mat(rows3x4):
    m = np.eye(4); m[:3, :] = np.array(rows3x4, dtype=float); return m


def _loc(m):
    t = gp_Trsf()
    t.SetValues(*[float(v) for v in m[:3, :].reshape(-1)])
    return Location(t)


def xf(shape, *ms):
    """Apply rigid transforms; xf(s, A, B) = A * B * s (like OpenSCAD nesting A { B { s } })."""
    m = np.eye(4)
    for k in ms:
        m = m @ k
    return shape.moved(_loc(m))


def mx(shape):
    """mirror([1, 0, 0])"""
    return shape.mirror(Plane.YZ)


# ---------------------------------------------------------------- 3D primitives
_MIN = (Align.MIN, Align.MIN, Align.MIN)
_CCM = (Align.CENTER, Align.CENTER, Align.MIN)


def cube(x, y, z):
    return Box(x, y, z, align=_MIN)


def box(x0, x1, y0, y1, z0, z1):
    return xf(cube(x1 - x0, y1 - y0, z1 - z0), tr(x0, y0, z0))


def ngon(r, fn):
    return Polygon(*[(r * math.cos(2 * math.pi * i / fn), r * math.sin(2 * math.pi * i / fn)) for i in range(fn)], align=None)


def cyl(h, d=None, d1=None, d2=None, fn=None):
    if h <= 0:          # OpenSCAD 2021.01 renders cylinder(h <= 0) as an empty object
        return None
    if d is not None:
        d1 = d2 = d
    if fn is not None and fn <= 8:
        assert d1 == d2
        return extrude(ngon(d1 / 2, fn), h)
    if abs(d1 - d2) < 1e-12:
        return Cylinder(d1 / 2, h, align=_CCM)
    return Cone(d1 / 2, d2 / 2, h, align=_CCM)


def xcyl(x0, x1, d0, d1):
    """xcyl(x0, x1, d0, d1) = translate([x0,0,0]) rotate([0,90,0]) cylinder(d1=d0, d2=d1, h=x1-x0)"""
    c = cyl(x1 - x0, d1=d0, d2=d1)
    return None if c is None else xf(c, tr(x0, 0, 0), rot(0, 90, 0))


def bxd(x0, x1, u0, u1, d0, d1):
    """Box in the D system: x, u, depth d (z = -d)."""
    return box(x0, x1, u0, u1, -d1, -d0)


# ---------------------------------------------------------------- 2D
def rect2(x0, y0, x1, y1):
    return Rectangle(x1 - x0, y1 - y0, align=(Align.MIN, Align.MIN)).moved(Location((x0, y0, 0)))


def square(x, y):
    return rect2(0, 0, x, y)


def rrect2(x0, x1, y0, y1, r):
    """rrect(x0,x1,u0,u1,r) = translate([x0+r,u0+r]) offset(r) square(...)"""
    return RectangleRounded(x1 - x0, y1 - y0, r, align=(Align.MIN, Align.MIN)).moved(Location((x0, y0, 0)))


def circle2(cx, cy, r):
    return Circle(r).moved(Location((cx, cy, 0)))


def poly2(pts):
    return Polygon(*[(float(x), float(y)) for x, y in pts], align=None)


def hull2(*shapes):
    edges = []
    for s in shapes:
        edges += list(s.edges())
    return make_hull(edges)


def off2(face, amount, delta=False):
    """offset(delta=...) (miter, delta=True) or offset(r=...) (round)."""
    r = offset(face, amount, kind=Kind.INTERSECTION if delta else Kind.ARC)
    return r


def ext(face, h):
    return extrude(face, h)


def px(x0, x1, face):
    """px(x0,x1) children: 2D (Y,Z) profile extruded along X from x0 to x1."""
    return xf(ext(face, x1 - x0), tr(x0, 0, 0), rot(90, 0, 90))


def zext(y0, y1, face):
    """zext(y0,y1): (x,u) shape between depths d = y0..y1 (z = -y1 .. -y0)."""
    return xf(ext(face, y1 - y0), tr(0, 0, -y1))


def text2(t, size, halign="center"):
    al = {"center": Align.CENTER, "left": Align.MIN}[halign]
    return Text(t, font_size=size * P.FONT_SCALE, font=P.FONT, font_style=FontStyle.BOLD, align=(al, Align.CENTER))


# ---------------------------------------------------------------- booleans
def _flat(items):
    out = []
    for it in items:
        if it is None:
            continue
        if isinstance(it, (list, tuple)):
            out += _flat(it)
        else:
            out.append(it)
    return out


def union(*parts):
    ps = _flat(parts)
    r = ps[0]
    if len(ps) > 1:
        r = r.fuse(*ps[1:])
    return r


def diff(base, *tools):
    ts = _flat(tools)
    return base.cut(*ts) if ts else base


def inter(a, b):
    return a & b


# ---------------------------------------------------------------- 2D booleans (build123d operators keep the Sketch type)
def u2(*faces):
    fs = _flat(faces)
    r = fs[0]
    for f in fs[1:]:
        r = r + f
    return r


def d2(a, *tools):
    for t in _flat(tools):
        a = a - t
    return a


def i2(a, b):
    return a & b
