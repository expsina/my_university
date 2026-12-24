"""Построение тетраэдральной сетки стержня в Gmsh."""

from pathlib import Path

import gmsh

target = Path(__file__).with_name("rod_with_channel.msh")
gmsh.initialize()
try:
    gmsh.model.add("rod_with_channel")
    occ = gmsh.model.occ
    rod = occ.addBox(0, 0, 0, 4, 1, 1)
    channel = occ.addCone(2, 0.5, 0, 0, 0, 1, 0.25, 0.15)
    volumes, _ = occ.cut([(3, rod)], [(3, channel)])
    occ.synchronize()

    groups = {"left": [], "cone": [], "insulated": []}
    for _, surface in gmsh.model.getBoundary(volumes, oriented=False):
        if gmsh.model.getType(2, surface) == "Cone":
            groups["cone"].append(surface)
        elif abs(occ.getCenterOfMass(2, surface)[0]) < 1e-8:
            groups["left"].append(surface)
        else:
            groups["insulated"].append(surface)

    assert len(volumes) == 1
    assert [len(groups[name]) for name in groups] == [1, 1, 5]
    for name, surfaces in groups.items():
        gmsh.model.addPhysicalGroup(2, surfaces, name=name)
    gmsh.model.addPhysicalGroup(3, [volumes[0][1]], name="domain")

    # Размер плавно растёт от 0,06 м у канала до 0,20 м вдали от него.
    field = gmsh.model.mesh.field
    distance = field.add("Distance")
    field.setNumbers(distance, "FacesList", groups["cone"])
    field.setNumber(distance, "Sampling", 60)
    size = field.add("Threshold")
    field.setNumber(size, "InField", distance)
    field.setNumber(size, "SizeMin", 0.06)
    field.setNumber(size, "SizeMax", 0.20)
    field.setNumber(size, "DistMin", 0.06)
    field.setNumber(size, "DistMax", 0.35)
    field.setAsBackgroundMesh(size)
    gmsh.option.setNumber("Mesh.MeshSizeExtendFromBoundary", 0)
    gmsh.option.setNumber("Mesh.MeshSizeFromPoints", 0)
    gmsh.option.setNumber("Mesh.MeshSizeFromCurvature", 0)

    gmsh.option.setNumber("Mesh.ElementOrder", 1)
    gmsh.option.setNumber("Mesh.MshFileVersion", 2.2)
    gmsh.option.setNumber("Mesh.Binary", 0)
    gmsh.model.mesh.generate(3)
    gmsh.write(str(target))
finally:
    gmsh.finalize()
