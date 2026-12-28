from datetime import datetime, timezone
import pymongo
from pymongo import UpdateOne
from pymongo.errors import DuplicateKeyError


def now(): return datetime.now(timezone.utc)


def configure(db):
    db.courses.create_index([('name',1),('term',1)],unique=True)
    db.students.create_index([('course_id',1),('student_id',1)],unique=True)
    db.assessments.create_index([('course_id',1),('title',1)],unique=True)
    db.grades.create_index([('assessment_id',1),('student_id',1)],unique=True)
    return db


def upsert_roster(db, course_id, records):
    for r in records:
        db.students.update_one({'course_id':course_id,'student_id':r['student_id']}, {'$set':{**r,'updated_at':now()},'$setOnInsert':{'course_id':course_id,'created_at':now()}},upsert=True)


def save_grade(db, assessment, student, version, record, replace=False):
    key={'assessment_id':assessment['_id'],'student_id':student['student_id']}
    doc={**key, 'course_id':assessment['course_id'],'student_name':student['name'],'version':version,**record,'updated_at':now()}
    if replace:
        result=db.grades.update_one(key,{'$set':doc})
        if not result.matched_count: raise ValueError('Existing grade disappeared. Refresh and save again.')
    else:
        try: db.grades.insert_one({**doc,'created_at':now()})
        except DuplicateKeyError as e: raise ValueError('A grade already exists; authorize replacement explicitly.') from e
