from pathlib import Path


def make_mesh(L, H, radius, h, target):
    import gmsh

    gmsh.initialize()
    try:
        gmsh.option.setNumber("General.Terminal", 0)
        gmsh.model.add("plate_with_hole")
        occ = gmsh.model.occ
        plate = occ.addRectangle(0, 0, 0, L, H)
        disk = occ.addDisk(L / 2, H / 2, 0, radius, radius)
        surfaces, _ = occ.cut([(2, plate)], [(2, disk)])
        occ.synchronize()

        for _, curve in gmsh.model.getBoundary(surfaces, oriented=False):
            x, y, _ = occ.getCenterOfMass(1, curve)
            if abs(x) < 1e-8:
                name = "left"
            elif abs(x - L) < 1e-8:
                name = "right"
            elif abs(y) < 1e-8:
                name = "bottom"
            elif abs(y - H) < 1e-8:
                name = "top"
            else:
                name = "hole"
            gmsh.model.addPhysicalGroup(1, [curve], name=name)

        gmsh.model.addPhysicalGroup(2, [surfaces[0][1]], name="domain")
        gmsh.model.mesh.setSize(gmsh.model.getEntities(0), h)
        gmsh.option.setNumber("Mesh.ElementOrder", 1)
        gmsh.option.setNumber("Mesh.MshFileVersion", 2.2)
        gmsh.option.setNumber("Mesh.Binary", 0)
        gmsh.model.mesh.generate(2)
        gmsh.write(str(target))
    finally:
        gmsh.finalize()


if __name__ == "__main__":
    folder = Path(__file__).parent
    make_mesh(2, 1, 0.2, 0.20, folder / "plate_h020.msh")
    make_mesh(2, 1, 0.2, 0.10, folder / "plate_h010.msh")
