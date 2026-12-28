"""Validate original form geometry, blank/filled marks, PDF scans and version suggestion."""
from pathlib import Path
import hashlib
import cv2
import numpy as np
import fitz
import pytest
import mongomock
import pymongo
from streamlit.testing.v1 import AppTest
from accounts import register_instructor
from database import configure,create_course,upsert_roster
from inputs import pdf_pages
from omr import builtin_calibration,read_scan,decode_image
from studio_template import PDF_PATH,PNG_PATH,question_centers,VERSION_CENTERS,FORM_ID

ROOT=Path(__file__).resolve().parent.parent


def marked_image(cal,answers,version=None,second_version=None):
    img=decode_image(PNG_PATH.read_bytes())
    def mark(b):
        x,y,w,h=b
        cv2.circle(img,(x+w//2,y+h//2),13,(0,0,0),-1)
    for row,answer in zip(cal['rows'],answers):
        if answer:mark(row['ABCDE'.index(answer)])
    for letter in (version,second_version):
        if letter:mark(cal['version_row']['ABCDE'.index(letter)])
    return img


def encode(img):return cv2.imencode('.png',img)[1].tobytes()


def test_printable_geometry_and_blank():
    with fitz.open(PDF_PATH) as doc:
        assert len(doc)==1 and doc[0].rect.width==612 and doc[0].rect.height==792
        text=doc[0].get_text()
        assert all(str(i) in text.splitlines() for i in range(1,101))
        assert 'BubbleSheet Studio' in text
    cal,_=builtin_calibration()
    assert cal['format_id']==FORM_ID and len(cal['rows'])==100 and len(cal['version_row'])==5
    assert decode_image(PNG_PATH.read_bytes()).shape[:2]==(2200,1700)
    data,_=read_scan(PNG_PATH.read_bytes(),cal,100)
    assert data['answers']==[None]*100 and all(data['flags']) and data['version'] is None and data['version_flag']


@pytest.mark.parametrize('transform',['native','scaled','rotated','printed_pdf'])
def test_read_100_and_version(transform):
    cal,_=builtin_calibration()
    expected=list('ABCDE'*20)
    img=marked_image(cal,expected,'C')
    if transform=='scaled':img=cv2.resize(img,(1275,1650))
    if transform=='rotated':img=cv2.warpAffine(img,cv2.getRotationMatrix2D((850,1100),1.5,1.0),(1700,2200),borderValue=(255,255,255))
    if transform=='printed_pdf':
        with fitz.open(PDF_PATH) as doc:
            page=doc[0]
            for row,a in zip(question_centers(),expected):page.draw_circle(row['ABCDE'.index(a)],4.7,color=(0,0,0),fill=(0,0,0))
            page.draw_circle(VERSION_CENTERS[2],4.7,color=(0,0,0),fill=(0,0,0))
            page_data=doc.tobytes()
        raw=next(pdf_pages(page_data))[1]
    else:raw=encode(img)
    result,_=read_scan(raw,cal,100)
    assert result['answers']==expected and not any(result['flags'])
    assert result['version']=='C' and not result['version_flag']


def test_version_double_mark_and_wrong_orientation():
    cal,_=builtin_calibration()
    img=marked_image(cal,['A',None,'B'],'B','D')
    result,_=read_scan(encode(img),cal,3)
    assert result['answers']==['A',None,'B'] and result['flags'][1]
    assert result['version'] is None and result['version_flag']
    with pytest.raises(ValueError,match='orientation'):
        read_scan(encode(cv2.rotate(img,cv2.ROTATE_180)),cal,3)


def test_create_builtin_assessment_and_review_version(monkeypatch):
    monkeypatch.setenv('MONGODB_URI','mongodb://builtin-test:27017')
    monkeypatch.setenv('MONGODB_DATABASE','builtintest')
    client=mongomock.MongoClient()
    monkeypatch.setattr(pymongo,'MongoClient',lambda *a,**kw:client)
    db=configure(client.builtintest)
    iid=register_instructor(db,'Instructor','instructor@example.edu','strong-test-password')
    cid=create_course(db,iid,'CHEM 121','Fall')
    upsert_roster(db,cid,[{'student_id':'001','name':'Example Student','email':''},{'student_id':'002','name':'Second Student','email':''}],iid)
    at=AppTest.from_file(str(ROOT/'app.py'),default_timeout=30)
    at.session_state['instructor_id']=iid
    at.run();assert not at.exception
    at.radio(key='navigation').set_value('Assessments').run()
    assert not at.exception
    assert next(x for x in at.radio if x.label=='Answer sheet template').value.startswith('BubbleSheet Studio')
    next(x for x in at.text_input if x.label=='Assessment name').set_value('Test Studio')
    next(x for x in at.text_area if x.label=='Primary answer key').set_value('A B C D E')
    next(x for x in at.text_area if x.label.startswith('Additional versions')).set_value('B: D E C B A')
    next(x for x in at.button if x.label=='Save assessment').click().run()
    assert not at.exception
    exam=db.assessments.find_one({'title':'Test Studio'})
    assert exam and exam['template_id']==FORM_ID and exam['question_count']==5
    raw=encode(marked_image(exam['calibration'],list('DECBA'),'B'))
    raw2=encode(marked_image(exam['calibration'],list('ABCDE')))
    at.session_state['queue_'+str(exam['_id'])]=[{'name':name,'filename':name,'page':None,'data':buf,'hash':hashlib.sha256(buf).hexdigest(),'saved':False} for name,buf in [('001.png',raw),('002.png',raw2)]]
    at.radio(key='navigation').set_value('Grade scans').run()
    assert not at.exception
    assert next(x for x in at.selectbox if x.label=='Answer-key version').value=='B'
    assert next(x for x in at.metric if x.label=='Score').value=='5/5'
    next(x for x in at.checkbox if x.label.startswith('I reviewed')).check().run()
    next(x for x in at.button if x.label=='Save reviewed grade').click().run()
    assert not at.exception and db.grades.find_one()['automatic_version']=='B' and db.grades.find_one()['score']==5
    # Multi-version blank mark: no silent default key; manual selection mandatory.
    assert next(x for x in at.selectbox if x.label=='Answer-key version').value is None
    next(x for x in at.checkbox if x.label.startswith('I reviewed')).check().run()
    assert next(x for x in at.button if x.label=='Save reviewed grade').disabled
    next(x for x in at.selectbox if x.label=='Answer-key version').set_value('A').run()
    assert next(x for x in at.metric if x.label=='Score').value=='5/5'
    next(x for x in at.checkbox if x.label.startswith('I reviewed')).check().run()
    next(x for x in at.button if x.label=='Save reviewed grade').click().run()
    assert not at.exception and db.grades.count_documents({'assessment_id':exam['_id']})==2
