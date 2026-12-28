from bson import ObjectId
import mongomock
import pytest
from database import configure,create_course,owned_courses,upsert_roster,save_grade,claim_legacy_courses,available_students,next_ungraded_index
from accounts import register_instructor,authenticate_instructor,make_password,verify_password


def test_password_storage_and_login():
    db=configure(mongomock.MongoClient().test)
    pwd='long-test-password-123'
    iid=register_instructor(db,'Professor','USER@EXAMPLE.EDU',pwd)
    stored=db.instructors.find_one({'_id':iid})
    assert pwd not in repr(stored) and stored['email']=='user@example.edu'
    assert authenticate_instructor(db,'user@example.edu',pwd)['_id']==iid
    assert authenticate_instructor(db,'user@example.edu','wrong-test-password') is None
    assert authenticate_instructor(db,'unknown@example.edu',pwd) is None
    assert make_password(pwd)!=make_password(pwd)
    assert verify_password(pwd,stored['credentials'])
    with pytest.raises(ValueError): register_instructor(db,'Duplicate','user@example.edu',pwd)


def test_course_isolation_and_migration():
    db=mongomock.MongoClient().test
    # Simulate the index and data from the previous single-account version.
    db.courses.create_index([('name',1),('term',1)],unique=True)
    legacy=db.courses.insert_one({'name':'Legacy','term':'Fall'}).inserted_id
    db.students.insert_one({'course_id':legacy,'student_id':'001','name':'Existing Student'})
    configure(db)
    assert 'name_1_term_1' not in db.courses.index_information()
    a=register_instructor(db,'A','a@example.edu','long-password-abc')
    b=register_instructor(db,'B','b@example.edu','long-password-def')
    ca=create_course(db,a,'CHEM 121','Fall')
    cb=create_course(db,b,'CHEM 121','Fall')
    assert ca!=cb and list(owned_courses(db,a))[0]['_id']==ca and list(owned_courses(db,b))[0]['_id']==cb
    assert db.courses.find_one({'_id':legacy}).get('instructor_id') is None
    assert claim_legacy_courses(db,a)==(1,0)
    assert claim_legacy_courses(db,b)==(0,0)
    assert db.courses.find_one({'_id':legacy})['instructor_id']==a
    assert db.students.find_one({'course_id':legacy})['name']=='Existing Student'
    with pytest.raises(ValueError):upsert_roster(db,ca,[{'student_id':'001','name':'Forbidden'}],b)
    upsert_roster(db,ca,[{'student_id':'001','name':'Student'}],a)
    eid=db.assessments.insert_one({'course_id':ca,'title':'Test'}).inserted_id
    exam=db.assessments.find_one({'_id':eid})
    student=db.students.find_one({'course_id':ca})
    with pytest.raises(ValueError):save_grade(db,exam,student,'A',{'score':1},b)
    save_grade(db,exam,student,'A',{'score':1},a)
    assert db.grades.count_documents({})==1


def test_queue_filter_and_advance():
    roster=[{'student_id':'1'},{'student_id':'2'},{'student_id':'3'}]
    assert available_students(roster,{'1','3'})==[{'student_id':'2'}]
    queue=[{'saved':False},{'saved':True},{'saved':False}]
    assert next_ungraded_index(queue,1)==2
    queue[2]['saved']=True
    assert next_ungraded_index(queue,2)==0
    queue[0]['saved']=True
    assert next_ungraded_index(queue,0)==0
