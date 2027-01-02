"""Synthetic IFC fixture exercising the actual replay code. No benchmark assets."""
import subprocess, sys, tempfile, hashlib
from pathlib import Path
sys.path.insert(0,str(Path(__file__).resolve().parents[2]))
import harness
fixture = """
import ifcopenshell as ifc, sys
m=ifc.file(schema='IFC4')
e=m.create_entity
def pt(*x): return e("IfcCartesianPoint",tuple(map(float,x)))
def axis(x,y,z): return e("IfcAxis2Placement3D",pt(x,y,z))
ctx=e("IfcGeometricRepresentationContext",None,"Model",3,1e-6,axis(0,0,0))
def body(x,shape):
    rep=e("IfcShapeRepresentation",ctx,"Body","SweptSolid",[shape])
    placement=e("IfcLocalPlacement",None,axis(x,0,0))
    e("IfcBuildingElementProxy",GlobalId=ifc.guid.new(),Name="Test",ObjectPlacement=placement,Representation=e("IfcProductDefinitionShape",Representations=[rep]))
def prism(x,pos=None,vector=(0.,0.,1.),offset=None,profile=None):
    p=profile or e("IfcRectangleProfileDef","AREA",None,pos,4.,2.)
    body(x,e("IfcExtrudedAreaSolid",p,offset,e("IfcDirection",vector),3.))
# Pair 1. The second prism uses a negative sweep and translations that cancel.
prism(0)
prism(2,e('IfcAxis2Placement2D',pt(-1,0)),(0.,0.,-4.),axis(-1,0,3))
# Pair 2. Profile rotation swaps half widths. X penetration is one half unit.
prism(20)
prism(22.5,e('IfcAxis2Placement2D',pt(0,0),e('IfcDirection',(0.,1.))))
# Face contact, and a 45-degree profile whose envelope cannot prove penetration.
prism(40)
prism(44)
prism(40,e('IfcAxis2Placement2D',pt(0,0),e('IfcDirection',(1.,1.))))
# An oblique sweep and a hollow profile are outside scope.
prism(40,vector=(1.,0.,1.))
prism(40,profile=e('IfcRectangleHollowProfileDef','AREA',None,None,4.,2.,.1))
m.write(sys.argv[1])
"""
with tempfile.TemporaryDirectory() as d:
    p=Path(d)/'fixture.py'
    p.write_text(fixture)
    res=subprocess.run([sys.executable,'-c',harness.IFC_REPLAY_SCRIPT,str(p),
                        hashlib.sha256(p.read_bytes()).hexdigest()[:16]],check=False,capture_output=True,text=True,timeout=100)
    print(res.stdout,res.stderr)
    for text in ('Strict IFC check: 0 errors','IFC COINCIDENT BLOCKS: 1 pair','IFC BLOCK OVERLAPS: 1 pair',
                 '[0.5, 2.0, 3.0]', '7 of 9 elements','6 world-axis-aligned blocks'):
        assert text in res.stdout,text
