"""Build the local demonstration bearing from solid geometry. Requires cadquery==2.8.0."""
import json
import struct
from pathlib import Path

import cadquery as cq
import numpy as np

out = Path(__file__).resolve().parents[2] / "frontend/public/models"
out.mkdir(exist_ok=True, parents=True)
assembly = cq.Assembly(name="Pillow block 50")
parts = []
wp = cq.Workplane


def add(name, model, finish):
    shape = model.val()
    assert shape.isValid() and shape.Volume() > 0
    assembly.add(shape, name=f"item-{len(parts):02}")
    parts.append((name, shape, finish))


def cylinder(radius, depth):
    return wp("XZ", origin=(0, depth / 2, 62)).circle(radius).extrude(depth)


# The casting and foot are a single solid. Front faces look towards -Y.
relief = (wp("XY").box(96, 70, 9).edges("|Y").fillet(3.5))
foot = (wp("XY").box(180, 64, 16, centered=(True, True, False))
        .edges("|Z").fillet(8).edges("not |Z").fillet(1.4).cut(relief)
        .faces(">Z").workplane().pushPoints([(-70, 0), (70, 0)]).hole(14))
arch = (wp("XZ", origin=(0, 20, 0)).moveTo(-50, 14).lineTo(-50, 62)
        .threePointArc((0, 112), (50, 62)).lineTo(50, 14)
        .close().extrude(40).edges("not |Y").fillet(3.8))
rib = (wp("XZ", origin=(0, 4, 0)).moveTo(41, 15).lineTo(65, 15)
       .lineTo(48, 59).lineTo(41, 59).close().extrude(8)
       .edges("not |Y").fillet(1.6))
# Two pairs of webs flank the socket bolts without obscuring their heads.
for dx in (-1, 1):
    for dy in (-1, 1):
        web = rib if dx > 0 else rib.mirror("YZ")
        arch = arch.union(web.translate((0, dy * 18, 0)))
case = foot.union(arch).union(cylinder(46, 52).edges().fillet(2.3)).cut(cylinder(40, 60))
add("轴承座体", case, "alloy")


def ring(outer, inner, depth, radius=0.4):
    return cylinder(outer, depth).cut(cylinder(inner, depth + 1)).edges().chamfer(radius)


add("外圈", ring(40, 36.8, 52, 0.55), "steel")
add("密封圈", ring(36.8, 30.8, 49.8), "rubber")
for side in (-1, 1):
    add("密封圈", ring(35.9, 34.5, 1, 0.24).translate((0, 25.4 * side, 0)), "copper")
    add("密封圈", ring(33.6, 31.3, 1.4, 0.3).translate((0, 25.6 * side, 0)), "rubber")
add("内圈", ring(30.8, 25, 64, 0.8), "polished")

washer = wp("XY", origin=(0, 0, 16)).circle(13).circle(7).extrude(2.4).edges().chamfer(0.35)
bolt = (wp("XY", origin=(0, 0, 18.4)).circle(10.5).extrude(11.6)
        .faces(">Z").edges().chamfer(0.85)
        .faces(">Z").workplane().polygon(6, 11.55).cutBlind(-6)
        .faces(">Z").edges("%LINE").chamfer(0.45)
        .union(wp("XY").circle(6.9).extrude(18.4)))
for x in (-70, 70):
    add("安装螺栓", washer.translate((x, 0, 0)), "steel")
    add("安装螺栓", bolt.translate((x, 0, 0)), "bolt")

assembly.export(str(out / "bearing.step"))
# One standard, unmodified STL for downloading and viewing. The manifest maps
# triangle ranges to the original assembly components for picking and finishes.
manifest = []
with (out / "bearing.stl").open("wb") as stl:
    stl.write(b"Bearing demonstration assembly, dimensions in millimetres".ljust(84, b"\0"))
    for name, shape, finish in parts:
        vertices, indices = shape.tessellate(0.025, 0.131)
        triangles = np.asarray([v.toTuple() for v in vertices])[indices]
        faces = np.zeros(len(indices), dtype=[("norm", "<f4", 3), ("tri", "<f4", (3, 3)), ("attr", "<u2")])
        norms = np.cross(triangles[:, 1] - triangles[:, 0], triangles[:, 2] - triangles[:, 0])
        lengths = np.linalg.norm(norms, axis=1)
        faces["norm"] = norms / np.maximum(lengths[:, None], 1e-15)
        faces["tri"] = triangles
        faces = faces[lengths > 1e-9]
        stl.write(faces.tobytes())
        manifest.append(dict(name=name, finish=finish, count=len(faces)))
    stl.seek(80)
    stl.write(struct.pack("<I", sum(item["count"] for item in manifest)))
(out / "bearing.json").write_text(json.dumps(manifest, ensure_ascii=False), encoding="utf-8")
print(manifest)
