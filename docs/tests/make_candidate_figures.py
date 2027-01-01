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
fig,(a,b)=plt.subplots(1,2,figsize=(12,5.4),gridspec_kw={'width_ratios':[1.18,1]});fig.suptitle('Figure 2  |  Observed score vs. compute and projected model cost',x=.05,ha='left',fontsize=17,color=NAVY,weight='bold')
short={'data-center-site-model':'Site IFC','data-hall-mep-routing':'MEP routing','foundation-strategy':'Foundation','frame-extension-method':'Frame extension','mv-conveyance-study':'Conveyance','roof-deck-design':'Roof deck'}
# Prompt tokens are measured compute budget, not a hypothetical Neon invoice.
model_colors={'gemini-3.1-flash-lite':BLUE,'gemini-3.5-flash-lite':TEAL}
models=[json.loads((R/'artifacts'/n/'trajectory.json').read_text())['agent']['model_name'] for n in names]
for model in sorted(set(models)):
 idx=[i for i,v in enumerate(models) if v==model];a.scatter(inp[idx],rewards[idx],s=90,color=model_colors[model],label=model.replace('gemini-','Gemini '),zorder=3)
for x,y,n in zip(inp,rewards,names):
 offset=(5,9) if n!='foundation-strategy' else (5,-19)
 a.annotate(short[n],(x,y),xytext=offset,textcoords='offset points',fontsize=8)
a.set(xlabel='Recorded prompt tokens (millions)',ylabel='Recorded local dev reward',title='A. Six exported tasks: score vs. compute');a.set_ylim(-.022,.15);a.set_xlim(0,12.6);a.grid(alpha=.2);a.legend(frameon=False,fontsize=8,loc='upper right');
pct=np.linspace(.4,.95,70);b.plot(pct*100,10*(3*(1-pct)+.15*pct)+1.8,color=BLUE,label='120K output tokens');b.plot(pct*100,10*(3*(1-pct)+.15*pct)+6,color=RED,label='400K output tokens');b.scatter([85],[7.575],color=TEAL,zorder=5);b.annotate('$7.58 at 85%',(85,7.575),xytext=(63,6.5),arrowprops={'arrowstyle':'->','color':TEAL},color=TEAL,weight='bold');b.set(xlabel='Cached input (%)',ylabel='Projected Neon cost ($/task)',title='B. 10M input tokens (analytical)');b.legend(frameon=False,fontsize=8);b.grid(alpha=.2)
fig.text(.05,.05,'Across six exported Flash-Lite runs: 84.49% weighted cache fraction, 22.28M prompt tokens.',color=NAVY,fontsize=10);fig.text(.05,.018,'Tasks and models differ: no controlled budget plateau or measured Neon invoice can be inferred.',color=GREY,fontsize=9);fig.tight_layout(rect=(0,.09,1,.91));fig.savefig(O/'fig2_score_and_cost_v313.png',dpi=190,bbox_inches='tight');plt.close(fig)

q=np.arange(len(names))
fig,(a,b)=plt.subplots(1,2,figsize=(12,5.3),gridspec_kw={'width_ratios':[1.05,1]});fig.suptitle('Figure 3  |  Historical results and deterministic gate replay',x=.05,ha='left',fontsize=17,color=NAVY,weight='bold')
a.barh(q,rewards,color=[TEAL if x>0 else GREY for x in rewards]);a.set_yticks(q,[n.replace('-',' ') for n in names],fontsize=8);a.invert_yaxis();a.set_xlim(0,.15);a.set_xlabel('Recorded local reward');a.set_title('A. Exported dev manifest');a.grid(axis='x',alpha=.2)
for i,v in enumerate(rewards):a.text(v+.004,i,f'{v:.4f}',va='center',fontsize=9)
b.axis('off');b.set_xlim(0,1);b.set_ylim(0,1);b.text(0,.94,'B. Breakdown of all 29 dev tasks',weight='bold',color=NAVY,fontsize=11)
text=[('23 / 29','No exported artifacts','Count zero; causes not measured',GREY),('2 / 29','Zero reward + blocked files','IFC errors and zero-byte archive members',RED),('1 / 29','Zero reward + script','Syntax passes; emitted geometry untested',GOLD),('3 / 29','Positive reward','No blocking diagnostics; semantic gaps remain',TEAL)]
for i,(num,title,desc,c) in enumerate(text):
 y=.72-i*.205;b.text(0,y,num,fontsize=20,weight='bold',color=c);b.text(.36,y+.045,title,fontsize=10,weight='bold',color=NAVY);b.text(.36,y-.035,desc,fontsize=8.5,color=NAVY)
fig.text(.05,.02,'6 / 29 exported; mean 0.0440 on six, 0.0091 overall. Gate replay on six old files: v3.9 and v3.12 agree; no new grading.',fontsize=9,color=NAVY);fig.tight_layout(rect=(0,.055,1,.91));fig.savefig(O/'fig3_dev_evidence_v313.png',dpi=190,bbox_inches='tight');plt.close(fig)
