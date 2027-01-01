"""Load any supported 3D file into a plain (vertices, faces) triangle mesh."""

from pathlib import Path

import numpy as np

from hoardling.gcode import GCODE_EXTS, load_gcode

MESH_EXTS = {".stl", ".obj", ".3mf", ".ply", ".off", ".glb", ".gltf"}
CAD_EXTS = {".step", ".stp"}
SUPPORTED_EXTS = MESH_EXTS | CAD_EXTS | GCODE_EXTS


class LoadError(Exception):
    pass


def load_mesh(path):
    """Return (vertices float64 Nx3, faces int64 Mx3) for the file at path."""
    ext = Path(path).suffix.lower()
    if ext in CAD_EXTS:
        return _load_step(path)
    if ext in GCODE_EXTS:
        return load_gcode(path)
    if ext not in MESH_EXTS:
        raise LoadError(f"There is no preview for {ext or 'this type of'} files")

    import trimesh

    try:
        mesh = trimesh.load(str(path), force="mesh", process=False)
    except Exception as e:
        raise LoadError(f"Could not read file: {e}") from e
    if not hasattr(mesh, "faces") or len(mesh.faces) == 0:
        raise LoadError("File contains no triangles")
    return np.asarray(mesh.vertices, dtype=np.float64), np.asarray(mesh.faces, dtype=np.int64)


def _load_step(path):
    try:
        from OCP.Bnd import Bnd_Box
        from OCP.BRep import BRep_Tool
        from OCP.BRepBndLib import BRepBndLib
        from OCP.BRepMesh import BRepMesh_IncrementalMesh
        from OCP.IFSelect import IFSelect_RetDone
        from OCP.STEPControl import STEPControl_Reader
        from OCP.TopAbs import TopAbs_FACE, TopAbs_REVERSED
        from OCP.TopExp import TopExp_Explorer
        from OCP.TopLoc import TopLoc_Location
        from OCP.TopoDS import TopoDS
    except ImportError as e:
        raise LoadError("STEP support needs cadquery-ocp (pip install cadquery-ocp)") from e

    # OCP 8 dropped the "_s" suffix on static methods; support both.
    to_face = getattr(TopoDS, "Face_s", None) or TopoDS.Face
    triangulation = getattr(BRep_Tool, "Triangulation_s", None) or BRep_Tool.Triangulation
    add_to_box = getattr(BRepBndLib, "Add_s", None) or BRepBndLib.Add

    reader = STEPControl_Reader()
    if reader.ReadFile(str(path)) != IFSelect_RetDone:
        raise LoadError("Could not read STEP file")
    reader.TransferRoots()
    shape = reader.OneShape()

    # Tessellation detail scales with the part size so tiny and huge parts both look right.
    box = Bnd_Box()
    add_to_box(shape, box)
    if box.IsVoid():
        raise LoadError("STEP file contains no geometry")
    lo, hi = box.CornerMin(), box.CornerMax()
    diag = float(np.linalg.norm([hi.X() - lo.X(), hi.Y() - lo.Y(), hi.Z() - lo.Z()])) or 1.0
    BRepMesh_IncrementalMesh(shape, diag * 0.001, False, 0.3, True)

    verts, faces, offset = [], [], 0
    explorer = TopExp_Explorer(shape, TopAbs_FACE)
    while explorer.More():
        face = to_face(explorer.Current())
        loc = TopLoc_Location()
        tri = triangulation(face, loc)
        if tri is not None:
            trsf = loc.Transformation()
            for i in range(1, tri.NbNodes() + 1):
                p = tri.Node(i).Transformed(trsf)
                verts.append((p.X(), p.Y(), p.Z()))
            reversed_face = face.Orientation() == TopAbs_REVERSED
            for i in range(1, tri.NbTriangles() + 1):
                a, b, c = tri.Triangle(i).Get()
                if reversed_face:
                    b, c = c, b
                faces.append((a - 1 + offset, b - 1 + offset, c - 1 + offset))
            offset += tri.NbNodes()
        explorer.Next()

    if not faces:
        raise LoadError("STEP file produced no triangles")
    return np.asarray(verts, dtype=np.float64), np.asarray(faces, dtype=np.int64)


def mesh_stats(verts, faces):
    """Bounding-box size (usually millimetres) and triangle count."""
    size = verts.max(axis=0) - verts.min(axis=0)
    return {"dx": float(size[0]), "dy": float(size[1]), "dz": float(size[2]), "tris": int(len(faces))}
