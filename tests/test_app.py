"""Smoke test the Streamlit review workflow without a live database or student data."""
import hashlib
from pathlib import Path
import mongomock
import pymongo
from streamlit.testing.v1 import AppTest
from database import configure,upsert_roster
from omr import calibration


def test_review_and_save(monkeypatch):
    monkeypatch.setenv('INSTRUCTOR_PASSWORD','test-only-password-123456')
    monkeypatch.setenv('MONGODB_URI','mongodb://localhost:27017')
    monkeypatch.setenv('MONGODB_DATABASE','testgrading')
    client=mongomock.MongoClient()
    monkeypatch.setattr(pymongo,'MongoClient',lambda *args,**kwargs:client)
    db=configure(client.testgrading)
    cid=db.courses.insert_one({'name':'CHEM 121','term':'Fall 2026'}).inserted_id
    upsert_roster(db,cid,[{'student_id':'001234','name':'Example Student','email':''}])
    root=Path(__file__).resolve().parent.parent
    cal,_=calibration((root/'demo/blank_template.png').read_bytes())
    eid=db.assessments.insert_one({'course_id':cid,'title':'Test 1','question_count':10,'keys':{'A':list('ABCDEACBDE')},'calibration':cal,'fill_threshold':.2,'confidence_gap':.03}).inserted_id
    at=AppTest.from_file(str(root/'app.py'),default_timeout=30)
    at.session_state['authenticated']=True
    buf=(root/'demo/001234.png').read_bytes()
    at.session_state['queue_'+str(eid)]=[{'name':'001234.png','filename':'001234.png','page':None,'data':buf,'hash':hashlib.sha256(buf).hexdigest(),'saved':False}]
    at.run()
    assert not at.exception
    at.radio(key='navigation').set_value('Assessments').run()
    assert not at.exception
    at.radio(key='navigation').set_value('Grade scans').run()
    assert not at.exception
    assert next(x for x in at.selectbox if x.label=='Roster student').value=='001234'
    assert next(x for x in at.metric if x.label=='Score').value=='10/10'
    next(x for x in at.checkbox if x.label.startswith('I reviewed')).check().run()
    next(x for x in at.button if x.label=='Save reviewed grade').click().run()
    assert not at.exception and db.grades.find_one()['score']==10
    at.radio(key='navigation').set_value('Results & export').run()
    assert not at.exception
    assert next(x for x in at.metric if x.label=='Graded').value=='1'
