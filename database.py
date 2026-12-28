from datetime import datetime, timezone
from pymongo.errors import DuplicateKeyError, OperationFailure


def now(): return datetime.now(timezone.utc)


def configure(db):
    # Create the new scoped index before removing the exact old global index.
    # Existing courses and all related documents retain their original IDs.
    db.instructors.create_index([('email',1)],unique=True)
    db.courses.create_index([('instructor_id',1),('name',1),('term',1)],unique=True,name='instructor_name_term_unique')
    for index_name, spec in db.courses.index_information().items():
        if spec.get('unique') and list(spec.get('key',[]))==[('name',1),('term',1)] and index_name=='name_1_term_1':
            try: db.courses.drop_index(index_name)
            except OperationFailure as exc:
                if exc.code!=27: raise  # Another instance may have migrated it.
    db.students.create_index([('course_id',1),('student_id',1)],unique=True)
    db.assessments.create_index([('course_id',1),('title',1)],unique=True)
    db.grades.create_index([('assessment_id',1),('student_id',1)],unique=True)
    return db


def owned_courses(db, instructor_id):
    if instructor_id is None: raise ValueError('Sign in first.')
    return db.courses.find({'instructor_id':instructor_id})


def require_course(db, instructor_id, course_id):
    if instructor_id is None or not db.courses.find_one({'_id':course_id,'instructor_id':instructor_id},{'_id':1}):
        raise ValueError('This course is not available to your account.')


def create_course(db,instructor_id,name,term):
    if instructor_id is None: raise ValueError('Sign in first.')
    if not name.strip() or not term.strip(): raise ValueError('Course name and term are required.')
    return db.courses.insert_one({'instructor_id':instructor_id,'name':name.strip(),'term':term.strip(),'created_at':now()}).inserted_id


def claim_legacy_courses(db,instructor_id):
    """Caller must verify the old shared password independently before use."""
    if instructor_id is None: raise ValueError('Sign in first.')
    claimed=conflicts=0
    for c in db.courses.find({'instructor_id':None},{'_id':1}):
        try:
            r=db.courses.update_one({'_id':c['_id'],'instructor_id':None},{'$set':{'instructor_id':instructor_id,'claimed_at':now()}})
            claimed+=r.modified_count
        except DuplicateKeyError:
            conflicts+=1
    return claimed,conflicts


def upsert_roster(db, course_id, records, instructor_id):
    require_course(db,instructor_id,course_id)
    for r in records:
        # Explicit allowlist prevents accidental changes to ownership or course ID.
        fields={'student_id':r['student_id'],'name':r['name'],'email':r.get('email',''),'updated_at':now()}
        db.students.update_one({'course_id':course_id,'student_id':r['student_id']}, {'$set':fields,'$setOnInsert':{'course_id':course_id,'created_at':now()}},upsert=True)


def save_grade(db, assessment, student, version, record, instructor_id, replace=False):
    require_course(db,instructor_id,assessment['course_id'])
    if not db.assessments.find_one({'_id':assessment['_id'],'course_id':assessment['course_id']},{'_id':1}):
        raise ValueError('The assessment is not available.')
    if not db.students.find_one({'course_id':assessment['course_id'],'student_id':student['student_id']},{'_id':1}):
        raise ValueError('The student is not on this roster.')
    key={'assessment_id':assessment['_id'],'student_id':student['student_id']}
    doc={**record,**key,'course_id':assessment['course_id'],'student_name':student['name'],'version':version,'updated_at':now()}
    if replace:
        result=db.grades.update_one(key,{'$set':doc})
        if not result.matched_count: raise ValueError('Existing grade disappeared. Refresh and save again.')
    else:
        try: db.grades.insert_one({**doc,'created_at':now()})
        except DuplicateKeyError as e: raise ValueError('This student has already been graded. Select an ungraded student.') from e


def available_students(students, graded_ids):
    """Filter every unsaved sheet's dropdown using the assessment's saved grades."""
    return [s for s in students if s['student_id'] not in graded_ids]


def next_ungraded_index(queue,index):
    """Advance to the next unsaved sheet, wrapping to any previously skipped sheet."""
    for i in list(range(index+1,len(queue)))+list(range(index)):
        if not queue[i].get('saved'): return i
    return index
