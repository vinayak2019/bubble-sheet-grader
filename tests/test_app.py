"""Smoke test registration, scoped courses and a complete two-sheet review flow."""
import hashlib
from pathlib import Path
import mongomock
import pymongo
from streamlit.testing.v1 import AppTest
from database import configure,upsert_roster,create_course
from accounts import register_instructor
from omr import calibration

ROOT=Path(__file__).resolve().parent.parent


def setup_app(monkeypatch, name):
    monkeypatch.setenv('INSTRUCTOR_PASSWORD','test-legacy-password-123456')
    monkeypatch.setenv('REGISTRATION_CODE','test-registration-code-123456')
    monkeypatch.setenv('MONGODB_URI',f'mongodb://{name}:27017')
    monkeypatch.setenv('MONGODB_DATABASE',name)
    client=mongomock.MongoClient()
    monkeypatch.setattr(pymongo,'MongoClient',lambda *args,**kwargs:client)
    return configure(client[name])


def test_review_and_save(monkeypatch):
    db=setup_app(monkeypatch,'testgrading')
    iid=register_instructor(db,'Professor Example','prof@example.edu','instructor-test-password')
    other=register_instructor(db,'Other instructor','other@example.edu','other-test-password')
    cid=create_course(db,iid,'CHEM 121','Fall 2026')
    create_course(db,other,'Other private course','Fall 2026')
    upsert_roster(db,cid,[{'student_id':'001234','name':'Example Student','email':''},{'student_id':'001235','name':'Second Student','email':''}],iid)
    cal,_=calibration((ROOT/'demo/blank_template.png').read_bytes())
    eid=db.assessments.insert_one({'course_id':cid,'title':'Test 1','question_count':10,'keys':{'A':list('ABCDEACBDE')},'calibration':cal,'fill_threshold':.2,'confidence_gap':.03}).inserted_id
    at=AppTest.from_file(str(ROOT/'app.py'),default_timeout=30)
    at.session_state['instructor_id']=iid
    queue=[]
    for name in ('001234.png','001235.png'):
        buf=(ROOT/'demo'/name).read_bytes()
        queue.append({'name':name,'filename':name,'page':None,'data':buf,'hash':hashlib.sha256(buf).hexdigest(),'saved':False})
    at.session_state['queue_'+str(eid)]=queue
    at.run()
    assert not at.exception
    assert len(next(x for x in at.selectbox if x.label=='Course').options)==1
    at.radio(key='navigation').set_value('Assessments').run()
    assert not at.exception
    at.radio(key='navigation').set_value('Grade scans').run()
    assert not at.exception
    assert next(x for x in at.selectbox if x.label=='Roster student').value=='001234'
    assert next(x for x in at.metric if x.label=='Score').value=='10/10'
    next(x for x in at.checkbox if x.label.startswith('I reviewed')).check().run()
    next(x for x in at.button if x.label=='Save reviewed grade').click().run()
    assert not at.exception and db.grades.find_one()['score']==10
    assert next(x for x in at.selectbox if x.label=='Response sheet').value==1
    current=next(x for x in at.selectbox if x.label=='Roster student')
    assert current.value=='001235'
    assert not any('001234' in x for x in current.options)
    assert next(x for x in at.metric if x.label=='Students remaining').value=='1'
    next(x for x in at.button if 'Previous' in x.label).click().run()
    assert not at.exception and next(x for x in at.selectbox if x.label=='Response sheet').value==0
    current=next(x for x in at.selectbox if x.label=='Roster student')
    assert current.value=='001234' and current.disabled
    assert next(x for x in at.button if x.label=='Update saved grade').disabled
    next(x for x in at.button if 'Next' in x.label).click().run()
    assert not at.exception and next(x for x in at.selectbox if x.label=='Response sheet').value==1
    next(x for x in at.checkbox if x.label.startswith('I reviewed')).check().run()
    next(x for x in at.button if x.label=='Save reviewed grade').click().run()
    assert not at.exception and db.grades.count_documents({'assessment_id':eid})==2
    assert next(x for x in at.metric if x.label=='Students remaining').value=='0'
    at.radio(key='navigation').set_value('Results & export').run()
    assert not at.exception
    assert next(x for x in at.metric if x.label=='Graded').value=='2'
    reports=[x.value for x in at.dataframe if list(x.value.columns)==['Question','Response','Answer','Points']]
    assert len(reports)==1 and len(reports[0])==10
    assert list(reports[0]['Answer'])==list('ABCDEACBDE')
    assert set(reports[0]['Points'].tolist()).issubset({0,1})
    next(x for x in at.button if x.label=='Sign out').click().run()
    assert not at.exception and not any(x.label=='Course' for x in at.selectbox)


def test_signup_and_login(monkeypatch):
    db=setup_app(monkeypatch,'testaccounts')
    at=AppTest.from_file(str(ROOT/'app.py'),default_timeout=30).run()
    assert not at.exception
    at.radio(key='account_mode').set_value('Create account').run()
    vals={'Full name':'Professor New','Email address':'New@Example.edu','Choose a password':'new-password-long-enough','Confirm password':'new-password-long-enough','Instructor registration code':'test-registration-code-123456'}
    for x in at.text_input: x.set_value(vals[x.label])
    next(x for x in at.button if x.label=='Create instructor account').click().run()
    assert not at.exception and db.instructors.count_documents({'email':'new@example.edu'})==1
    assert any('Professor New' in str(x.value) for x in at.caption)
    next(x for x in at.button if x.label=='Sign out').click().run()
    assert not at.exception
    for x in at.text_input: x.set_value({'Email address':'new@example.edu','Password':'new-password-long-enough'}[x.label])
    next(x for x in at.button if x.label=='Sign in').click().run()
    assert not at.exception and any('Professor New' in str(x.value) for x in at.caption)
