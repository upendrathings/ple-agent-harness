#!/usr/bin/env python3
"""Reproduce the three writeup figures from code and historical manifest/trajectories.
Offline only. No model or grader calls. Run from the repository or any directory.
"""
import json,pathlib
import matplotlib
matplotlib.use('Agg')
import matplotlib.pyplot as plt
from matplotlib.patches import FancyBboxPatch
import numpy as np
R=pathlib.Path(__file__).resolve().parents[2];O=R/'docs/figures';O.mkdir(exist_ok=True)
plt.rcParams.update({'font.family':'DejaVu Sans','font.size':10,'axes.spines.top':False,'axes.spines.right':False,'figure.facecolor':'white','axes.titleweight':'bold'})
NAVY='#172b4d';BLUE='#2e6bd2';TEAL='#00877d';GOLD='#e5a343';RED='#ba4a3f';GREY='#8c98a9'
fig,ax=plt.subplots(figsize=(12,6));ax.axis('off');ax.set_xlim(0,12);ax.set_ylim(0,6);ax.set_title('Figure 1  |  Plan-Verify v3.13 — budgeted, independent verification',fontsize=17,color=NAVY,pad=12,loc='left')
boxes=[(0.3,4.1,'1. Recon','Inputs, hashes, validators',NAVY),(3.25,4.1,'2. Plan','Constraints & paths',BLUE),(6.2,4.1,'3. Work','Early deliverables + tools',BLUE),(9.15,4.1,'4. Gate','Format, IFC, ZIP/XLSX',TEAL),(9.15,1.8,'5. Review','Independent context',BLUE),(6.2,1.8,'6. Fix','Bounded targeted repair',BLUE),(3.25,1.8,'7. Re-check','Final gate + repair',TEAL),(0.3,1.8,'Finish','Last on-disk output & logs',NAVY)]
for x,y,t,d,c in boxes:
 ax.add_patch(FancyBboxPatch((x,y),2.55,1.15,boxstyle='round,pad=.12',facecolor=c,edgecolor='white'));ax.text(x+.13,y+.75,t,color='white',weight='bold',fontsize=12);ax.text(x+.13,y+.32,d,color='white',fontsize=8.8)
for a,b in zip(boxes,boxes[1:]):
 x,y=a[:2];xx,yy=b[:2];dx=xx-x;dy=yy-y
 if dx>0: start=(x+2.67,y+.57);end=(xx-.12,yy+.57)
 elif dx<0:start=(x-.12,y+.57);end=(xx+2.67,yy+.57)
 else:start=(x+1.27,y-.12);end=(xx+1.27,yy+1.27)
 ax.annotate('',xy=end,xytext=start,arrowprops={'arrowstyle':'->','color':GREY,'lw':1.8})
ax.text(6,3.38,'Hard-error / missing-path signals survive clipped status output',ha='center',color=TEAL,weight='bold',fontsize=11)
ax.text(.3,.68,'Cache: 1.8M chars / 820K tokens + hysteresis  •  MCP: top 30, cap 40  •  Gates: zero LLM tokens',color=NAVY,fontsize=11,weight='bold');ax.text(.3,.28,'Flow and limits shown are architecture, not measured hidden-task performance.',color=GREY,fontsize=9)
fig.savefig(O/'fig1_architecture_v313.png',dpi=190,bbox_inches='tight');plt.close(fig)

manifest=json.loads((R/'artifacts/manifest.json').read_text())['tasks']; names=sorted(manifest); labels=[n.replace('-','\n',1) for n in names]
met=[json.loads((R/'artifacts'/n/'trajectory.json').read_text())['final_metrics'] for n in names]; cache=np.array([x['total_cached_tokens']/x['total_prompt_tokens'] for x in met]);inp=np.array([x['total_prompt_tokens']/1e6 for x in met]); rewards=np.array([manifest[n]['reward'] for n in names])
fig,(a,b)=plt.subplots(1,2,figsize=(12,5.2),gridspec_kw={'width_ratios':[1,1.25]});fig.suptitle('Figure 2  |  Cost sensitivity and observed caching',x=.05,ha='left',fontsize=17,color=NAVY,weight='bold')
pct=np.linspace(.4,.95,70);a.plot(pct*100,10*(3*(1-pct)+.15*pct)+1.8,color=BLUE,label='120K output tokens');a.plot(pct*100,10*(3*(1-pct)+.15*pct)+6,color=RED,label='400K output tokens');a.scatter([85],[7.575],color=TEAL,zorder=5);a.annotate('$7.58 at 85%',(85,7.575),xytext=(66,6.5),arrowprops={'arrowstyle':'->','color':TEAL},color=TEAL,weight='bold');a.set(xlabel='Cached input (%)',ylabel='Projected Neon cost ($/task)',title='A. 10M input tokens (analytical)');a.legend(frameon=False,fontsize=8);a.grid(alpha=.2)
q=np.arange(len(names));b.barh(q,inp*cache,color=TEAL,label='Cached input');b.barh(q,inp*(1-cache),left=inp*cache,color=GREY,label='Uncached input');b.set_yticks(q,[n.replace('-',' ') for n in names],fontsize=8);b.invert_yaxis();b.set_xlabel('Historical input tokens (millions)');b.set_title('B. Six exported Flash-Lite runs');b.legend(frameon=False,loc='lower right',fontsize=8);b.grid(axis='x',alpha=.2)
fig.text(.05,.02,'Weighted cache fraction: 84.49% of 22.28M input tokens. No measured Neon invoice.',color=NAVY,fontsize=10);fig.tight_layout(rect=(0,.055,1,.91));fig.savefig(O/'fig2_cost_and_cache_v313.png',dpi=190,bbox_inches='tight');plt.close(fig)

fig,(a,b)=plt.subplots(1,2,figsize=(12,5.3),gridspec_kw={'width_ratios':[1.05,1]});fig.suptitle('Figure 3  |  Historical results and deterministic gate replay',x=.05,ha='left',fontsize=17,color=NAVY,weight='bold')
a.barh(q,rewards,color=[TEAL if x>0 else GREY for x in rewards]);a.set_yticks(q,[n.replace('-',' ') for n in names],fontsize=8);a.invert_yaxis();a.set_xlim(0,.15);a.set_xlabel('Recorded local reward');a.set_title('A. Exported dev manifest');a.grid(axis='x',alpha=.2)
for i,v in enumerate(rewards):a.text(v+.004,i,f'{v:.4f}',va='center',fontsize=9)
b.axis('off');b.set_xlim(0,1);b.set_ylim(0,1);b.text(0,.94,'B. Fixed-artifact replay (v3.9 and v3.12)',weight='bold',color=NAVY,fontsize=11)
text=[('2 / 6','Blocking diagnostics detected','IFC errors/overlap and zero-byte archive files',RED),('3 / 6','Nonzero-reward outputs','No blocking diagnostic types in either version',TEAL),('1 / 6','Zero-reward script','Syntax passes; generated geometry untested',GOLD)]
for i,(num,title,desc,c) in enumerate(text):
 y=.65-i*.25;b.text(0,y,num,fontsize=25,weight='bold',color=c);b.text(.34,y+.08,title,fontsize=10,weight='bold',color=NAVY);b.text(.34,y-.015,desc,fontsize=8.5,color=NAVY)
fig.text(.05,.02,'6 / 29 exported (23 absent score zero); mean 0.0440 on six, 0.0091 overall. Replay is diagnostic only, not a new grading run.',fontsize=9,color=NAVY);fig.tight_layout(rect=(0,.055,1,.91));fig.savefig(O/'fig3_dev_evidence_v313.png',dpi=190,bbox_inches='tight');plt.close(fig)
