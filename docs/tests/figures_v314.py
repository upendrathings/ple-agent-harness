"""Rebuild submission figures from the six saved run records and the coverage CSV."""
import csv
import json
from collections import Counter
from pathlib import Path

import matplotlib
matplotlib.use("Agg")
import matplotlib.pyplot as plt
from matplotlib.patches import FancyBboxPatch, FancyArrowPatch, Rectangle
from matplotlib.ticker import FuncFormatter

D = Path(__file__).resolve().parents[1]
OUT = D / 'figures'
OUT.mkdir(exist_ok=True)
E = json.loads((D / 'replay_v314.json').read_text())
T = E['tasks']
C = E['experiment']['cases']
assert C[3]['inventory']==C[0]['inventory'] and len(C)==4
assert '6 CRAHs claimed, 0' in E['experiment']['claim_advisory'] and '6 PDUs claimed, 0' in E['experiment']['claim_advisory']
with (D / 'dev_coverage.csv').open() as source:
    rows = list(csv.DictReader(source))
assert len(rows)==29 and len(T)==6
assert {r['task'] for r in rows if r['status']!='Missing'}==set(T)

ink='#122840'; mid='#435B72'; teal='#007E74'; aqua='#52DFC0'; blue='#275BDC'
red='#AF442F'; muted='#DCE5EC'; paper='#F5F8FA'
plt.rcParams.update({'font.family':'DejaVu Sans','font.size':11,'axes.spines.top':False,'axes.spines.right':False,
                     'axes.edgecolor':muted,'axes.labelcolor':mid,'xtick.color':mid,'ytick.color':mid,
                     'axes.labelsize':11,'xtick.labelsize':10,'ytick.labelsize':10})
def page(title,kicker,desc):
    f=plt.figure(figsize=(13,7.1),facecolor='white')
    def txt(x,y,s,z=11,c=ink,w='normal',**kw):
        return f.text(x,y,s,fontsize=z,color=c,weight=w,**kw)
    txt(.05,.927,'PLAN-VERIFY     /     PLE   3.14                                     '+kicker,11,teal,'bold')
    txt(.05,.841,title,23,ink,'bold')
    txt(.05,.779,desc,12,mid)
    return f,txt
def save(f,name):
    f.savefig(OUT/(name+'.png'),dpi=145,facecolor=f.get_facecolor())
    plt.close(f)
def add(f,p):
    p.set_transform(f.transFigure);f.add_artist(p)
def line(f,x,y,X,Y,color=mid):
    add(f,FancyArrowPatch((x,y),(X,Y),arrowstyle='-|>', color=color,mutation_scale=15,lw=1.55))
def box(x,y,n,title,a,b,fill):
    add(f,FancyBboxPatch((x,y),.255,.185,boxstyle='round,pad=.008,rounding_size=.012',fc=fill,ec='none'))
    tx(x+.012,y+.131,n+'    '+title,13,'white','bold')
    tx(x+.012,y+.079,a,10.6,'white')
    tx(x+.012,y+.036,b,10.6,'white')
f,tx=page('The reviewer inspects the generated product','01    ARCHITECTURE',
          'Model calls handle planning, execution and review. Local checks supply independent evidence.')
for i,(name,a,b,col) in enumerate([
    ('Map requirements','Index sources and hash inputs.','Plan paths, IDs and constraints.',ink),
    ('Build','Produce the first usable files.','Run tools in the task container.',blue),
    ('Verify','Check archives and workbooks.','Rebuild eligible IFC outputs.',teal)]):
    box(.055+.315*i,.494,'0'+str(i+1),name,a,b,col)
box(.685,.195,'04','Review','Read raw outputs in a fresh','context. Compare item counts.',blue)
box(.370,.195,'05','Repair','Edit the failing deliverables.','Recheck after the last change.',blue)
box(.055,.195,'06','Finish','Return the files and summary.','Record any unresolved errors.',ink)
for a,b in [(.32,.36),(.635,.675)]:line(f,a,.586,b,.586)
line(f,.814,.482,.814,.393)
line(f,.677,.286,.635,.286)
line(f,.36,.286,.32,.286)
line(f,.497,.392,.497,.482,teal)
tx(.509,.428,'Rebuild',9.5,teal,'bold')
tx(.17,.421,'After the final recheck',9.5,mid,'bold',ha='center')
add(f,FancyArrowPatch((.727,.181),(.186,.181),arrowstyle='-|>',connectionstyle='arc3,rad=-.12',color=mid,mutation_scale=13,lw=1.25))
tx(.457,.088,'Review passes without a repair',9.5,mid,'bold',ha='center')
tx(.053,.038,'IFC replay requires a changed, self-contained Python script with an explicit single-output command. Other tasks keep their usual checks.',10,mid)
save(f,'fig1_architecture_v314')

def price(t):
    p=t['total_prompt_tokens']; c=t['total_cached_tokens']; out=t['total_completion_tokens']
    return (3*(p-c)+.15*c+15*out)/1e6
f,tx=page('11.54 million prompt tokens, zero reward','02    SCORE AND COMPUTE',
          'Each point represents one historical export. The same six runs appear in both panels.')
names={'data-center-site-model':'Site model','data-hall-mep-routing':'Routing','mv-conveyance-study':'Conveyance',
       'foundation-strategy':'Foundation','frame-extension-method':'Frame','roof-deck-design':'Roof deck'}
for j,(x0,title,axis) in enumerate([(.083,'A   Recorded token use','Prompt tokens (millions)'),(.563,'B   Common price scenario','Illustrative cost per task (USD)')]):
    a=f.add_axes([x0,.28,.383,.393]);a.set_axisbelow(True);a.grid(axis='y',color=muted)
    a.set_title(title,loc='left',fontsize=13,pad=12,weight='bold',color=ink)
    a.set(xlabel=axis,ylim=(-.02,.145),xlim=(0,12.45 if not j else 8.5))
    a.set_yticks([0,.04,.08,.12])
    if not j:a.set_ylabel('Local reward')
    else:a.xaxis.set_major_formatter(FuncFormatter(lambda v,_:f'${v:.0f}'))
    for n,t in T.items():
        value=price(t) if j else t['total_prompt_tokens']/1e6
        col=teal if '3.5' in t['model'] else blue
        a.scatter(value,t['reward'],s=92,color=col,edgecolors='white',lw=1,zorder=5)
        label=names[n]
        offset={'Site model':(-3,10),'Foundation':(0,-15),'Routing':(0,10),'Roof deck':(0,9),'Frame':(9,-3),'Conveyance':(8,0)}[label]
        a.annotate(label,(value,t['reward']),textcoords='offset points',xytext=offset,ha='right' if label=='Site model' else ('left' if label in ('Frame','Conveyance') else 'center'),color=ink,fontsize=9.5)
tx(.05,.155,'●  Gemini 3.1 Flash-Lite',10.7,blue,'bold')
tx(.292,.155,'●  Gemini 3.5 Flash-Lite',10.7,teal,'bold')
tx(.05,.092,'Panel B prices one million uncached input, cached input and output tokens at $3, $0.15 and $15 respectively. These are estimates.',10.5,mid)
tx(.05,.045,'Tasks and versions differ. These observations cannot locate an accuracy plateau.',10.5,mid)
save(f,'fig2_score_and_cost_v314')

f,tx=page('Three failed outputs, three different defects','03    DEV SET COVERAGE',
          'The kit found six usable exports. The other 23 tasks have no export and contribute zero to the local mean.')
tx(.05,.687,'Coverage by discipline',13,ink,'bold')
tx(.532,.687,'Evidence in the six available exports',13,ink,'bold')
groups=['Civil','Electrical','Mechanical','Structural']
colors={'Missing':muted,'Positive':teal,'Zero':red}
for j,domain in enumerate(groups):
    sample=[r for r in rows if r['domain']==domain]
    y=.575-.099*j
    tx(.05,y,domain,11,ink,'bold')
    for i,row in enumerate(sorted(sample,key=lambda r:['Positive','Zero','Missing'].index(r['status']))):
        add(f,Rectangle((.163+.029*i,y-.005),.024,.045,fc=colors[row['status']],ec='none'))
    tx(.435,y,f"{sum(r['status']!='Missing' for r in sample)} / {len(sample)}",10,mid,'bold')
for j,(status,n) in enumerate((('Positive',3),('Zero',3),('Missing',23))):
    x=.05+j*.143;add(f,Rectangle((x,.168),.016,.03,fc=colors[status],ec='none'))
    assert sum(r['status']==status for r in rows)==n
    tx(x+.022,.171,status+' '+str(n),10,ink)
issues={'Site model':'Footprint overlap','Foundation':'Empty archive members','Routing':'130 strict IFC errors',
        'Conveyance':'20 register rows, low reward','Roof deck':'Invalid catalogue combination','Frame':'Sparse requirement register'}
for i,(key,t) in enumerate(sorted(T.items(),key=lambda kv:(kv[1]['reward'],kv[0]))):
    y=.594-i*.08; name=names[key]
    tx(.532,y,name,10.5,ink,'bold')
    tx(.642,y,f"{t['reward']:.4f}",10.3,teal if t['reward'] else red,'bold')
    tx(.706,y,issues[name],10.2,mid)
tx(.05,.088,'Adding product replay raised the number of zero-reward outputs flagged from 2 of 3 to 3 of 3. No positive export triggered either version.',10.5,ink,'bold')
tx(.05,.043,'Local rewards come from older runs. The replay tested error detection only. The full list is in docs/dev_coverage.csv.',10.5,mid)
save(f,'fig3_dev_evidence_v314')

# A quantitative cover graphic. Inventory and error counts are recomputed from the experiment file.
f=plt.figure(figsize=(13,6.5),facecolor=ink)
def cover(x,y,s,z,c='white',w='normal'):
    f.text(x,y,s,fontsize=z,color=c,weight=w)
cover(.066,.85,'PLAN-VERIFY      /      PHYSICAL ENGINEERING      /      3.14',12.5,aqua,'bold')
cover(.064,.64,'Zero schema errors.',35,'white','bold')
cover(.064,.522,'Twelve missing units.',35,'white','bold')
cover(.066,.424,'Two independent fixes cleared the IFC schema checks. An inventory check exposed the gap.',13.4,'#CCDBE9')
add(f,Rectangle((.065,.359),.86,.002,fc='#57748B'))
for x,val,label in [(.066,str(C[0]['errors']),'Initial rule violations'),(.38,str(C[-1]['errors']),'After both fixes'),(.665,'12','Units still missing')]:
    cover(x,.19,val,34,aqua,'bold');cover(x,.115,label,13)
save(f,'cover_v314')
