# SPDX-License-Identifier: GPL-3.0-or-later
# Flow Loop: insert edge loops that follow the surface curvature.
# The flow math is a port of set_edge_flow from EdgeFlow by Benjamin Sauder (GPL-3.0),
# https://github.com/BenjaminSauder/EdgeFlow. Inspired by Neltulz Edge Curve Plus.

import bmesh
import bpy
from bpy.props import FloatProperty, IntProperty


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


def _beyond(p, v):
    """Vertex that continues the line v -> p straight on through p, or None at boundaries and poles."""
    e = next(e for e in p.link_edges if v in e.verts)
    faces = set(e.link_faces)
    straight = [o for o in p.link_edges if o is not e and not faces & set(o.link_faces)]
    return straight[0].other_vert(p) if len(straight) == 1 else None


def set_flow(edges, tension=180, iterations=8, mix=1.0):
    """Move the verts of `edges` onto the cubic curve through their neighbours across the loop."""
    loop = set(edges)
    verts = {v for e in edges for v in e.verts}
    start = {v: v.co.copy() for v in verts}
    k = (1 + tension / 100) / 16  # Hermite at mu=0.5, bias 0, EdgeFlow's tension sign
    for _ in range(iterations):
        new = {}
        for v in verts:
            cross = [e.other_vert(v) for e in v.link_edges if e not in loop]
            if len(cross) != 2:
                continue
            a, b = cross[0].co, cross[1].co
            p1, p4 = _beyond(cross[0], v), _beyond(cross[1], v)
            p1 = p1.co if p1 else 2 * a - b
            p4 = p4.co if p4 else 2 * b - a
            if (p1 - a).length < 1e-9 or (p4 - b).length < 1e-9:
                continue
            d = (a - b).length / 2  # same reach on both sides, so long edges don't skew the curve
            p1 = a + d * (p1 - a).normalized()
            p4 = b + d * (p4 - b).normalized()
            new[v] = (a + b) / 2 + k * ((b - p1) - (p4 - a))
        for v, co in new.items():  # all at once: the result doesn't depend on vertex order, so mirrored meshes stay mirrored
            v.co = co
    for v in verts:
        v.co = start[v].lerp(v.co, mix)


class _Flow:
    bl_options = {"REGISTER", "UNDO"}

    tension: IntProperty(name="Tension", default=180, min=-500, max=500,
                         description="Strength of the curvature")
    iterations: IntProperty(name="Iterations", default=8, min=1, soft_max=32,
                            description="How often the flow is repeated; neighbouring loops need a few")
    mix: FloatProperty(name="Mix", default=1.0, min=0.0, max=1.0, subtype="FACTOR",
                       description="Blend between the plain and the curved position")

    @classmethod
    def poll(cls, context):
        return context.mode == "EDIT_MESH"

    def execute(self, context):
        for ob in context.objects_in_mode_unique_data:
            bm = bmesh.from_edit_mesh(ob.data)
            edges = [e for e in bm.edges if e.select]
            if edges:
                set_flow(self.loop_edges(bm, edges), self.tension, self.iterations, self.mix)
                bm.normal_update()
                bmesh.update_edit_mesh(ob.data)
        return {"FINISHED"}


class MESH_OT_flow_loop_insert(_Flow, bpy.types.Operator):
    """Insert edge loops across the selected edges and curve them to the surface"""
    bl_idname = "mesh.flow_loop_insert"
    bl_label = "Insert Flow Loop"

    cuts: IntProperty(name="Number of Cuts", default=1, min=1, soft_max=16)

    def loop_edges(self, bm, edges):
        loop = insert_loops(bm, edges, self.cuts)
        if not loop:
            return loop
        for seq in (bm.verts, bm.edges, bm.faces):
            for x in seq:
                x.select = False
        for e in loop:
            e.select_set(True)
        return loop


class MESH_OT_flow_loop_set_flow(_Flow, bpy.types.Operator):
    """Curve the selected edge loops to the surface around them"""
    bl_idname = "mesh.flow_loop_set_flow"
    bl_label = "Set Flow"

    def loop_edges(self, bm, edges):
        return edges


classes = (MESH_OT_flow_loop_insert, MESH_OT_flow_loop_set_flow)
menus = (bpy.types.VIEW3D_MT_edit_mesh_edges, bpy.types.VIEW3D_MT_edit_mesh_context_menu)
keymaps = []


def menu(self, context):
    self.layout.separator()
    self.layout.operator(MESH_OT_flow_loop_insert.bl_idname)
    self.layout.operator(MESH_OT_flow_loop_set_flow.bl_idname)


def register():
    for c in classes:
        bpy.utils.register_class(c)
    for m in menus:
        m.append(menu)
    kc = bpy.context.window_manager.keyconfigs.addon
    if kc:  # None in background mode
        km = kc.keymaps.new("Mesh", space_type="EMPTY")
        keymaps.append((km, km.keymap_items.new(MESH_OT_flow_loop_insert.bl_idname, "E", "PRESS", shift=True, alt=True)))


def unregister():
    for km, kmi in keymaps:
        km.keymap_items.remove(kmi)
    keymaps.clear()
    for m in menus:
        m.remove(menu)
    for c in reversed(classes):
        bpy.utils.unregister_class(c)
