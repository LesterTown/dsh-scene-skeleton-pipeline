#!/usr/bin/env python3
"""Unity `.unitypackage` → GLB 批量转换器（本项目自带工具）。

把 Unity 资产包里的模型（FBX/OBJ/GLB）连同贴图导出成引擎就绪的 `.glb`：
  - 自动解包（含「包里套包」的嵌套 .unitypackage）
  - 抽出 FBX 与贴图（png/jpg/tga/psd/exr/bmp/hdr）
  - 在 Blender 里导入 FBX、按名字启发式重链贴图、去 Unity 自带的全黑顶点色
  - join 合并、应用变换、底部中心归原点、高度归一为 1.0
  - 贴图统一缩到 ≤ --max-texture（默认 1024）、导出 GLB

用法：
  python3 scripts/tools/unitypackage-to-glb.py <pkg.unitypackage> --out <dir>
        [--only REGEX] [--list] [--keep] [--max-texture 1024] [--blender PATH]

产物：<dir>/<模型名>.glb；每个模型底部中心在原点、高度 1.0，配合
`assetModelMapPath`（{ "type": "相对路径.glb" }）即可让流水线使用你自己的资产。

授权提醒：本工具只转换你本机已获授权的资产；转换出的模型不要随开源仓库再分发。
"""
import argparse
import json
import os
import re
import shutil
import subprocess
import sys
import tarfile
import tempfile
from pathlib import Path

MODEL_EXT = {'.fbx', '.obj', '.glb', '.gltf'}
TEX_EXT = {'.png', '.jpg', '.jpeg', '.tga', '.psd', '.exr', '.bmp', '.hdr'}

BLENDER_SCRIPT = r'''
import bpy, os, sys, glob, math, re
from mathutils import Vector

MAX_TEX = int(os.environ.get('UPKG_MAX_TEX', '1024'))
src_dir = os.environ['UPKG_SRC_DIR']
out_dir = os.environ['UPKG_OUT_DIR']
only = os.environ.get('UPKG_ONLY', '')

def norm(s):
    s = os.path.basename(str(s)).lower()
    s = re.sub(r'\.(psd|tga|png|jpg|jpeg|exr|bmp|hdr)$', '', s)
    s = re.sub(r'[^a-z0-9]+', '', s)
    return s

def find_textures():
    out = []
    for root, _, files in os.walk(src_dir):
        for f in files:
            if os.path.splitext(f)[1].lower() in {'.png', '.jpg', '.jpeg', '.tga', '.psd', '.exr', '.bmp', '.hdr'}:
                out.append(os.path.join(root, f))
    return out

TEXS = find_textures()
TEX_BY_NORM = {}
for t in TEXS:
    TEX_BY_NORM.setdefault(norm(t), t)
    stem = norm(os.path.splitext(t)[0])
    TEX_BY_NORM.setdefault(stem, t)

def best_tex(ref, want_normal=False):
    base = norm(ref)
    if not base:
        return None
    # 1) 完全同名
    if base in TEX_BY_NORM:
        return TEX_BY_NORM[base]
    # 2) 去掉前缀路径后按后缀匹配（Synty: PolygonCastle_Texture_01_A -> PolygonFantasyKingdom_Texture_01_A）
    m = re.search(r'texture(\d+)([a-c])$', base)
    if m:
        suffix = base[m.start():]
        for k, v in TEX_BY_NORM.items():
            if k.endswith(suffix) and (('normal' in k) == want_normal):
                return v
    # 3) 子串包含
    cands = [(len(k), v) for k, v in TEX_BY_NORM.items() if k and (k in base or base in k)]
    if cands:
        cands.sort(reverse=True)
        for _, v in cands:
            if ('normal' in norm(v)) == want_normal:
                return v
        return cands[0][1]
    return None

def ensure_image_node(material):
    nt = material.node_tree
    bsdf = next((n for n in nt.nodes if n.type == 'BSDF_PRINCIPLED'), None)
    if bsdf is None:
        return None
    link = next((l for l in nt.links if l.to_node == bsdf and l.to_socket.name == 'Base Color'), None)
    if link and link.from_node.type == 'TEX_IMAGE':
        return bsdf, link.from_node, nt
    tex = nt.nodes.new('ShaderNodeTexImage')
    nt.links.new(tex.outputs['Color'], bsdf.inputs['Base Color'])
    return bsdf, tex, nt

def remap_textures():
    for mat in bpy.data.materials:
        if not mat.use_nodes:
            continue
        nt = mat.node_tree
        bsdf = next((n for n in nt.nodes if n.type == 'BSDF_PRINCIPLED'), None)
        if bsdf is None:
            continue
        base_link = next((l for l in nt.links if l.to_node == bsdf and l.to_socket.name == 'Base Color'), None)
        ref = ''
        if base_link and base_link.from_node.type == 'TEX_IMAGE':
            ref = base_link.from_node.image.name if base_link.from_node.image else ''
        if not ref:
            for n in nt.nodes:
                if n.type == 'TEX_IMAGE' and n.image:
                    ref = n.image.name
                    break
        if not ref:
            continue
        path = best_tex(ref, want_normal=False)
        if not path:
            continue
        for n in [x for x in nt.nodes if x.type == 'TEX_IMAGE']:
            nt.nodes.remove(n)
        img = bpy.data.images.load(path, check_existing=True)
        if img.size[0] > MAX_TEX:
            img.scale(MAX_TEX, int(img.size[1] * MAX_TEX / img.size[0]))
        tex = nt.nodes.new('ShaderNodeTexImage')
        tex.image = img
        nt.links.new(tex.outputs['Color'], bsdf.inputs['Base Color'])
        if bsdf.inputs.get('Roughness') and not bsdf.inputs['Roughness'].is_linked:
            bsdf.inputs['Roughness'].default_value = 0.8
        npath = best_tex(ref, want_normal=True)
        if npath:
            nimg = bpy.data.images.load(npath, check_existing=True)
            nimg.colorspace_settings.name = 'Non-Color'
            ntex = nt.nodes.new('ShaderNodeTexImage')
            ntex.image = nimg
            nmap = nt.nodes.new('ShaderNodeNormalMap')
            nt.links.new(ntex.outputs['Color'], nmap.inputs['Color'])
            nt.links.new(nmap.outputs['Normal'], bsdf.inputs['Normal'])

def strip_vertex_colors(obj):
    try:
        for attr in list(obj.data.color_attributes):
            obj.data.color_attributes.remove(attr)
    except Exception:
        pass

def normalize_object(obj):
    bpy.context.view_layer.objects.active = obj
    bpy.ops.object.select_all(action='DESELECT')
    obj.select_set(True)
    bpy.ops.object.transform_apply(location=True, rotation=True, scale=True)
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

models = sorted(glob.glob(os.path.join(src_dir, '**', '*.fbx'), recursive=True) +
                glob.glob(os.path.join(src_dir, '**', '*.obj'), recursive=True))
if not models:
    print('UPKG_NO_MODEL')
    sys.exit(0)
if only:
    rx = re.compile(only, re.I)
    models = [m for m in models if rx.search(os.path.basename(m))]
done = 0
for path in models:
    name = os.path.splitext(os.path.basename(path))[0]
    if 'collision' in name.lower():
        continue
    bpy.ops.wm.read_factory_settings(use_empty=True)
    try:
        if path.lower().endswith('.fbx'):
            bpy.ops.import_scene.fbx(filepath=path)
        else:
            bpy.ops.wm.obj_import(filepath=path)
    except Exception as e:
        print('UPKG_IMPORT_FAIL', name, e)
        continue
    meshes = [o for o in bpy.context.selected_objects if o.type == 'MESH']
    if not meshes:
        meshes = [o for o in bpy.data.objects if o.type == 'MESH']
    if not meshes:
        continue
    remap_textures()
    bpy.ops.object.select_all(action='DESELECT')
    for o in meshes:
        o.select_set(True)
    bpy.context.view_layer.objects.active = meshes[0]
    bpy.ops.object.join()
    obj = bpy.context.active_object
    obj.name = name
    strip_vertex_colors(obj)
    normalize_object(obj)
    out_path = os.path.join(out_dir, name + '.glb')
    bpy.ops.object.select_all(action='SELECT')
    bpy.ops.export_scene.gltf(filepath=out_path, export_format='GLB', use_selection=True,
                              export_yup=True, export_apply=True, export_image_format='AUTO')
    print('UPKG_OK', name, os.path.getsize(out_path))
    done += 1
print('UPKG_DONE', done)
'''


def extract_all(pkg: Path, work: Path) -> Path:
    """把 unitypackage 解压到磁盘（一次解压，避免 gzip 随机访问的 O(n²) 开销）。"""
    raw = work / 'raw'
    raw.mkdir(exist_ok=True)
    with tarfile.open(pkg, 'r:gz') as tar:
        tar.extractall(raw)
    return raw


def read_pathnames(raw: Path, work: Path):
    """从解压目录读 pathname，返回 {Assets 相对路径: 资产文件}。"""
    mapping = {}
    for pathname_file in raw.glob('*/pathname'):
        guid = pathname_file.parent.name
        asset = pathname_file.parent / 'asset'
        if not asset.is_file():
            continue
        text = pathname_file.read_text('utf-8', 'replace')
        path = text.split('\x00')[0].split('\n')[0].strip()
        if not path:
            continue
        ext = os.path.splitext(path)[1]
        dest = work / (guid + ext)
        if not dest.exists():
            shutil.copyfile(asset, dest)
        mapping[path] = dest
    return mapping


def unwrap_nested(pkg: Path, work: Path) -> Path:
    """包里只有一个资产且本身是 .unitypackage 时解出内层。"""
    raw = extract_all(pkg, work)
    pathnames = list(raw.glob('*/pathname'))
    if len(pathnames) != 1:
        return pkg
    text = pathnames[0].read_text('utf-8', 'replace')
    path = text.split('\x00')[0].split('\n')[0].strip()
    if not path.lower().endswith('.unitypackage'):
        return pkg
    inner = work / (pathnames[0].parent.name + '.unitypackage')
    shutil.copyfile(pathnames[0].parent / 'asset', inner)
    print(f'解开嵌套包：{path}（{inner.stat().st_size} 字节）')
    return inner


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('package')
    ap.add_argument('--out', required=True)
    ap.add_argument('--only', default='')
    ap.add_argument('--list', action='store_true')
    ap.add_argument('--keep', action='store_true')
    ap.add_argument('--max-texture', type=int, default=1024)
    ap.add_argument('--blender', default=os.environ.get('DSH_BLENDER_EXE', '/Applications/Blender.app/Contents/MacOS/Blender'))
    args = ap.parse_args()

    pkg = Path(args.package).expanduser().resolve()
    out_dir = Path(args.out).expanduser().resolve()
    out_dir.mkdir(parents=True, exist_ok=True)
    work = Path(tempfile.mkdtemp(prefix='upkg-'))
    (work / 'outer').mkdir()
    (work / 'inner').mkdir()
    try:
        inner = unwrap_nested(pkg, work / 'outer')
        raw = extract_all(inner, work / 'inner')
        assets = read_pathnames(raw, work)
        models = [(p, f) for p, f in assets.items() if os.path.splitext(p)[1].lower() in MODEL_EXT]
        texs = [(p, f) for p, f in assets.items() if os.path.splitext(p)[1].lower() in TEX_EXT]
        if args.list:
            for p, _ in sorted(models):
                print(p)
            print(f'模型 {len(models)} 个，贴图 {len(texs)} 个')
            return 0
        if not models:
            print('该包里没有模型文件（.fbx/.obj/.glb）')
            return 1
        src = work / 'src'
        src.mkdir()
        used = set()
        for p, f in models + texs:
            name = os.path.basename(p)
            stem, ext = os.path.splitext(name)
            n = 1
            while name.lower() in used:
                n += 1
                name = f'{stem}_{n}{ext}'
            used.add(name.lower())
            shutil.copy(f, src / name)
        env = dict(os.environ, UPKG_SRC_DIR=str(src), UPKG_OUT_DIR=str(out_dir),
                   UPKG_ONLY=args.only, UPKG_MAX_TEX=str(args.max_texture))
        script = work / 'convert.py'
        script.write_text(BLENDER_SCRIPT)
        proc = subprocess.run([args.blender, '--background', '--factory-startup', '--python', str(script)],
                              env=env, capture_output=True, text=True)
        for line in proc.stdout.splitlines():
            if line.startswith('UPKG_'):
                print(line)
        if proc.returncode != 0:
            print(proc.stderr[-2000:])
            return proc.returncode
        return 0
    finally:
        if not args.keep:
            shutil.rmtree(work, ignore_errors=True)
        else:
            print('保留临时目录：', work)


if __name__ == '__main__':
    sys.exit(main())
