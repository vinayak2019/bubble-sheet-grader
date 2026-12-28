import cv2
import numpy as np
import pandas as pd
import pytest
import mongomock
from omr import calibration,read_scan,score
from inputs import parse_key,read_roster,roster_records,export_safe,pdf_pages
from database import configure,save_grade,upsert_roster,create_course
from accounts import register_instructor


def encode(im):return cv2.imencode('.png',im)[1].tobytes()


def synthetic():
    im=np.full((2200,1700,3),255,np.uint8)
    for x,y in [(50,50),(1610,50),(50,2110),(1610,2110)]:cv2.rectangle(im,(x,y),(x+40,y+40),(0,0,0),-1)
    for c in range(4):
        for r in range(5):
            for k in range(5):cv2.circle(im,(130+c*400+k*55,300+r*100),15,(0,0,0),2)
    return im


def mark(im,cal,q,k):
    x,y,w,h=cal['rows'][q][k]
    cv2.circle(im,(x+cal['roi'][0]+w//2,y+cal['roi'][1]+h//2),13,(0,0,0),-1)


def test_blank_template_and_marked_scan():
    image=synthetic()
    cal,_=calibration(encode(image))
    assert len(cal['rows'])==20
    blank,_=read_scan(encode(image),cal,20)
    assert blank['answers']==[None]*20 and all(blank['flags'])
    for i in range(20):mark(image,cal,i,i%5)
    read,_=read_scan(encode(image),cal,20)
    assert read['answers']==list('ABCDE'*4) and not any(read['flags'])
    # Two equal marks should require review.
    mark(image,cal,0,1)
    read,_=read_scan(encode(image),cal,20)
    assert read['flags'][0]


def test_alignment_scaled_scan():
    image=synthetic();cal,_=calibration(encode(image))
    for q in range(20):mark(image,cal,q,2)
    scan=cv2.resize(image,(1360,1760))
    read,_=read_scan(encode(scan),cal,20)
    assert read['answers']==['C']*20


def test_missing_markers():
    with pytest.raises(ValueError):calibration(encode(np.full((2200,1700,3),255,np.uint8)))


def test_key_and_score():
    assert parse_key('["A", "B", null]')==['A','B']
    assert parse_key('A, b c')==list('ABC')
    with pytest.raises(ValueError):parse_key('A X E')
    assert score(['A',None,'B'],list('ABC'))=={'score':1,'max_points':3,'percent':33.33,'correctness':[1,0,0]}


def test_roster():
    df=read_roster(b'ID,Student\n001,Example\n','roster.csv')
    r=roster_records(df,'ID','Student')
    assert r[0]['student_id']=='001'
    with pytest.raises(ValueError):roster_records(pd.concat([df,df],ignore_index=True),'ID','Student')
    assert export_safe('=1+1')=="'=1+1"


def test_mongo_persistence_logic():
    db=configure(mongomock.MongoClient().grading)
    iid=register_instructor(db,'Instructor','test@example.edu','secure-test-password')
    c=create_course(db,iid,'CHEM 121','Fall')
    upsert_roster(db,c,[{'student_id':'001','name':'Example','email':''}],iid)
    upsert_roster(db,c,[{'student_id':'001','name':'Updated Example','email':''}],iid)
    assert db.students.count_documents({'course_id':c})==1
    student=db.students.find_one({'course_id':c})
    eid=db.assessments.insert_one({'course_id':c,'title':'Quiz'}).inserted_id
    exam=db.assessments.find_one({'_id':eid})
    save_grade(db,exam,student,'A',score(['A'],['A']),iid)
    with pytest.raises(ValueError):save_grade(db,exam,student,'A',score(['B'],['A']),iid)
    save_grade(db,exam,student,'A',score(['B'],['A']),iid,replace=True)
    assert db.grades.count_documents({})==1 and db.grades.find_one()['score']==0


def test_pdf_render():
    import fitz
    doc=fitz.open();doc.new_page();doc.new_page();data=doc.tobytes();doc.close()
    assert [n for n,_ in pdf_pages(data)]==[1,2]
    with pytest.raises(ValueError):list(pdf_pages(data,max_pages=1))
