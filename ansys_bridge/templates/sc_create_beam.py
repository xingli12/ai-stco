# Python Script, API Version = V20
"""
Standalone SpaceClaim 2020 R2 Reference Template
Can be tested directly inside SpaceClaim: File -> New -> Script -> Run
Creates a 100x20x10 mm cantilever beam and marks NS_FixedFace & NS_LoadFace.
"""

ClearAll()

L = 100.0
W = 20.0
H = 10.0

p1 = Point.Create(MM(0.0), MM(0.0), MM(0.0))
p2 = Point.Create(MM(L), MM(W), MM(H))
BlockBody.Create(p1, p2)

body = GetRootPart().Bodies[0]
body.SetName("Cantilever_Beam")

tol = 0.0001  # 0.1 mm in meters
for face in body.Faces:
    bbox = face.Shape.GetBoundingBox(Matrix.Identity)
    if abs(bbox.MinCorner.X) < tol and abs(bbox.MaxCorner.X) < tol:
        res = NamedSelection.Create(FaceSelection.Create(face), Selection.Empty())
        res.CreatedNamedSelection.SetName("NS_FixedFace")
    elif abs(bbox.MinCorner.X - L / 1000.0) < tol and abs(bbox.MaxCorner.X - L / 1000.0) < tol:
        res = NamedSelection.Create(FaceSelection.Create(face), Selection.Empty())
        res.CreatedNamedSelection.SetName("NS_LoadFace")

print("Created body:", body.GetName())
print("Groups:", [g.GetName() for g in GetRootPart().Groups])
