import os
from pathlib import Path
import mongomock,pymongo
from streamlit.testing.v1 import AppTest
from accounts import register_instructor
from database import configure,create_course,upsert_roster,save_grade
from omr import score

ROOT=Path(__file__).resolve().parents[1]


def test_dashboard_groups_by_question_and_version(monkeypatch):
    monkeypatch.setenv('MONGODB_URI','mongodb://insights-test:27017')
    monkeypatch.setenv('MONGODB_DATABASE','insights_test')
    client=mongomock.MongoClient();monkeypatch.setattr(pymongo,'MongoClient',lambda *a,**kw:client)
    db=configure(client.insights_test)
    user=register_instructor(db,'Professor','insights@example.edu','long-password-test')
    cid=create_course(db,user,'CHEM 121','Fall')
    upsert_roster(db,cid,[{'student_id':str(i),'name':f'Student {i}','email':''} for i in range(1,6)],user)
    eid=db.assessments.insert_one({'course_id':cid,'title':'Test','question_count':3,'keys':{'A':list('AAA'),'B':list('BBB')},'calibration':{'rows':[[],[],[]]}}).inserted_id
    exam=db.assessments.find_one({'_id':eid})
    for i,version,responses in [(1,'A',['A','A','A']),(2,'A',['B','A','B']),(3,'A',[None,'A','B']),(4,'B',['B','A','B'])]:
        st=db.students.find_one({'course_id':cid,'student_id':str(i)})
        key=exam['keys'][version]
        record={**score(responses,key),'answers':responses,'automatic_answers':responses,'answer_key':key,'low_confidence':[False]*3,'source_name':f'{i}.png','manual_entry':False}
        save_grade(db,exam,st,version,record,user)
    at=AppTest.from_file(str(ROOT/'app.py'),default_timeout=30)
    at.session_state['instructor_id']=user
    at.run();at.radio(key='navigation').set_value('Results & export').run()
    assert not at.exception
    assert next(m for m in at.metric if m.label=='Correct').value=='2'
    assert next(m for m in at.metric if m.label=='Incorrect').value=='1'
    assert next(m for m in at.metric if m.label=='Not attempted').value=='1'
    assert next(m for m in at.metric if m.label=='Not graded').value=='1'
    assert {tab.label for tab in at.tabs}>={'Correct (2)','Incorrect (1)','Not attempted (1)'}
    next(x for x in at.selectbox if x.label=='Question to inspect').set_value(2).run()
    assert not at.exception and next(m for m in at.metric if m.label=='Correct').value=='3'
    next(x for x in at.selectbox if x.label=='Analyze test version').set_value('B').run()
    assert not at.exception and next(m for m in at.metric if m.label=='Analyzed grades').value=='1'
    next(x for x in at.selectbox if x.label=='Question to inspect').set_value(2).run()
    assert not at.exception and next(m for m in at.metric if m.label=='Incorrect').value=='1'
