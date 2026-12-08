from pathlib import Path
import gmsh

target = Path(__file__).with_name("plate_with_hole.msh")
gmsh.initialize()
try:
    gmsh.model.add("plate_with_hole")
    occ = gmsh.model.occ
    plate = occ.addRectangle(0, 0, 0, 2, 1)
    disk = occ.addDisk(1, 0.5, 0, 0.2, 0.2)
    surfaces, _ = occ.cut([(2, plate)], [(2, disk)])
    occ.synchronize()
    for _, curve in gmsh.model.getBoundary(surfaces, oriented=False):
        x, y, _ = occ.getCenterOfMass(1, curve)
        if abs(x) < 1e-8:
            name = "left"
        elif abs(x - 2) < 1e-8:
            name = "right"
        elif abs(y) < 1e-8:
            name = "bottom"
        elif abs(y - 1) < 1e-8:
            name = "top"
        else:
            name = "hole"
        gmsh.model.addPhysicalGroup(1, [curve], name=name)
    gmsh.model.addPhysicalGroup(2, [surfaces[0][1]], name="domain")
    gmsh.model.mesh.setSize(gmsh.model.getEntities(0), 0.10)
    gmsh.option.setNumber("Mesh.MshFileVersion", 2.2)
    gmsh.option.setNumber("Mesh.Binary", 0)
    gmsh.model.mesh.generate(2)
    gmsh.write(str(target))
finally:
    gmsh.finalize()
