"""Validate calculations, item classification, version-specific distractors and UI selection."""
import numpy as np
import pytest
from analytics import analyze_assessment,choice_distribution,kr20,corrected_point_biserial,upper_lower_discrimination,wilson_interval,item_export_row
from insights_ui import selected_chart_question,selected_table_question,sync_selection
import pandas as pd


def grade(i,responses,points,version='A',key=None):
    return {'student_id':str(i),'student_name':f'Student {i}','version':version,'answers':responses,'automatic_answers':['E']*len(responses),
            'answer_key':key or ['A']*len(responses),'correctness':points,'max_points':len(responses),'score':sum(p for p in points if p is not None),'percent':100*sum(p for p in points if p is not None)/len(responses)}


def test_groups_difficulty_omissions_and_correct_key():
    exam={'title':'Test','question_count':3,'keys':{'A':['A','A','A'],'B':['B','B','B']}}
    grades=[grade(1,['A','A','A'],[1,1,1]),grade(2,['B','A','B'],[0,1,0]),grade(3,[None,'A','A'],[0,1,1]),grade(4,['B','B','B'],[1,1,1],'B',['B','B','B']),grade(5,[None,'B','B'],[None,0,0])]
    data=analyze_assessment(grades,exam);i=data['items'][0]
    assert (i['correct'],i['incorrect'],i['blank'],i['unknown'],i['valid'])==(2,1,1,1,4)
    assert i['p']==.5 and i['omission']==.25 and i['attempt_accuracy']==pytest.approx(2/3)
    assert i['wilson_low']<i['p']<i['wilson_high']
    assert i['difficulty']=='Moderate'
    assert [r['Group'] for r in data['rows'][0]]==['Correct','Incorrect','Not attempted','Correct','Unavailable']
    distribution=choice_distribution(data['rows'][0])
    role={(r['Version'],r['Choice']):r['Role'] for r in distribution}
    assert role['A','A']=='Correct answer' and role['A','B']=='Distractor' and role['B','B']=='Correct answer'
    assert next(r for r in distribution if r['Choice']=='Blank' and r['Version']=='A')['Students']==1
    assert item_export_row(i)['Correct (%)']==50.0


def test_corrected_discrimination_and_kr20():
    item=[0,0,0,0,1,1,1,1];rest=list(range(8))
    r,n=corrected_point_biserial(item,rest)
    assert n==8 and r==pytest.approx(np.corrcoef(item,rest)[0,1])
    high_low=upper_lower_discrimination(item,rest)
    assert high_low['upper_lower']==1 and high_low['upper_n']==2 and high_low['lower_n']==2
    assert upper_lower_discrimination(item,[0,1,1,1,1,1,1,1])['upper_lower'] is None
    assert corrected_point_biserial([0]*8,rest)[0] is None
    assert corrected_point_biserial([0,1],[0,1])[0] is None
    assert corrected_point_biserial(list(reversed(item)),rest)[0]<0
    assert kr20([[0,0]]*4+[[1,1]]*4)==pytest.approx(1)
    assert kr20([[1,1]]*8) is None
    assert wilson_interval(0,0)==(None,None)


def test_item_rest_excludes_selected_question_and_missing_records():
    exam={'title':'Test','question_count':3,'keys':{'A':['A']*3}}
    pts=[[0,0,0],[0,0,1],[0,1,0],[0,1,1],[1,0,0],[1,0,1],[1,1,0],[1,1,1]]
    grades=[grade(i+1,['A' if p==1 else 'B' for p in row],row) for i,row in enumerate(pts)]
    data=analyze_assessment(grades,exam)
    # Complete factorial pattern: item 1 is independent of the other two.
    assert data['items'][0]['rpb']==pytest.approx(0,abs=1e-9)
    assert data['rows'][0][7]['Other questions %']==100 and data['rows'][0][4]['Other questions %']==0
    assert data['summary']['complete_n']==8 and data['summary']['kr20']==pytest.approx(0,abs=1e-12)
    assert data['items'][0]['kr20_deleted']==pytest.approx(0,abs=1e-12)


def test_question_click_selection_and_dropdown_override():
    assert selected_chart_question({'selection':{'question_pick':[{'Question':7}]}})==7
    assert selected_chart_question({'selection':{'question_pick':{'Question':[3]}}})==3
    assert selected_chart_question({'selection':{'question_pick':[]}}) is None
    assert selected_table_question({'selection':{'rows':[1]}},pd.DataFrame({'Question':[1,2,3]}))==2
    state={};sync_selection(state,'q','chart',7,10);assert state['q']==7
    state['q']=4;sync_selection(state,'q','chart',7,10);assert state['q']==4
    sync_selection(state,'q','table',2,10);assert state['q']==2
