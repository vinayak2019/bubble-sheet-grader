"""Question-level reporting: use reviewed responses, frozen keys and stored points."""
import pandas as pd
from reports import grade_summary,question_report,detailed_grade_row,individual_report_rows
from inputs import export_safe


def fixture():
    assessment={'title':'Exam 1','question_count':4,'keys':{'A':list('AAAA'),'B':list('CCCC')}}
    grade={'student_id':'001','student_name':'Example Student','version':'B','score':2,'max_points':4,'percent':50.0,
           'answers':['A','B',None,'D'],'automatic_answers':['E','B','C','D'],
           'answer_key':['A','C','C','D'],'correctness':[1,0,0,1]}
    return grade,assessment


def test_report_uses_reviewed_response_version_key_and_points():
    grade,assessment=fixture()
    rows=question_report(grade,assessment)
    assert rows==[
        {'Question':1,'Response':'A','Answer':'A','Points':1},
        {'Question':2,'Response':'B','Answer':'C','Points':0},
        {'Question':3,'Response':'Blank','Answer':'C','Points':0},
        {'Question':4,'Response':'D','Answer':'D','Points':1},
    ]
    assert sum(r['Points'] for r in rows)==grade['score']
    assert len(rows)==grade['max_points']


def test_wide_and_individual_csv_shapes():
    grade,assessment=fixture()
    wide=detailed_grade_row(grade,assessment)
    assert list(wide)[6:12]==['Q1 Response','Q1 Answer','Q1 Points','Q2 Response','Q2 Answer','Q2 Points']
    assert wide['Q3 Response']=='Blank' and wide['Q3 Answer']=='C' and wide['Q3 Points']==0
    assert grade_summary(grade)['Total Score']==2
    individual=individual_report_rows(grade,assessment)
    assert len(individual)==4 and all(r['Version']=='B' and r['Assessment']=='Exam 1' for r in individual)
    assert individual[0]['Student ID']=='001'
    csv=pd.DataFrame(individual).map(export_safe).to_csv(index=False)
    assert 'Question,Response,Answer,Points' in csv and 'Blank,C,0' in csv


def test_older_grade_fallback_and_missing_values():
    grade,assessment=fixture()
    del grade['answer_key']
    assert [r['Answer'] for r in question_report(grade,assessment)]==list('CCCC')
    grade['answers']=['A'];grade['correctness']=[1];grade['version']='Unknown'
    rows=question_report(grade,assessment)
    assert rows[1]['Response']=='Unavailable' and rows[1]['Answer']=='Unavailable' and rows[1]['Points'] is None
