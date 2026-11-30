#!/usr/bin/env python3
"""生成项目自带的原创低模资产（不依赖任何外部素材）。

用法：
  blender --background --factory-startup --python scripts/tools/build-builtin-models.py -- [out_dir]

产物：<out_dir>/<type>.glb —— 每个模型底部中心在原点、高度归一为 1.0，
便于装配阶段按 plan.size 的 sy 等比缩放。几何由代码生成，版权归本项目（MIT）。
"""
import bpy, bmesh, math, os, sys
from mathutils import Vector

TYPES = ["column", "wall", "archway", "gatehouse", "platform", "stairs",
         "tree", "bush", "fountain", "bench", "lantern", "rock",
         "crate", "barrel", "statue", "planter", "table", "chair"]

MATS = {
    "stone": ((0.62, 0.60, 0.55, 1), 0.85, 0.0),
    "stone_dark": ((0.42, 0.41, 0.38, 1), 0.9, 0.0),
    "wood": ((0.42, 0.28, 0.16, 1), 0.8, 0.0),
    "wood_dark": ((0.26, 0.17, 0.10, 1), 0.85, 0.0),
    "trunk": ((0.30, 0.20, 0.12, 1), 0.9, 0.0),
    "leaf": ((0.22, 0.45, 0.20, 1), 0.72, 0.0),
    "leaf_dark": ((0.16, 0.34, 0.16, 1), 0.75, 0.0),
    "metal": ((0.35, 0.36, 0.38, 1), 0.45, 0.6),
    "water": ((0.18, 0.36, 0.46, 1), 0.15, 0.0),
    "roof": ((0.46, 0.20, 0.16, 1), 0.8, 0.0),
    "soil": ((0.28, 0.22, 0.16, 1), 0.95, 0.0),
    "flower_a": ((0.78, 0.42, 0.30, 1), 0.7, 0.0),
    "flower_b": ((0.78, 0.70, 0.30, 1), 0.7, 0.0),
}


def clear():
    bpy.ops.wm.read_factory_settings(use_empty=True)


def material(name):
    key = "BM_" + name
    m = bpy.data.materials.get(key)
    if m:
        return m
    color, rough, metal = MATS[name]
    m = bpy.data.materials.new(key)
    m.use_nodes = True
    b = m.node_tree.nodes.get("Principled BSDF")
    b.inputs["Base Color"].default_value = color
    b.inputs["Roughness"].default_value = rough
    b.inputs["Metallic"].default_value = metal
    return m


def bevel(o, width=0.015):
    if width <= 0:
        return o
    m = o.modifiers.new("bev", "BEVEL")
    m.width = width
    m.segments = 2
    bpy.ops.object.modifier_apply(modifier=m.name)
    return o


def box(size, loc, mat, name="box", bv=0.015):
    bpy.ops.mesh.primitive_cube_add(size=1, location=loc)
    o = bpy.context.active_object
    o.name = name
    o.scale = size
    bpy.ops.object.transform_apply(scale=True)
    bevel(o, bv)
    o.data.materials.append(material(mat))
    return o


def cyl(r, depth, loc, mat, verts=16, name="cyl", rot=(0, 0, 0)):
    bpy.ops.mesh.primitive_cylinder_add(radius=r, depth=depth, vertices=verts, location=loc, rotation=rot)
    o = bpy.context.active_object
    o.name = name
    bevel(o, 0.01)
    o.data.materials.append(material(mat))
    return o


def cone(r1, r2, depth, loc, mat, verts=12, name="cone", rot=(0, 0, 0)):
    bpy.ops.mesh.primitive_cone_add(radius1=r1, radius2=r2, depth=depth, vertices=verts, location=loc, rotation=rot)
    o = bpy.context.active_object
    o.name = name
    o.data.materials.append(material(mat))
    return o


def sphere(r, loc, mat, name="sph"):
    bpy.ops.mesh.primitive_ico_sphere_add(radius=r, subdivisions=1, location=loc)
    o = bpy.context.active_object
    o.name = name
    o.data.materials.append(material(mat))
    return o


def arch_arc(major, minor, loc, mat, name="arc", seg=14):
    mesh = bpy.data.meshes.new(name)
    bm = bmesh.new()
    ring = 8
    for i in range(seg + 1):
        a = -math.pi / 2 + math.pi * i / seg
        cx, cz = math.cos(a) * major, math.sin(a) * major
        for j in range(ring):
            b = 2 * math.pi * j / ring
            bm.verts.new((cx + math.cos(b) * minor * math.cos(a),
                          math.sin(b) * minor,
                          cz + math.cos(b) * minor * math.sin(a)))
    bm.verts.ensure_lookup_table()
    for i in range(seg):
        for j in range(ring):
            a0, a1 = i * ring + j, i * ring + (j + 1) % ring
            b0, b1 = (i + 1) * ring + j, (i + 1) * ring + (j + 1) % ring
            bm.faces.new((bm.verts[a0], bm.verts[a1], bm.verts[b1], bm.verts[b0]))
    bm.to_mesh(mesh)
    bm.free()
    o = bpy.data.objects.new(name, mesh)
    bpy.context.collection.objects.link(o)
    o.location = loc
    o.rotation_euler = (math.pi / 2, 0, 0)
    o.data.materials.append(material(mat))
    return o


def join(parts, name):
    bpy.ops.object.select_all(action='DESELECT')
    for o in parts:
        o.select_set(True)
    bpy.context.view_layer.objects.active = parts[0]
    bpy.ops.object.join()
    o = bpy.context.active_object
    o.name = name
    return o


def build(t):
    if t == "column":
        return [box((0.44, 0.44, 0.10), (0, 0, 0.05), "stone", "base"),
                cyl(0.16, 0.80, (0, 0, 0.50), "stone", 12, "shaft"),
                box((0.46, 0.46, 0.12), (0, 0, 0.96), "stone_dark", "cap")]
    if t == "wall":
        return [box((1.0, 0.18, 0.62), (0, 0, 0.31), "stone", "body"),
                box((1.06, 0.24, 0.08), (0, 0, 0.66), "stone_dark", "cap"),
                box((1.02, 0.20, 0.06), (0, 0, 0.02), "stone_dark", "foot")]
    if t == "archway":
        return [box((0.22, 0.30, 0.70), (-0.40, 0, 0.35), "stone", "pL"),
                box((0.22, 0.30, 0.70), (0.40, 0, 0.35), "stone", "pR"),
                arch_arc(0.40, 0.11, (0, 0, 0.70), "stone_dark")]
    if t == "gatehouse":
        return [box((0.72, 0.62, 0.62), (0, 0, 0.31), "stone", "body"),
                box((0.30, 0.06, 0.44), (0, 0.32, 0.22), "wood_dark", "door"),
                box((0.76, 0.66, 0.05), (0, 0, 0.63), "stone_dark", "cornice"),
                cone(0.52, 0.10, 0.34, (0, 0, 0.79), "roof", 4, "roof", (0, 0, math.pi / 4))]
    if t == "platform":
        return [box((1.0, 1.0, 0.12), (0, 0, 0.06), "stone", "deck"),
                box((1.04, 1.04, 0.05), (0, 0, 0.125), "stone_dark", "trim")]
    if t == "stairs":
        return [box((1.0, 0.18, 0.12), (0, -0.41 + i * 0.18, 0.06 + i * 0.12), "stone", f"s{i}") for i in range(5)]
    if t == "tree":
        return [cyl(0.09, 0.52, (0, 0, 0.26), "trunk", 8, "trunk"),
                sphere(0.30, (0, 0, 0.66), "leaf", "c1"),
                sphere(0.22, (0.16, 0.10, 0.52), "leaf_dark", "c2"),
                sphere(0.20, (-0.15, -0.08, 0.56), "leaf", "c3"),
                sphere(0.17, (0.02, 0.02, 0.84), "leaf", "c4")]
    if t == "bush":
        return [sphere(0.26, (0, 0, 0.24), "leaf", "b1"),
                sphere(0.19, (0.18, 0.06, 0.18), "leaf_dark", "b2"),
                sphere(0.17, (-0.16, -0.05, 0.20), "leaf", "b3"),
                sphere(0.14, (0.02, -0.14, 0.16), "leaf_dark", "b4")]
    if t == "fountain":
        return [cyl(0.46, 0.16, (0, 0, 0.08), "stone", 20, "basin"),
                cyl(0.38, 0.06, (0, 0, 0.15), "water", 20, "water"),
                cyl(0.08, 0.42, (0, 0, 0.30), "stone_dark", 12, "pillar"),
                cyl(0.20, 0.06, (0, 0, 0.52), "stone", 14, "bowl"),
                sphere(0.07, (0, 0, 0.58), "water", "jet")]
    if t == "bench":
        return [box((0.96, 0.26, 0.06), (0, 0, 0.28), "wood", "seat"),
                box((0.96, 0.05, 0.24), (0, -0.11, 0.42), "wood", "back"),
                box((0.07, 0.22, 0.26), (-0.40, 0, 0.13), "wood_dark", "legL"),
                box((0.07, 0.22, 0.26), (0.40, 0, 0.13), "wood_dark", "legR")]
    if t == "lantern":
        return [box((0.16, 0.16, 0.05), (0, 0, 0.025), "stone_dark", "foot"),
                cyl(0.045, 0.62, (0, 0, 0.34), "metal", 8, "post"),
                box((0.20, 0.20, 0.16), (0, 0, 0.72), "metal", "lamp"),
                cone(0.16, 0.02, 0.12, (0, 0, 0.85), "metal", 4, "cap"),
                sphere(0.05, (0, 0, 0.72), "flower_b", "glow")]
    if t == "rock":
        return [sphere(0.30, (0, 0, 0.20), "stone_dark", "r1"),
                sphere(0.18, (0.22, 0.06, 0.12), "stone", "r2"),
                sphere(0.14, (-0.18, -0.08, 0.10), "stone", "r3")]
    if t == "crate":
        return [box((0.52, 0.52, 0.52), (0, 0, 0.26), "wood", "body"),
                box((0.56, 0.06, 0.06), (0, 0, 0.49), "wood_dark", "b1"),
                box((0.56, 0.06, 0.06), (0, 0, 0.03), "wood_dark", "b2"),
                box((0.06, 0.56, 0.06), (0, 0, 0.49), "wood_dark", "b3"),
                box((0.06, 0.56, 0.06), (0, 0, 0.03), "wood_dark", "b4")]
    if t == "barrel":
        return [cyl(0.26, 0.56, (0, 0, 0.28), "wood", 16, "body"),
                cyl(0.28, 0.06, (0, 0, 0.10), "metal", 16, "h1"),
                cyl(0.28, 0.06, (0, 0, 0.46), "metal", 16, "h2"),
                cyl(0.24, 0.04, (0, 0, 0.56), "wood_dark", 16, "top")]
    if t == "statue":
        return [box((0.40, 0.40, 0.14), (0, 0, 0.07), "stone_dark", "base"),
                box((0.30, 0.30, 0.10), (0, 0, 0.19), "stone", "ped"),
                cyl(0.09, 0.34, (0, 0, 0.41), "stone", 10, "body"),
                sphere(0.085, (0, 0, 0.62), "stone", "head"),
                box((0.24, 0.06, 0.06), (0, 0, 0.52), "stone", "arms")]
    if t == "planter":
        return [box((0.56, 0.56, 0.22), (0, 0, 0.11), "wood", "box"),
                box((0.48, 0.48, 0.05), (0, 0, 0.235), "soil", "soil"),
                sphere(0.10, (0.12, 0.10, 0.32), "flower_a", "f1"),
                sphere(0.09, (-0.12, -0.06, 0.31), "flower_b", "f2"),
                sphere(0.08, (0.02, -0.16, 0.33), "leaf", "f3")]
    if t == "table":
        return [box((0.90, 0.60, 0.06), (0, 0, 0.50), "wood", "top")] + [
            box((0.07, 0.07, 0.48), (sx * 0.38, sy * 0.24, 0.24), "wood_dark", f"l{i}")
            for i, (sx, sy) in enumerate([(-1, -1), (1, -1), (-1, 1), (1, 1)])]
    if t == "chair":
        return [box((0.34, 0.34, 0.05), (0, 0, 0.31), "wood", "seat"),
                box((0.34, 0.05, 0.30), (0, -0.15, 0.47), "wood", "back")] + [
            box((0.05, 0.05, 0.31), (sx * 0.14, sy * 0.14, 0.155), "wood_dark", f"l{i}")
            for i, (sx, sy) in enumerate([(-1, -1), (1, -1), (-1, 1), (1, 1)])]
    raise SystemExit(f"unknown type {t}")


def export_type(t, out_dir):
    clear()
    obj = join(build(t), t)
    bpy.context.view_layer.update()
    pts = [obj.matrix_world @ Vector(c) for c in obj.bound_box]
    h = max(p.z for p in pts) - min(p.z for p in pts)
    s = 1.0 / h if h > 1e-6 else 1.0
    obj.scale = (s, s, s)
    bpy.ops.object.transform_apply(scale=True)
    bpy.context.view_layer.update()
    pts = [obj.matrix_world @ Vector(c) for c in obj.bound_box]
    obj.location = (-(min(p.x for p in pts) + max(p.x for p in pts)) / 2,
                    -(min(p.y for p in pts) + max(p.y for p in pts)) / 2,
                    -min(p.z for p in pts))
    bpy.ops.object.transform_apply(location=True, rotation=True, scale=True)
    path = os.path.join(out_dir, t + ".glb")
    bpy.ops.object.select_all(action='SELECT')
    bpy.ops.export_scene.gltf(filepath=path, export_format='GLB', use_selection=True,
                              export_yup=True, export_apply=True)
    print(f"BUILT {t}: {os.path.getsize(path)} bytes")
    return os.path.getsize(path)


def main():
    argv = sys.argv[sys.argv.index("--") + 1:] if "--" in sys.argv else []
    out = os.path.abspath(argv[0] if argv else os.path.join(os.path.dirname(__file__), "..", "..", "assets", "builtin"))
    os.makedirs(out, exist_ok=True)
    total = sum(export_type(t, out) for t in TYPES)
    print(f"BUILTIN_DONE {len(TYPES)} models, {total} bytes -> {out}")


if __name__ == "__main__":
    main()
