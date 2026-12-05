# SPDX-License-Identifier: GPL-3.0-or-later
# Flow Loop: insert edge loops that follow the surface curvature.
# The flow math is a port of set_edge_flow from EdgeFlow by Benjamin Sauder (GPL-3.0),
# https://github.com/BenjaminSauder/EdgeFlow. Inspired by Neltulz Edge Curve Plus.

import math

import bmesh
import bpy
from bpy.props import BoolProperty, FloatProperty, IntProperty
from mathutils.geometry import intersect_point_line


def _ring(edge):
    """Edge ring through quads, the same ring Loop Cut uses."""
    ring = {edge}
    for corner in edge.link_loops:
        while len(corner.face.verts) == 4:
            corner = corner.link_loop_next.link_loop_next
            if corner.edge in ring:
                break
            ring.add(corner.edge)
            corner = corner.link_loop_radial_next  # at a boundary this is itself, so the walk turns back and stops
    return ring


def insert_loops(bm, edges, cuts=1):
    """Cut `cuts` loops across the rings of `edges`. Returns the new loop edges."""
    ring = set().union(*(r for r in map(_ring, edges) if len(r) > 1))  # no quad ring: leave it, like Loop Cut
    if not ring:
        return []
    res = bmesh.ops.subdivide_edges(bm, edges=list(ring), cuts=cuts, use_grid_fill=True)
    return [e for e in res["geom_inner"] if isinstance(e, bmesh.types.BMEdge)]


def _chains(edges):
    """Ordered vertex chains of the edges: [(verts, cyclic)]. Branching verts split chains.
    An open chain starts at the end with the larger x+y+z, so start/end stay put while you work."""
    adj = {}
    for e in edges:
        a, b = e.verts
        adj.setdefault(a, []).append(b)
        adj.setdefault(b, []).append(a)
    seen, out = set(), []
    for start in sorted(adj, key=lambda v: len(adj[v])):  # chain ends (one neighbour) first
        if start in seen or len(adj[start]) > 2:
            continue
        chain = [start]
        seen.add(start)
        while True:
            nxt = [n for n in adj[chain[-1]] if n not in seen and len(adj[n]) <= 2]
            if not nxt:
                break
            chain.append(nxt[0])
            seen.add(nxt[0])
        if len(chain) < 2:
            continue
        cyclic = len(chain) > 2 and chain[0] in adj[chain[-1]]
        if not cyclic and sum(chain[0].co) < sum(chain[-1].co):
            chain.reverse()
        out.append((chain, cyclic))
    return out


def _smoothstep(x):
    return x * x * (3 - 2 * x)


def _straight(e, p):
    """Edge that continues e straight on through its vert p, or None at boundaries and poles."""
    quads = {f for f in e.link_faces if len(f.verts) == 4}  # quads only: the rim of an n-gon cap still continues
    straight = [o for o in p.link_edges if o is not e and not quads & set(o.link_faces)]
    return straight[0] if len(straight) == 1 else None


def _beyond(p, v, use_sharp):
    """Vertex that continues the line v -> p straight on through p.
    None at boundaries, poles, and (use_sharp) where the flow runs into a sharp edge."""
    e = next(e for e in p.link_edges if v in e.verts)
    if use_sharp and e.smooth and any(not o.smooth for o in p.link_edges):
        return None
    s = _straight(e, p)
    return s.other_vert(p) if s else None


def _edge_loop(edge):
    """The whole edge loop through edge, the same loop Alt+click selects."""
    loop = {edge}
    for p in edge.verts:
        e = edge
        while len(p.link_edges) in (3, 4):
            e = _straight(e, p)
            if e is None or e in loop:
                break
            loop.add(e)
            p = e.other_vert(p)
    return loop


def remove_loops(bm, edges):
    """Dissolve the whole loops through edges; the faces around them merge back."""
    loops = set().union(*map(_edge_loop, edges))
    bmesh.ops.dissolve_edges(bm, edges=list(loops), use_verts=True)


def _control(p, a, b, v, min_angle):
    """Outer control point beyond a (away from b): the next vertex, or a straight extension."""
    if p is None:
        return 2 * a - b
    if min_angle and (p.co - a).angle(v.co - a, math.pi) < min_angle:
        return a - (b - a) * 0.5  # sharp turn: ignore it
    return p.co


def set_flow(edges, tension=180, iterations=8, mix=1.0, min_angle=0, use_sharp=False, blend_start=0, blend_end=0):
    """Move the verts of `edges` onto the cubic curve through their neighbours across the loop.
    min_angle in degrees; blend_* in verts from each end of open loops."""
    loop = set(edges)
    verts = {v for e in edges for v in e.verts}
    start = {v: v.co.copy() for v in verts}
    k = (1 + tension / 100) / 16  # Hermite at mu=0.5, bias 0, EdgeFlow's tension sign
    min_angle = math.radians(min_angle)
    for _ in range(iterations):
        new = {}
        for v in verts:
            cross = [e.other_vert(v) for e in v.link_edges if e not in loop]
            if len(cross) != 2:
                continue
            a, b = cross[0].co, cross[1].co
            p1 = _control(_beyond(cross[0], v, use_sharp), a, b, v, min_angle)
            p4 = _control(_beyond(cross[1], v, use_sharp), b, a, v, min_angle)
            if (p1 - a).length < 1e-9 or (p4 - b).length < 1e-9:
                continue
            d = (a - b).length / 2  # same reach on both sides, so long edges don't skew the curve
            p1 = a + d * (p1 - a).normalized()
            p4 = b + d * (p4 - b).normalized()
            new[v] = (a + b) / 2 + k * ((b - p1) - (p4 - a))
        for v, co in new.items():  # all at once: the result doesn't depend on vertex order, so mirrored meshes stay mirrored
            v.co = co
    weight = dict.fromkeys(verts, 1.0)
    for chain, cyclic in _chains(edges):
        if cyclic:
            continue
        for n, ordered in ((blend_start, chain), (blend_end, chain[::-1])):
            for i, v in enumerate(ordered[:n]):
                weight[v] = min(weight[v], _smoothstep(i / n))
    for v in verts:
        v.co = start[v].lerp(v.co, mix * weight[v])


def _catmull(pts, cyclic, steps=16):
    """Dense points on the centripetal Catmull-Rom curve through pts (closed if cyclic).
    Centripetal, so uneven spacing doesn't make it sag or loop."""
    n = len(pts)

    def at(i):
        if cyclic:
            return pts[i % n]
        if i < 0:
            return 2 * pts[0] - pts[1]
        if i >= n:
            return 2 * pts[-1] - pts[-2]
        return pts[i]

    out = []
    for i in range(n if cyclic else n - 1):
        p = (at(i - 1), at(i), at(i + 1), at(i + 2))
        t = [0.0]
        for a, b in zip(p, p[1:]):
            t.append(t[-1] + max((b - a).length ** 0.5, 1e-9))
        for s in range(steps):  # Barry-Goldman pyramid between p[1] and p[2]
            u = t[1] + (t[2] - t[1]) * s / steps
            a = [p[j].lerp(p[j + 1], (u - t[j]) / (t[j + 1] - t[j])) for j in range(3)]
            b = [a[j].lerp(a[j + 1], (u - t[j]) / (t[j + 2] - t[j])) for j in range(2)]
            out.append(b[0].lerp(b[1], (u - t[1]) / (t[2] - t[1])))
    out.append(pts[0] if cyclic else pts[-1])
    return out


def space_evenly(edges, mix=1.0):
    """Even spacing along the curve through each loop; open loops keep their ends."""
    for chain, cyclic in _chains(edges):
        dense = _catmull([v.co.copy() for v in chain], cyclic)
        seg = [(p - q).length for p, q in zip(dense, dense[1:])]
        step = sum(seg) / (len(chain) if cyclic else len(chain) - 1)
        i, walked = 0, 0.0
        for k, v in enumerate(chain[1:] if cyclic else chain[1:-1], 1):
            target = k * step
            while i < len(seg) - 1 and walked + seg[i] < target:
                walked += seg[i]
                i += 1
            co = dense[i].lerp(dense[i + 1], (target - walked) / seg[i] if seg[i] else 0)
            v.co = v.co.lerp(co, mix)


def straighten(edges, even=False, mix=1.0):
    """Put open loops on the line between their ends."""
    for chain, cyclic in _chains(edges):
        if cyclic:
            continue
        a, b = chain[0].co.copy(), chain[-1].co.copy()
        for i, v in enumerate(chain[1:-1], 1):
            co = a.lerp(b, i / (len(chain) - 1)) if even else intersect_point_line(v.co, a, b)[0]
            v.co = v.co.lerp(co, mix)


class _Op:
    bl_options = {"REGISTER", "UNDO"}

    @classmethod
    def poll(cls, context):
        return context.mode == "EDIT_MESH"

    def execute(self, context):
        for ob in context.objects_in_mode_unique_data:
            bm = bmesh.from_edit_mesh(ob.data)
            edges = [e for e in bm.edges if e.select]
            if edges:
                self.apply(bm, edges)
                bm.normal_update()
                bmesh.update_edit_mesh(ob.data)
        return {"FINISHED"}


class _Mixed(_Op):
    mix: FloatProperty(name="Mix", default=1.0, min=0.0, max=1.0, subtype="FACTOR",
                       description="Blend between the old and the new position")


class _Flow(_Mixed):
    tension: IntProperty(name="Tension", default=180, min=-500, max=500,
                         description="Strength of the curvature")
    iterations: IntProperty(name="Iterations", default=8, min=1, soft_max=32,
                            description="How often the flow is repeated; neighbouring loops need a few")
    min_angle: IntProperty(name="Min Angle", default=0, min=0, max=180, subtype="FACTOR",
                           description="Turns sharper than this (in degrees) next to the loop are ignored, so hard corners don't bulge it; 0 = off")
    use_sharp: BoolProperty(name="Stop at Sharp", default=True,
                            description="Don't curve across edges marked Sharp")
    blend_start: IntProperty(name="Blend Start", default=0, min=0,
                             description="Fade the curvature in over this many verts from the start of an open loop")
    blend_end: IntProperty(name="Blend End", default=0, min=0,
                           description="Fade the curvature out over this many verts at the end of an open loop")

    def flow(self, edges):
        set_flow(edges, self.tension, self.iterations, self.mix, self.min_angle, self.use_sharp,
                 self.blend_start, self.blend_end)


class MESH_OT_flow_loop_insert(_Flow, bpy.types.Operator):
    """Insert edge loops across the selected edges and curve them to the surface"""
    bl_idname = "mesh.flow_loop_insert"
    bl_label = "Insert Flow Loop"

    cuts: IntProperty(name="Number of Cuts", default=1, min=1, soft_max=16)

    def apply(self, bm, edges):
        loop = insert_loops(bm, edges, self.cuts)
        if not loop:
            return
        for seq in (bm.verts, bm.edges, bm.faces):
            for x in seq:
                x.select = False
        for e in loop:
            e.select_set(True)
        self.flow(loop)


class MESH_OT_flow_loop_set_flow(_Flow, bpy.types.Operator):
    """Curve the selected edge loops to the surface around them"""
    bl_idname = "mesh.flow_loop_set_flow"
    bl_label = "Set Flow"

    def apply(self, bm, edges):
        self.flow(edges)


class MESH_OT_flow_loop_remove(_Op, bpy.types.Operator):
    """Remove the whole edge loops through the selected edges"""
    bl_idname = "mesh.flow_loop_remove"
    bl_label = "Remove Loop"

    def apply(self, bm, edges):
        remove_loops(bm, edges)


class MESH_OT_flow_loop_space_evenly(_Mixed, bpy.types.Operator):
    """Space the verts of the selected loops evenly along their curve"""
    bl_idname = "mesh.flow_loop_space_evenly"
    bl_label = "Space Evenly"

    def apply(self, bm, edges):
        space_evenly(edges, self.mix)


class MESH_OT_flow_loop_straighten(_Mixed, bpy.types.Operator):
    """Straighten the selected open loops between their end verts"""
    bl_idname = "mesh.flow_loop_straighten"
    bl_label = "Straighten"

    even: BoolProperty(name="Space Evenly", default=False)

    def apply(self, bm, edges):
        straighten(edges, self.even, self.mix)


classes = (MESH_OT_flow_loop_insert, MESH_OT_flow_loop_remove, MESH_OT_flow_loop_set_flow,
           MESH_OT_flow_loop_space_evenly, MESH_OT_flow_loop_straighten)
menus = (bpy.types.VIEW3D_MT_edit_mesh_edges, bpy.types.VIEW3D_MT_edit_mesh_context_menu)
keymaps = []


def menu(self, context):
    self.layout.separator()
    for c in classes:
        self.layout.operator(c.bl_idname)


def register():
    for c in classes:
        bpy.utils.register_class(c)
    for m in menus:
        m.append(menu)
    kc = bpy.context.window_manager.keyconfigs.addon
    if kc:  # None in background mode
        km = kc.keymaps.new("Mesh", space_type="EMPTY")
        keymaps.append((km, km.keymap_items.new(MESH_OT_flow_loop_insert.bl_idname, "E", "PRESS", shift=True, alt=True)))
        keymaps.append((km, km.keymap_items.new(MESH_OT_flow_loop_remove.bl_idname, "E", "PRESS", shift=True, alt=True, ctrl=True)))


def unregister():
    for km, kmi in keymaps:
        km.keymap_items.remove(kmi)
    keymaps.clear()
    for m in menus:
        m.remove(menu)
    for c in reversed(classes):
        bpy.utils.unregister_class(c)
