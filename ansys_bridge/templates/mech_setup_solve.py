# -*- coding: utf-8 -*-
"""
Standalone Mechanical 2020 R2 Reference Template
Can be tested directly inside Mechanical: Automation -> Scripting -> Run
Assigns material, generates 5mm mesh, applies Fixed Support + Tip Force, and solves.
"""

TARGET_MATERIAL = "Structural Steel"  # Or user-created material from Engineering Data
MESH_SIZE_MM = 5.0
TIP_FORCE_Z_N = -1000.0

for part in Model.Geometry.Children:
    for body in part.Children:
        if hasattr(body, "Material") and not body.Suppressed:
            body.Material = TARGET_MATERIAL

Model.Mesh.ElementSize = Quantity("{0} [mm]".format(MESH_SIZE_MM))
Model.Mesh.GenerateMesh()

analysis = Model.Analyses[0]

fixed_ns = ExtAPI.DataModel.GetObjectsByName("NS_FixedFace")[0]
fixed_sup = analysis.AddFixedSupport()
fixed_sup.Name = "AI_FixedSupport"
fixed_sup.Location = fixed_ns

load_ns = ExtAPI.DataModel.GetObjectsByName("NS_LoadFace")[0]
force = analysis.AddForce()
force.Name = "AI_TipForce"
force.Location = load_ns
force.DefineBy = LoadDefineBy.Components
force.ZComponent.Output.DiscreteValues = [Quantity("{0} [N]".format(TIP_FORCE_Z_N))]

total_def = analysis.Solution.AddTotalDeformation()
total_def.Name = "AI_TotalDeformation"

eqv_stress = analysis.Solution.AddEquivalentStress()
eqv_stress.Name = "AI_EquivalentStress"

analysis.Solve(True)
eqv_stress.Activate()

print("Max Deformation:", total_def.Maximum)
print("Max Equivalent Stress:", eqv_stress.Maximum)
