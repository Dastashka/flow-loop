"""Headless tests. Run:
blender -b --factory-startup --python-exit-code 1 -P tests/test_flow.py [-- --edgeflow <path to EdgeFlow source>]
"""
import importlib.util
import math
import sys
from pathlib import Path

import bmesh
import mathutils

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import flow_loop as fl

argv = sys.argv[sys.argv.index("--") + 1:] if "--" in sys.argv else []
EDGEFLOW = Path(argv[argv.index("--edgeflow") + 1]) if "--edgeflow" in argv else None


def cylinder(segments=16, caps=False):
    bm = bmesh.new()
    bmesh.ops.create_cone(bm, cap_ends=caps, segments=segments, radius1=1, radius2=1, depth=2)
    return bm


def test_capped_cylinder_same_as_open():
    bm = cylinder(caps=True)  # Blender's default cylinder: n-gon caps
    loop = fl.insert_loops(bm, [top_edge(bm)], cuts=1)
    fl.set_flow(loop)
    err = max(abs(1 - v.co.xy.length) for v in new_verts(loop))
    assert err < 0.007, err


def top_edge(bm):
    return next(e for e in bm.edges if all(v.co.z > 0.5 for v in e.verts))


def sphere():
    bm = bmesh.new()
    bmesh.ops.create_uvsphere(bm, u_segments=16, v_segments=8, radius=1)
    return bm


def equator_ring_edge(bm):
    # vertical edge just above the equator
    def meridian(a, b):
        return abs(a.x * b.y - a.y * b.x) < 1e-6 and a.xy.dot(b.xy) > 0
    return next(e for e in bm.edges
                if meridian(e.verts[0].co, e.verts[1].co) and -1e-6 < min(v.co.z for v in e.verts) < 1e-3)


def new_verts(edges):
    return {v for e in edges for v in e.verts}


def test_insert_counts():
    bm = cylinder()
    nv, ne = len(bm.verts), len(bm.edges)
    loop = fl.insert_loops(bm, [top_edge(bm)], cuts=3)
    # ring = 16 top edges? no: ring of a top edge runs top->bottom, 2 edges
    assert len(bm.verts) == nv + 3 * 2, len(bm.verts)
    assert len(loop) == 3, len(loop)
    assert len(bm.edges) == ne + 3 * 2 + 3, len(bm.edges)


def test_cylinder_flow_hits_circle():
    bm = cylinder()
    loop = fl.insert_loops(bm, [top_edge(bm)], cuts=1)
    plain = max(1 - v.co.xy.length for v in new_verts(loop))
    fl.set_flow(loop)
    err = max(abs(1 - v.co.xy.length) for v in new_verts(loop))
    print(f"cylinder radial error: plain {plain:.5f} -> flow {err:.5f}")
    assert plain > 0.015
    assert err < plain * 0.5, err  # EdgeFlow's default tension gives the same 0.0069


def test_sphere_flow_hits_sphere():
    bm = sphere()
    loop = fl.insert_loops(bm, [equator_ring_edge(bm)], cuts=1)
    plain = max(1 - v.co.length for v in new_verts(loop))
    fl.set_flow(loop)
    err = max(abs(1 - v.co.length) for v in new_verts(loop))
    print(f"sphere radial error: plain {plain:.5f} -> flow {err:.5f}")
    assert err < plain * 0.5, err


def test_order_independent():
    def run(reverse):
        bm = sphere()
        loop = fl.insert_loops(bm, [equator_ring_edge(bm)], cuts=3)
        fl.set_flow(loop[::-1] if reverse else loop, iterations=8)
        return sorted(tuple(round(c, 6) for c in v.co) for v in bm.verts)
    assert run(False) == run(True)


def l_strip(rows=3):
    """Strip bent 90 degrees: flat along -x, then up along +z at x=0. Returns bm, loop at x=-1, corner edges."""
    prof = [(-2, 0), (-1, 0), (0, 0), (0, 1), (0, 2)]
    bm = bmesh.new()
    g = [[bm.verts.new((x, y, z)) for y in range(rows)] for x, z in prof]
    for i in range(len(prof) - 1):
        for j in range(rows - 1):
            bm.faces.new((g[i][j], g[i + 1][j], g[i + 1][j + 1], g[i][j + 1]))
    edge = lambda a, b: bm.edges.get((a, b))
    loop = [edge(g[1][j], g[1][j + 1]) for j in range(rows - 1)]
    corner = [edge(g[2][j], g[2][j + 1]) for j in range(rows - 1)]
    return bm, loop, g[1]


def test_min_angle_keeps_flat_next_to_corner():
    bm, loop, col = l_strip()
    fl.set_flow(loop)
    assert abs(col[1].co.z) > 0.1, col[1].co  # plain flow bends toward the corner
    bm, loop, col = l_strip()
    fl.set_flow(loop, min_angle=100)
    assert max(abs(v.co.z) for v in col) < 1e-6


def test_sharp_edges_stop_flow():
    bm, loop, col = l_strip()
    for e in bm.edges:
        if all(abs(v.co.x) < 1e-6 and abs(v.co.z) < 1e-6 for v in e.verts):
            e.smooth = False  # Mark Sharp on the corner
    fl.set_flow(loop, use_sharp=True)
    assert max(abs(v.co.z) for v in col) < 1e-6


def test_blend_start_fades_in():
    bm, loop, col = l_strip(rows=5)
    fl.set_flow(loop, blend_start=2)
    z = {round(v.co.y): v.co.z for v in col}
    full = z[2]
    assert abs(full) > 0.1
    # start = end with the larger x+y+z, here y=4
    assert abs(z[4]) < 1e-9 and abs(z[3] - full / 2) < 1e-6 and abs(z[0] - full) < 1e-6, z


def arc_chain(angles):
    bm = bmesh.new()
    vs = [bm.verts.new((math.cos(math.radians(a)), math.sin(math.radians(a)), 0)) for a in angles]
    return bm, [bm.edges.new((a, b)) for a, b in zip(vs, vs[1:])], vs


def test_space_evenly_on_arc():
    bm, edges, vs = arc_chain([0, 10, 50, 60, 90])
    fl.space_evenly(edges)
    got = [math.degrees(math.atan2(v.co.y, v.co.x)) for v in vs]
    print("space evenly angles", [round(a, 2) for a in got], "radius", [round(v.co.length, 4) for v in vs])
    assert all(abs(a - e) < 2 for a, e in zip(got, [0, 22.5, 45, 67.5, 90])), got
    # 40 degree gap between input verts: a straight chord would sag ~5%, the curve stays within 3.5%
    assert all(abs(v.co.length - 1) < 0.035 for v in vs)


def test_straighten():
    bm, edges, vs = arc_chain([0, 10, 50, 60, 90])
    fl.straighten(edges)
    a, b = vs[0].co, vs[-1].co
    assert all((v.co - mathutils.geometry.intersect_point_line(v.co, a, b)[0]).length < 1e-6 for v in vs)
    fl.straighten(edges, even=True)
    gaps = [(p.co - q.co).length for p, q in zip(vs, vs[1:])]
    assert max(gaps) - min(gaps) < 1e-6, gaps


def test_remove_undoes_insert():
    for caps in (False, True):
        bm = cylinder(caps=caps)
        before = sorted(tuple(round(c, 6) for c in v.co) for v in bm.verts)
        nf = len(bm.faces)
        loop = fl.insert_loops(bm, [top_edge(bm)], cuts=1)
        fl.set_flow(loop)
        fl.remove_loops(bm, loop[:1])  # one edge is enough: the whole loop goes
        after = sorted(tuple(round(c, 6) for c in v.co) for v in bm.verts)
        assert before == after and len(bm.faces) == nf, (caps, len(bm.verts), len(bm.faces))


def test_remove_whole_ring_loop():
    bm = sphere()
    nv = len(bm.verts)
    loop = fl.insert_loops(bm, [equator_ring_edge(bm)], cuts=1)  # closed loop of 16
    fl.remove_loops(bm, loop[:1])
    assert len(bm.verts) == nv, len(bm.verts)


def test_triangle_edge_untouched():
    bm = bmesh.new()
    bmesh.ops.create_cone(bm, cap_ends=True, cap_tris=True, segments=8, radius1=1, radius2=1, depth=2)
    # spoke of the top fan: only triangles around it
    cap = next(e for e in bm.edges if all(v.co.z > 0.5 for v in e.verts) and any(v.co.xy.length < 1e-6 for v in e.verts))
    nv = len(bm.verts)
    assert fl.insert_loops(bm, [cap]) == [] and len(bm.verts) == nv


def test_mix_zero_is_noop():
    bm = cylinder()
    loop = fl.insert_loops(bm, [top_edge(bm)], cuts=1)
    before = [v.co.copy() for v in bm.verts]
    fl.set_flow(loop, mix=0.0)
    assert all((v.co - b).length < 1e-9 for v, b in zip(bm.verts, before))


def test_matches_edgeflow():
    if not EDGEFLOW:
        print("skip: no --edgeflow")
        return
    spec = importlib.util.spec_from_file_location("edgeflow_ref", EDGEFLOW / "__init__.py",
                                                  submodule_search_locations=[str(EDGEFLOW)])
    ef = importlib.util.module_from_spec(spec)
    sys.modules["edgeflow_ref"] = ef
    spec.loader.exec_module(ef)
    from edgeflow_ref import util as ef_util

    def capped():
        return cylinder(caps=True)
    for make, edge in ((cylinder, top_edge), (capped, top_edge), (sphere, equator_ring_edge)):
        ours, theirs = make(), make()
        loop = fl.insert_loops(ours, [edge(ours)], cuts=1)
        fl.set_flow(loop, iterations=1)
        loop2 = fl.insert_loops(theirs, [edge(theirs)], cuts=1)
        for el in ef_util.get_edgeloops(theirs, loop2):
            el.set_flow(tension=1.8, min_angle=0)
        diff = max((a.co - b.co).length for a, b in zip(ours.verts, theirs.verts))
        print(f"{make.__name__}: max diff vs EdgeFlow {diff:.2e}")
        assert diff < 1e-5, diff


tests = [f for n, f in sorted(globals().items()) if n.startswith("test_")]
for t in tests:
    t()
    print("ok", t.__name__)
print(f"ALL {len(tests)} PASSED")
