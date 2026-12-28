"""Descriptive and classical item analysis for reviewed, dichotomously scored grades."""
from __future__ import annotations
from collections import Counter
from math import sqrt
import numpy as np
from reports import question_report

GROUPS=('Correct','Incorrect','Not attempted','Unavailable')
CHOICES=('A','B','C','D','E','Blank','Unavailable')


def wilson_interval(successes,n,z=1.959963984540054):
    if not n:return None,None
    p=successes/n;den=1+z*z/n
    center=(p+z*z/(2*n))/den
    radius=z*sqrt(p*(1-p)/n+z*z/(4*n*n))/den
    return max(0.,center-radius),min(1.,center+radius)


def kr20(matrix):
    """KR-20/Cronbach alpha for binary items on a complete-response cohort."""
    m=np.asarray(matrix,dtype=float)
    if m.ndim!=2 or m.shape[0]<5 or m.shape[1]<2 or not np.isfinite(m).all():return None
    if not np.isin(m,[0.,1.]).all():return None
    k=m.shape[1]; totalvar=float(np.var(m.sum(axis=1)))
    if totalvar<=1e-12:return None
    return float(k/(k-1)*(1-float(np.var(m,axis=0).sum())/totalvar))


def corrected_point_biserial(item,rest):
    x=np.asarray(item,dtype=float);y=np.asarray(rest,dtype=float)
    keep=np.isfinite(x)&np.isfinite(y);x=x[keep];y=y[keep]
    n=len(x)
    if n<5 or np.std(x)<1e-12 or np.std(y)<1e-12:return None,n
    return float(np.corrcoef(x,y)[0,1]),n


def upper_lower_discrimination(item,rest):
    """Top and bottom 27% by rest score; include ties, never overlap cohorts."""
    x=np.asarray(item,dtype=float);y=np.asarray(rest,dtype=float)
    valid=np.isfinite(x)&np.isfinite(y);x=x[valid];y=y[valid]
    n=len(x)
    empty={'upper_lower':None,'upper_n':0,'lower_n':0,'upper_correct':None,'lower_correct':None}
    if n<8:return empty
    k=max(2,int(n*.27+.5));sorted_rest=np.sort(y)
    lo,hi=sorted_rest[k-1],sorted_rest[-k]
    if lo>=hi:return empty
    low=x[y<=lo];high=x[y>=hi]
    p_lo=float(np.mean(low));p_hi=float(np.mean(high))
    return {'upper_lower':p_hi-p_lo,'upper_n':len(high),'lower_n':len(low),'upper_correct':p_hi,'lower_correct':p_lo}


def classify(response,points):
    if points not in (0,1) or response not in CHOICES[:-1]:return 'Unavailable'
    if response=='Blank':return 'Not attempted' if points==0 else 'Unavailable'
    return 'Correct' if points==1 else 'Incorrect'


def difficulty_label(p):
    if p is None:return 'Unavailable'
    if p<.30:return 'Hard'
    if p>=.80:return 'Easy'
    return 'Moderate'


def review_flags(p,omission,rpb,n):
    notes=[]
    if p is not None and p<.30:notes.append('Low success rate')
    if omission is not None and omission>=.15:notes.append('Many blanks')
    if rpb is not None and rpb<0:notes.append('Negative discrimination')
    elif rpb is not None and rpb<.10:notes.append('Weak discrimination')
    if n<10:notes.append('Small cohort')
    return '; '.join(notes) or 'No heuristic flag'


def analyze_assessment(grades,assessment):
    """Only saved grades contribute. Ungraded roster entries never become blanks."""
    n=len(grades);k=int(assessment['question_count'])
    matrix=np.full((n,k),np.nan,dtype=float)
    rows_by_q=[[] for _ in range(k)]
    for gi,g in enumerate(grades):
        report={r['Question']:r for r in question_report(g,assessment)}
        for i in range(k):
            r=report.get(i+1,{'Response':'Unavailable','Answer':'Unavailable','Points':None})
            response=r['Response'];points=r['Points'];group=classify(response,points)
            if group!='Unavailable':matrix[gi,i]=float(points)
            rows_by_q[i].append({'Question':i+1,'Student ID':g['student_id'],'Student':g['student_name'],'Version':g['version'],
                                  'Response':response,'Answer':r['Answer'],'Points':points,'Group':group,
                                  'Exam %':g.get('percent'),'Other questions %':None})
    complete=matrix[np.isfinite(matrix).all(axis=1)]
    reliability=kr20(complete)
    items=[]
    for i,rows in enumerate(rows_by_q):
        counts=Counter(r['Group'] for r in rows)
        correct=counts['Correct'];incorrect=counts['Incorrect'];blank=counts['Not attempted'];unknown=counts['Unavailable']
        valid=correct+incorrect+blank;attempted=correct+incorrect
        p=correct/valid if valid else None
        omission=blank/valid if valid else None
        lo,hi=wilson_interval(correct,valid)
        others=np.delete(matrix,i,axis=1)
        if k>1:
            rest=np.where(np.isfinite(others).all(axis=1),np.sum(others,axis=1),np.nan)
            for j,r in enumerate(rows):
                if np.isfinite(rest[j]):r['Other questions %']=round(100*float(rest[j])/(k-1),2)
        else:rest=np.full(n,np.nan)
        rpb,rpb_n=corrected_point_biserial(matrix[:,i],rest)
        bands=upper_lower_discrimination(matrix[:,i],rest)
        removed=kr20(np.delete(complete,i,axis=1)) if k>2 else None
        label=difficulty_label(p)
        items.append({'question':i+1,'correct':correct,'incorrect':incorrect,'blank':blank,'unknown':unknown,
                      'valid':valid,'attempted':attempted,'p':p,'omission':omission,
                      'attempt_accuracy':correct/attempted if attempted else None,'wilson_low':lo,'wilson_high':hi,
                      'difficulty':label,'rpb':rpb,'rpb_n':rpb_n,'kr20_deleted':removed,
                      'kr20_change':removed-reliability if removed is not None and reliability is not None else None,
                      **bands,'review':review_flags(p,omission,rpb,valid)})
    percentages=np.asarray([float(g['percent']) for g in grades if g.get('percent') is not None],dtype=float)
    percentages=percentages[np.isfinite(percentages)]
    summary={'students':n,'complete_n':len(complete),'kr20':reliability,'mean':float(np.mean(percentages)) if len(percentages) else None,
             'median':float(np.median(percentages)) if len(percentages) else None,'sd':float(np.std(percentages,ddof=1)) if len(percentages)>1 else None,
             'min':float(np.min(percentages)) if len(percentages) else None,'max':float(np.max(percentages)) if len(percentages) else None}
    return {'summary':summary,'items':items,'rows':rows_by_q}


def choice_distribution(rows):
    """Separate version-specific keys and distractors; unavailable is not a blank."""
    output=[]
    versions=sorted({r['Version'] for r in rows},key=str)
    for version in versions:
        vr=[r for r in rows if r['Version']==version]
        valid=[r for r in vr if r['Group']!='Unavailable']
        keys={r['Answer'] for r in vr if r['Answer'] in CHOICES[:5]}
        for choice in CHOICES:
            selected=[r for r in vr if (r['Response'] if r['Group']!='Unavailable' else 'Unavailable')==choice]
            if choice=='Unavailable' and not selected:continue
            rest=[r['Other questions %'] for r in selected if r['Other questions %'] is not None and r['Group']!='Unavailable']
            role='Not attempted' if choice=='Blank' else ('Unavailable' if choice=='Unavailable' else ('Correct answer' if len(keys)==1 and choice in keys else 'Distractor' if len(keys)==1 else 'Mixed / missing key'))
            output.append({'Version':version,'Choice':choice,'Role':role,'Students':len(selected),
                           'Share (%)':round(100*len(selected)/len(valid),1) if valid and choice!='Unavailable' else None,
                           'Mean other questions (%)':round(float(np.mean(rest)),1) if rest else None})
    return output


def item_export_row(item):
    def pct(x):return round(100*x,2) if x is not None else None
    def stat(x):return round(x,4) if x is not None else None
    return {'Question':item['question'],'Correct':item['correct'],'Incorrect':item['incorrect'],'Not attempted':item['blank'],
            'Unavailable':item['unknown'],'Valid grades':item['valid'],'Correct (%)':pct(item['p']),
            'Difficulty':item['difficulty'],'Attempt accuracy (%)':pct(item['attempt_accuracy']),'Blank (%)':pct(item['omission']),
            '95% Wilson lower (%)':pct(item['wilson_low']),'95% Wilson upper (%)':pct(item['wilson_high']),
            'Corrected point-biserial':stat(item['rpb']),'Correlation N':item['rpb_n'],
            'Upper-lower discrimination':stat(item['upper_lower']),'Upper N':item['upper_n'],'Lower N':item['lower_n'],
            'Upper correct (%)':pct(item['upper_correct']),'Lower correct (%)':pct(item['lower_correct']),
            'KR-20 if removed':stat(item['kr20_deleted']),'KR-20 change':stat(item['kr20_change']),'Review flag':item['review']}
