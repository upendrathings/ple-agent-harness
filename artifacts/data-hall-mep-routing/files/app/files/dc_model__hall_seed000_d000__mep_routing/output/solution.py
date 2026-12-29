import ifcopenshell
from ifcopenshell import api
import sys
import numpy as np

# Dimensions (mm)
ROOM_W, ROOM_D = 27000, 21000
CABINET_W, CABINET_D, CABINET_H = 600, 1200, 2000
CRAH_DIM = {"W": 600, "D": 1200, "H": 2000}
PDU_DIM = {"W": 600, "D": 1200, "H": 2000}

def create_project():
    model = api.run("project.create_file", {})
    project = api.run("root.create_entity", model, ifc_class="IfcProject", name="DataHall")
    api.run("unit.assign_unit", model, units=[
        api.run("unit.add_si_unit", model, unit_type="LENGTHUNIT", prefix="MILLI"),
        api.run("unit.add_si_unit", model, unit_type="PLANEANGLEUNIT"),
        api.run("unit.add_si_unit", model, unit_type="SOLIDANGLEUNIT")
    ])
    
    site = api.run("root.create_entity", model, ifc_class="IfcSite", name="Site")
    building = api.run("root.create_entity", model, ifc_class="IfcBuilding", name="Data Hall")
    storey = api.run("root.create_entity", model, ifc_class="IfcBuildingStorey", name="Ground Floor")
    api.run("aggregate.assign_object", model, products=[building], relating_object=site)
    api.run("aggregate.assign_object", model, products=[storey], relating_object=building)
    
    context = model.createIfcGeometricRepresentationContext(
        ContextType="Model", CoordinateSpaceDimension=3, Precision=1e-5,
        WorldCoordinateSystem=model.createIfcAxis2Placement3D(Location=model.createIfcCartesianPoint((0.0, 0.0, 0.0)))
    )
    return model, storey, context

def add_box(model, storey, context, name, ifc_class, x, y, z, w, d, h, object_type=None):
    element = api.run("root.create_entity", model, ifc_class=ifc_class, name=name)
    if object_type: element.ObjectType = object_type
        
    matrix = np.eye(4)
    matrix[0, 3], matrix[1, 3], matrix[2, 3] = x / 1000.0, y / 1000.0, z / 1000.0
    api.run("geometry.edit_object_placement", model, product=element, matrix=matrix)
    
    box = model.createIfcBlock(model.createIfcAxis2Placement3D(Location=model.createIfcCartesianPoint((0.0, 0.0, 0.0))), w, d, h)
    element.Representation = model.createIfcProductDefinitionShape(Representations=[
        model.createIfcShapeRepresentation(ContextOfItems=context, RepresentationIdentifier="Body", RepresentationType="SweptSolid", Items=[box])
    ])
    
    api.run("aggregate.assign_object", model, products=[element], relating_object=storey)
    return element

if __name__ == "__main__":
    model, storey, context = create_project()
    
    # Place Racks (as before)
    row_y = [3000, 6000, 10000, 13000, 17000, 20000] 
    for row_idx, y in enumerate(row_y):
        for col_idx in range(21):
            add_box(model, storey, context, f"Rack-{row_idx}-{col_idx}", "IfcFurniture", 1000 + col_idx*1000, y, 0, CABINET_W, CABINET_D, CABINET_H, "Rack")
    
    # Tray and Busway in overhead (Z=3000 and 3300)
    add_box(model, storey, context, "Tray-Main", "IfcBuildingElementProxy", 0, 15000, 3300, 27000, 600, 120, "Tray")
    add_box(model, storey, context, "Bus-Main", "IfcBuildingElementProxy", 0, 16000, 3000, 27000, 600, 120, "Busway")
    # Pipe in plenum (Z=-500)
    add_box(model, storey, context, "Pipe-Main", "IfcBuildingElementProxy", 0, 17000, -500, 27000, 200, 200, "Pipe")
    
    model.write(sys.argv[1] if len(sys.argv) > 1 else "output/model.ifc")
