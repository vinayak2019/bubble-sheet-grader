from __future__ import annotations
import hashlib
import os
import re
import time
from pathlib import Path

import cv2
import pandas as pd
import pymongo
import streamlit as st
from pymongo.errors import (PyMongoError, DuplicateKeyError, ConfigurationError, InvalidURI,
                            InvalidName, OperationFailure, ConnectionFailure, ServerSelectionTimeoutError)

from database import (configure, now, save_grade, upsert_roster, owned_courses, create_course,
                      require_course, claim_legacy_courses, available_students, next_ungraded_index)
from accounts import register_instructor, authenticate_instructor, secret_matches
from inputs import export_safe, parse_key, pdf_pages, read_roster, roster_records
from omr import CHOICES, annotate, calibration, builtin_calibration, decode_image, read_scan, score
from studio_template import FORM_ID, PDF_PATH
from reports import grade_summary, question_report, detailed_grade_row, individual_report_rows
from insights_ui import render_assessment_insights

st.set_page_config(page_title='BubbleSheet Studio', page_icon='📝', layout='wide')
st.markdown('''<style>
.block-container {max-width: 1260px; padding-top: 2.1rem; padding-bottom: 3rem;}
[data-testid="stMetric"] {background: rgba(120,130,150,.065); border: 1px solid rgba(120,130,150,.18); padding: 16px; border-radius: 12px;}
[data-testid="stMetricLabel"] {font-weight: 600;}
[data-testid="stDataFrame"] {border-radius: 8px; overflow: hidden;}
</style>''', unsafe_allow_html=True)


def setting(name, default=''):
    val=os.environ.get(name)
    if val is not None: return val
    try: return st.secrets.get(name,default)
    except (FileNotFoundError, st.errors.StreamlitSecretNotFoundError): return default


def authenticate(db):
    """A fresh server-side session is required for each instructor."""
    instructor_id=st.session_state.get('instructor_id')
    if instructor_id is not None:
        account=db.instructors.find_one({'_id':instructor_id,'active':True},{'credentials':0})
        if account: return account
        st.session_state.clear()
    st.title('BubbleSheet Studio')
    st.caption('Sign in to your private instructor workspace.')
    mode=st.radio('Account',['Sign in','Create account'],horizontal=True,key='account_mode',label_visibility='collapsed')
    if mode=='Sign in':
        with st.form('login',clear_on_submit=True):
            email=st.text_input('Email address',max_chars=254)
            password=st.text_input('Password',type='password',max_chars=256)
            if st.form_submit_button('Sign in',type='primary'):
                if time.time()<st.session_state.get('login_retry_at',0):
                    st.warning('Please wait briefly before trying again.')
                else:
                    user=authenticate_instructor(db,email,password)
                    if user:
                        st.session_state.clear()
                        st.session_state['instructor_id']=user['_id']
                        st.rerun()
                    st.session_state['login_retry_at']=time.time()+2
                    st.error('Incorrect email or password.')
    else:
        reg_code=str(setting('REGISTRATION_CODE'))
        legacy=str(setting('INSTRUCTOR_PASSWORD'))
        if len(reg_code)<12 or reg_code in ('REPLACE_WITH_A_LONG_UNIQUE_CODE','YOUR_REGISTRATION_CODE') or (legacy and secret_matches(reg_code,legacy)):
            st.info('Account creation is closed. The app administrator must configure a distinct REGISTRATION_CODE (at least 12 characters) in Streamlit Secrets.')
        else:
            with st.form('register',clear_on_submit=True):
                name=st.text_input('Full name',max_chars=120)
                email=st.text_input('Email address',max_chars=254)
                password=st.text_input('Choose a password',type='password',max_chars=256,help='At least 12 characters.')
                confirm=st.text_input('Confirm password',type='password',max_chars=256)
                invite=st.text_input('Instructor registration code',type='password',max_chars=256)
                if st.form_submit_button('Create instructor account',type='primary'):
                    if not secret_matches(invite,reg_code): st.error('Incorrect registration code.')
                    elif password!=confirm: st.error('Passwords do not match.')
                    else:
                        try:
                            iid=register_instructor(db,name,email,password)
                            st.session_state.clear()
                            st.session_state['instructor_id']=iid
                            st.rerun()
                        except ValueError as exc: st.error(str(exc))
    st.stop()


def legacy_migration(db, account):
    """Legacy roster data is invisible until an authorized owner claims it."""
    if not db.courses.count_documents({'instructor_id':None}): return
    legacy=str(setting('INSTRUCTOR_PASSWORD'))
    if len(legacy)<12 or legacy=='REPLACE_WITH_A_LONG_UNIQUE_PASSWORD': return
    with st.expander('Import courses from the previous single-instructor version'):
        st.caption('Only the original administrator should claim these courses. Existing rosters, assessments and grades stay attached to their original courses. Claim before creating duplicates.')
        with st.form('legacy_claim',clear_on_submit=True):
            pw=st.text_input('Previous shared instructor password',type='password',max_chars=256)
            sure=st.checkbox('I am authorized to take ownership of the older course records.')
            if st.form_submit_button('Claim older courses'):
                if not sure: st.warning('Confirm authorization before claiming courses.')
                elif not secret_matches(pw,legacy): st.error('Incorrect previous instructor password.')
                else:
                    claimed, conflicts=claim_legacy_courses(db,account['_id'])
                    st.session_state['claim_notice']=f'Claimed {claimed} older course(s). {conflicts} same-name conflicts remain unassigned.'
                    st.rerun()


class MongoStartupError(Exception):
    """Only expose a predefined, credential-free diagnosis to the UI."""
    def __init__(self, stage, code, explanation):
        self.stage=stage
        self.code=code
        self.explanation=explanation
        super().__init__(f'{stage} · {code}: {explanation}')


def diagnose_mongo_error(exc, stage):
    # Inspect server errors locally to categorize them. Never display or log raw
    # exception text: it can contain hosts, user names, connection data or records.
    raw=str(exc).lower()
    code=getattr(exc,'code',None)
    if isinstance(exc, InvalidName) or stage=='Select database':
        result=('MONGO-DB-NAME','MONGODB_DATABASE is invalid. Use a simple database name such as bubble_grading.')
    elif isinstance(exc, InvalidURI) or (stage=='Read connection URI' and isinstance(exc,ValueError)):
        result=('MONGO-URI','The connection URI is not valid. Copy the Drivers connection string from Atlas, replace its password placeholder, and URL-encode special characters in the username/password.')
    elif isinstance(exc, OperationFailure) and (code==18 or 'authentication failed' in raw or 'bad auth' in raw):
        result=('MONGO-AUTH','Atlas rejected the database credentials. Use a Database Access user (not your Atlas web login), verify its password and cluster, and URL-encode special characters. For Atlas SRV connections, retain the generated authentication settings.')
    elif stage=='Create database indexes' and (isinstance(exc,DuplicateKeyError) or code in (11000,11001,12582)):
        result=('MONGO-DUPLICATES','MongoDB is reachable, but the unique indexes could not be created because existing records conflict. Inspect duplicates before modifying any data. Do not delete the database.')
    elif stage=='Create database indexes' and code in (85,86):
        result=('MONGO-INDEX-CONFLICT','MongoDB is reachable, but an existing index has incompatible settings. Inspect the indexes and back up data before changing them.')
    elif isinstance(exc,OperationFailure) and (code==13 or 'not authorized' in raw or 'unauthorized' in raw):
        result=('MONGO-PERMISSION','The connected database user lacks a required permission. Grant the readWrite role on the database named in MONGODB_DATABASE, including permission to create indexes.')
    elif any(t in raw for t in ('certificate verify failed','certificate_verify_failed','ssl handshake','tls handshake','certificate has expired')):
        result=('MONGO-TLS','The TLS connection failed. Verify the Atlas host and cluster status, the Streamlit network allowlist, and the deployment dependencies. Do not disable certificate verification.')
    elif any(t in raw for t in ('dns query','dns operation','dns resolution','nxdomain','nameserver','name or service not known','no such host','srv record','query name does not exist','nodename nor servname','temporary failure in name resolution')):
        result=('MONGO-DNS','The cluster hostname or DNS/SRV resolution failed. Copy a fresh Atlas Drivers connection string and verify the cluster is active. Ensure you did not leave any host placeholders.')
    elif isinstance(exc, (ServerSelectionTimeoutError,ConnectionFailure)):
        result=('MONGO-NETWORK','The server was not reachable in time. Check Atlas Network Access for the Streamlit Community Cloud outbound IPs, confirm the cluster is running, and verify the hostname. An IP allowlist or TLS problem can also cause this timeout.')
    elif isinstance(exc,ConfigurationError) or stage=='Read connection URI':
        result=('MONGO-CONFIG','MongoDB rejected the connection configuration. Verify the URI, encoded credentials, DNS, and driver dependencies. Use the Drivers connection string supplied by Atlas.')
    elif stage=='Create database indexes':
        result=('MONGO-INDEX','MongoDB responded to the ping, but index initialization failed. Verify database permissions and existing indexes. Do not delete data to troubleshoot.')
    else:
        result=('MONGO-CONNECTION','MongoDB did not complete the connection check. Review the cluster status, Atlas Database Access, and Network Access.')
    return MongoStartupError(stage,*result)


@st.cache_resource(show_spinner=False)
def connect(uri, name):
    client=None
    stage='Read connection URI'
    try:
        if not uri.startswith(('mongodb://','mongodb+srv://')):
            raise ValueError('Invalid MongoDB URI scheme')
        client=pymongo.MongoClient(uri,serverSelectionTimeoutMS=15000,connectTimeoutMS=10000,maxPoolSize=10,appname='BubbleSheetStudio')
        stage='Select database'
        db=client[name]
        stage='Ping MongoDB'
        client.admin.command('ping')
        stage='Create database indexes'
        return configure(db)
    except (PyMongoError,ValueError) as exc:
        if client is not None:
            try: client.close()
            except Exception: pass
        raise diagnose_mongo_error(exc,stage) from None


def load_db():
    uri=str(setting('MONGODB_URI')).strip()
    name=str(setting('MONGODB_DATABASE','bubble_grading')).strip()
    if not uri:
        st.error('MongoDB is not configured. Add MONGODB_URI to Streamlit Secrets or environment variables.')
        st.stop()
    try:
        with st.spinner('Connecting to MongoDB…'):
            return connect(uri,name)
    except MongoStartupError as exc:
        st.error('MongoDB startup failed')
        st.markdown(f'**Failed step:** {exc.stage}  \n**Diagnostic code:** `{exc.code}`')
        st.info(exc.explanation)
        st.caption('The diagnostic is safe to share. The application never displays your MongoDB URI, raw server errors, or credentials.')
        st.markdown('[Atlas connection troubleshooting](https://www.mongodb.com/docs/atlas/troubleshoot-connection/) · [Streamlit Community Cloud IP addresses](https://docs.streamlit.io/deploy/streamlit-community-cloud/status#ip-addresses)')
        if st.button('Retry connection',type='primary',key='retry_mongo'):
            st.rerun()
        st.stop()


def label_course(c): return f"{c['name']}  ·  {c['term']}"


def get_course(db, key):
    courses=list(owned_courses(db,st.session_state['instructor_id']).sort([('term',-1),('name',1)]))
    if not courses:
        st.info('Create a course and upload its roster on the Courses & rosters page.')
        return None
    mapping={str(c['_id']):c for c in courses}
    chosen=st.selectbox('Course',list(mapping),format_func=lambda x:label_course(mapping[x]),key=key)
    return mapping[chosen]


def get_assessment(db,c,key):
    exams=list(db.assessments.find({'course_id':c['_id']},{'preview':0}).sort('title',1))
    if not exams:
        st.info('Create an assessment and calibrate a blank answer sheet first.')
        return None
    mapping={str(e['_id']):e for e in exams}
    chosen=st.selectbox('Assessment',list(mapping),format_func=lambda x:mapping[x]['title'],key=key)
    return mapping[chosen]


def choose_column(cols, candidates, *, key, blank=True, label):
    opts=['— None —',*cols] if blank else cols
    lowered={str(c).strip().lower():c for c in cols}
    guessed=next((lowered[c] for c in candidates if c in lowered),None)
    val=st.selectbox(label,opts,index=opts.index(guessed) if guessed in opts else 0,key=key)
    return None if val=='— None —' else val


def courses_page(db):
    iid=st.session_state['instructor_id']
    st.header('Courses & rosters')
    st.caption('Create reusable course rosters. Import a CSV or Excel file, then map its columns.')
    if st.session_state.get('claim_notice'): st.info(st.session_state.pop('claim_notice'))
    legacy_migration(db,{'_id':iid})
    with st.expander('Create a course',expanded=db.courses.count_documents({'instructor_id':iid})==0):
        with st.form('new_course',clear_on_submit=True):
            a,b=st.columns(2)
            name=a.text_input('Course name',placeholder='CHEM 121 · General Chemistry I')
            term=b.text_input('Term / section',placeholder='Fall 2026 · Section 1')
            if st.form_submit_button('Create course',type='primary'):
                if not name.strip() or not term.strip(): st.error('Course name and term are required.')
                else:
                    try:
                        create_course(db,iid,name,term)
                        st.success('Course created.')
                    except DuplicateKeyError: st.warning('That course and term already exist.')
    c=get_course(db,'roster_course')
    if not c: return
    cid=str(c['_id'])
    existing=list(db.students.find({'course_id':c['_id']},{'_id':0,'student_id':1,'name':1,'email':1}).sort('name',1))
    m1,m2=st.columns(2)
    m1.metric('Enrolled students',len(existing)); m2.metric('Assessments',db.assessments.count_documents({'course_id':c['_id']}))
    st.subheader('Upload roster')
    upload=st.file_uploader('CSV or Excel file',type=['csv','xlsx'],key='roster_file_'+cid)
    st.download_button('Get example roster CSV',data='student_id,student_name,email\n001234,Alex Example,alex@example.edu\n001235,Jordan Example,jordan@example.edu\n',file_name='example_roster.csv',mime='text/csv')
    if upload:
        try:
            frame=read_roster(upload.getvalue(),upload.name)
            cols=list(frame.columns)
            st.write('Map columns')
            a,b,d=st.columns(3)
            with a: ident=choose_column(cols,['student_id','student id','sis user id','id','sis login id','banner id'],key='id_'+cid,label='Student ID',blank=False)
            with b: mode=st.radio('Name format',['Full name','First and last name'],horizontal=False,key='mode_'+cid)
            with d: email=choose_column(cols,['email','email address','student email'],key='email_'+cid,label='Email (optional)')
            if mode=='Full name':
                full=choose_column(cols,['student_name','student name','name','student','full name'],key='full_'+cid,label='Full name column',blank=False); first=last=None
            else:
                full=None
                a,b=st.columns(2)
                with a: first=choose_column(cols,['first_name','first name','first','given name'],key='first_'+cid,label='First name',blank=False)
                with b: last=choose_column(cols,['last_name','last name','last','surname'],key='last_'+cid,label='Last name',blank=False)
            chosen_columns=[x for x in (ident,full,first,last,email) if x is not None]
            if len(set(chosen_columns))!=len(chosen_columns): raise ValueError('Map each role to a different column.')
            records=roster_records(frame,ident,full,first,last,email)
            st.dataframe(pd.DataFrame(records).head(12),hide_index=True,use_container_width=True)
            st.caption(f'{len(records)} validated records. Existing IDs are updated; students missing from the upload are not deleted.')
            if st.button('Import / update roster',type='primary',key='import_'+cid):
                upsert_roster(db,c['_id'],records,iid)
                st.session_state['roster_notice']=f'Imported or updated {len(records)} students.'
                st.rerun()
        except Exception as exc:
            if isinstance(exc,PyMongoError): raise
            st.error(f'Roster could not be imported: {str(exc)[:250]}')
    if st.session_state.get('roster_notice'): st.success(st.session_state.pop('roster_notice'))
    st.subheader('Current roster')
    if existing:
        st.dataframe(pd.DataFrame(existing),hide_index=True,use_container_width=True)
    else: st.info('No students have been imported yet.')


def assessments_page(db):
    st.header('Assessments')
    st.caption('Save a blank answer-sheet layout and one or more answer keys for an assessment.')
    c=get_course(db,'exam_course')
    if not c: return
    cid=str(c['_id'])
    exams=list(db.assessments.find({'course_id':c['_id']},{'preview':0}).sort('title',1))
    if exams:
        st.dataframe(pd.DataFrame([{'Assessment':e['title'],'Questions':e['question_count'],'Versions':', '.join(e['keys']),'Calibrated rows':len(e['calibration']['rows'])} for e in exams]),hide_index=True,use_container_width=True)
    st.subheader('Create assessment')
    title=st.text_input('Assessment name',placeholder='Test 1',key='title_'+cid)
    a,b=st.columns(2)
    version=a.text_input('Primary answer-key version',value='A',key='version_'+cid)
    keyfile=b.file_uploader('Answer-key JSON (optional)',type=['json'],key='keyfile_'+cid)
    raw=st.text_area('Primary answer key',placeholder='A B C D E A C B ...',key='key_'+cid,help='Paste A–E separated by spaces/commas, or a JSON list. An uploaded JSON overrides this text.')
    extra=st.text_area('Additional versions (optional, one per line)',placeholder='B: D C B A E ...\nC: A E D B C ...',key='extra_'+cid)
    source=st.radio('Answer sheet template',['BubbleSheet Studio · 100 questions','Upload a custom blank sheet'],horizontal=True,key='template_source_'+cid)
    built_in=source.startswith('BubbleSheet Studio')
    template=None
    if built_in:
        st.download_button('Download the printable 100-question PDF',PDF_PATH.read_bytes(),file_name=PDF_PATH.name,mime='application/pdf',key='download_studio_'+cid)
        st.caption('US Letter, portrait, print at Actual size (100%). The form is pre-calibrated. Use the first N questions for an assessment with N answers.')
    else:
        template=st.file_uploader('Blank answer sheet (one page)',type=['png','jpg','jpeg','tif','tiff','pdf'],key='template_'+cid)
    with st.expander('Template calibration and confidence settings'):
        if not built_in:
            a,b,d=st.columns(3)
            ncol=a.number_input('Question columns',1,6,4,1,key='cols_'+cid)
            minb=b.number_input('Minimum bubble width (normalized px)',8,60,15,1,key='min_'+cid)
            maxb=d.number_input('Maximum bubble width (normalized px)',10,100,50,1,key='max_'+cid)
        else:
            ncol,minb,maxb=4,15,50
            st.caption('Fixed geometry: 100 questions, A-E choices and A-E version bubbles. No manual marker or bubble-width calibration.')
        a,b=st.columns(2)
        fill=a.slider('Net fill threshold',.05,.8,.20,.01,key='fill_'+cid,help='For Studio forms, the fraction of the bubble interior marked dark. For custom templates, extra dark fill beyond the blank template outline.')
        gap=b.slider('Confidence gap',.00,.30,.03,.01,key='gap_'+cid)
    if not built_in and not template: return
    try:
        if built_in:
            signature=FORM_ID
            ckey='calibrated_'+cid
            if st.session_state.get(ckey,{}).get('signature')!=signature:
                cal,preview=builtin_calibration()
                st.session_state[ckey]={'signature':signature,'cal':cal,'preview':preview}
            current=st.session_state[ckey];cal=current['cal'];preview=current['preview']
            st.success('Built-in Studio form ready: 100 questions and a separate test-version row.')
            with st.expander('View printable sheet'):
                st.image(preview,caption='Original BubbleSheet Studio form.',use_container_width=True)
            confirm=True
        else:
            if int(minb)>int(maxb): raise ValueError('Minimum bubble width must not exceed maximum.')
            data=template.getvalue()
            if len(data)>20*1024*1024: raise ValueError('Template exceeds 20 MB.')
            if template.name.lower().endswith('.pdf'):
                data=next(pdf_pages(data,max_pages=1))[1]
            signature=hashlib.sha256(data).hexdigest()+f':{ncol}:{minb}:{maxb}'
            ckey='calibrated_'+cid
            if st.session_state.get(ckey,{}).get('signature')!=signature:
                with st.spinner('Detecting marker positions and answer rows…'):
                    cal,preview=calibration(data,int(ncol),int(minb),int(maxb))
                st.session_state[ckey]={'signature':signature,'cal':cal,'preview':preview}
            current=st.session_state[ckey]; cal=current['cal']; preview=current['preview']
            st.success(f"Detected {len(cal['rows'])} five-choice rows, numbered in column-major order.")
            st.image(preview,caption='Calibration preview · verify that each row number matches the printed sheet.',use_container_width=True)
            confirm=st.checkbox('I verified the detected row numbering and bubble positions.',key='cal_confirm_'+cid+'_'+signature[:12])
        if st.button('Save assessment',type='primary',disabled=not confirm,key='create_exam_'+cid):
            if not title.strip() or not version.strip(): raise ValueError('Assessment and version names are required.')
            def version_name(value):
                v=value.strip()
                if built_in:
                    v=v.upper()
                    if v not in list(CHOICES): raise ValueError('The Studio form supports version labels A, B, C, D or E only.')
                if not re.fullmatch(r'[A-Za-z0-9 _-]{1,30}',v): raise ValueError('Version names must be 1–30 letters, numbers, spaces, underscores or hyphens.')
                return v
            keys={version_name(version):parse_key(keyfile.getvalue().decode('utf-8-sig') if keyfile else raw)}
            for line in extra.splitlines():
                if not line.strip(): continue
                v,sep,k=line.partition(':')
                if not sep: raise ValueError('Use Version: ANSWERS on each additional line.')
                v=version_name(v)
                if v in keys: raise ValueError(f'Duplicate version {v}.')
                keys[v]=parse_key(k)
            n=len(next(iter(keys.values())))
            if any(len(k)!=n for k in keys.values()): raise ValueError('All versions must have the same number of questions.')
            if n>len(cal['rows']): raise ValueError(f'Key has {n} questions but only {len(cal["rows"])} rows were found.')
            try:
                require_course(db,st.session_state['instructor_id'],c['_id'])
                db.assessments.insert_one({'course_id':c['_id'],'title':title.strip(),'keys':keys,'question_count':n,'calibration':cal,'template_id':cal.get('format_id','custom'),'fill_threshold':float(fill),'confidence_gap':float(gap),'created_at':now()})
                st.success('Assessment saved. You can now grade scanned sheets.')
            except DuplicateKeyError: st.error('An assessment with this name already exists in the course. Use a distinct name.')
    except (ValueError,RuntimeError,cv2.error,UnicodeError) as exc:
        st.error(f'Calibration / assessment not saved: {str(exc)[:300]}')


def match_student(filename,students):
    stem=Path(filename).stem.casefold().strip()
    direct=[s['student_id'] for s in students if stem in {s['student_id'].casefold(),s['name'].casefold()}]
    return direct[0] if len(direct)==1 else None


def queue_upload(files):
    if sum(f.size for f in files)>100*1024*1024: raise ValueError('Batch exceeds 100 MB. Use smaller batches.')
    queue=[]
    rendered_size=0
    for f in files:
        data=f.getvalue()
        if f.name.lower().endswith('.pdf'):
            iterable=pdf_pages(data,max_pages=200)
        else: iterable=[(None,data)]
        for page,buf in iterable:
            if len(queue)>=200: raise ValueError('Batch exceeds 200 pages.')
            rendered_size+=len(buf)
            if rendered_size>250*1024*1024: raise ValueError('Rendered batch exceeds 250 MB. Split into smaller batches.')
            name=f'{f.name} · page {page}' if page is not None else f.name
            queue.append({'name':name,'filename':f.name,'page':page,'data':buf,'hash':hashlib.sha256(buf).hexdigest(),'saved':False})
    return queue


def grading_page(db):
    st.header('Grade scanned sheets')
    st.caption('Review the current scan, choose an ungraded student, and save. The next ungraded scan opens automatically. Use Previous or Next to navigate the batch.')
    iid=st.session_state['instructor_id']
    a,b=st.columns(2)
    with a: c=get_course(db,'grade_course')
    if not c: return
    with b: exam=get_assessment(db,c,'grade_exam_'+str(c['_id']))
    if not exam: return
    sid=str(exam['_id']); qkey='queue_'+sid
    students=list(db.students.find({'course_id':c['_id']}).sort('name',1))
    if not students: st.warning('Upload a roster for this course before grading.'); return
    student_map={s['student_id']:s for s in students}
    # Query the database every rerun, including after a save or a second session saves.
    graded_ids=set(db.grades.distinct('student_id',{'assessment_id':exam['_id']}))
    ungraded=available_students(students,graded_ids)
    available_map={s['student_id']:s for s in ungraded}
    a,b=st.columns(2)
    a.metric('Graded roster students',len(set(student_map)&graded_ids))
    b.metric('Students remaining',len(ungraded))
    f=st.file_uploader('Upload response scans',type=['png','jpg','jpeg','tif','tiff','pdf'],accept_multiple_files=True,key='scans_'+sid,help='Each image, or each page of a PDF, is treated as one response sheet.')
    a,b=st.columns(2)
    if a.button('Load scan batch',type='primary',disabled=not f,key='load_'+sid):
        try:
            with st.spinner('Preparing response sheets…'):
                q=queue_upload(f)
            st.session_state[qkey]=q
            st.session_state['run_'+sid]=st.session_state.get('run_'+sid,0)+1
        except Exception as exc: st.error(f'Cannot load batch: {str(exc)[:200]}')
    if b.button('Clear batch',disabled=not st.session_state.get(qkey),key='clear_'+sid):
        st.session_state.pop(qkey,None); st.rerun()
    queue=st.session_state.get(qkey,[])
    if not queue: return
    total=len(queue); done=sum(bool(item.get('saved')) for item in queue)
    st.progress(done/total,text=f'{done} of {total} sheets saved')
    if done==total: st.success('All sheets in this batch have been graded. Use Previous to inspect saved grades.')
    if not ungraded: st.success('Every student in this roster has a saved grade for this assessment.')
    notice_key='grade_notice_'+sid
    if st.session_state.get(notice_key): st.success(st.session_state.pop(notice_key))
    run=st.session_state.get('run_'+sid,0)
    page_key=f'page_{sid}_{run}'
    pending_key=f'pending_page_{sid}_{run}'
    if pending_key in st.session_state:
        st.session_state[page_key]=st.session_state.pop(pending_key)
    idx=st.selectbox('Response sheet',range(total),format_func=lambda i:('✓ ' if queue[i].get('saved') else '')+f'{i+1}. {queue[i]["name"]}',key=page_key)
    a,m,b=st.columns([1,2,1])
    a.button('← Previous',key='prev_'+page_key,disabled=idx==0,on_click=lambda:st.session_state.__setitem__(page_key,idx-1),use_container_width=True)
    m.caption(f'Sheet {idx+1} of {total}')
    b.button('Next →',key='next_'+page_key,disabled=idx==total-1,on_click=lambda:st.session_state.__setitem__(page_key,idx+1),use_container_width=True)
    item=queue[idx]
    # A new view token makes widget defaults reliable after navigating away and back.
    active_key=f'active_{sid}_{run}'
    nonce_key=f'view_{sid}_{run}'
    if st.session_state.get(active_key)!=idx:
        st.session_state[active_key]=idx
        st.session_state[nonce_key]=st.session_state.get(nonce_key,0)+1
        item.pop('editor_base',None)
    widget=f'{sid}_{run}_{idx}_{st.session_state.get(nonce_key,0)}'
    if 'read' not in item:
        try:
            auto,roi=read_scan(item['data'],exam['calibration'],exam['question_count'],exam['fill_threshold'],exam['confidence_gap'])
            item['read']=auto; item['roi_png']=cv2.imencode('.png',roi)[1].tobytes(); item['manual']=False
        except (ValueError,cv2.error,RuntimeError) as exc:
            item['read']={'answers':[None]*exam['question_count'],'flags':[True]*exam['question_count'],'ratios':[[0.]*5 for _ in range(exam['question_count'])]}
            item['manual']=True; item['reason']=str(exc)[:160]
    reading=item['read']
    studio_form=exam['calibration'].get('algorithm')=='studio-letter-v1'
    saved_id=item.get('saved_student_id') if item.get('saved') else None
    saved_grade=db.grades.find_one({'assessment_id':exam['_id'],'student_id':saved_id}) if saved_id else None
    if item.get('saved') and not saved_grade:
        # A removed or inconsistent grade must not silently keep a sheet marked complete.
        item['saved']=False; saved_id=None
    a,b=st.columns(2)
    if saved_grade:
        st.info('This sheet is already graded. The saved student is locked to this sheet; you may review or explicitly update the grade.')
        student_id=a.selectbox('Roster student',[saved_id],format_func=lambda x:f'{student_map.get(x,{}).get("name",saved_grade["student_name"])} · {x} (graded)',disabled=True,key='student_'+widget)
        # Use the saved grade (or the unsaved edits made during a previous visit).
        default_version=item.get('draft_version',saved_grade['version'])
        default_answers=item.get('draft_answers',saved_grade['answers'])
    else:
        suggested=match_student(item['filename'],students) if item['page'] is None else None
        old=item.get('draft_student_id')
        selected=old if old in available_map else (suggested if 'draft_student_id' not in item and suggested in available_map else None)
        options=[None,*available_map]
        student_id=a.selectbox('Roster student',options,index=options.index(selected),format_func=lambda x:'Select an ungraded student…' if x is None else f'{available_map[x]["name"]} · {x}',key='student_'+widget)
        if suggested in graded_ids: a.caption('The filename matches an already-graded student; that student is not available for a new grade.')
        if old is not None and old not in available_map: a.warning('The previously assigned student now has a grade. Select another student.')
        item['draft_student_id']=student_id
        if studio_form:
            detected_version=reading.get('version')
            auto_default=detected_version if detected_version in exam['keys'] else (next(iter(exam['keys'])) if len(exam['keys'])==1 and detected_version is None else None)
            default_version=item.get('draft_version',auto_default)
        else:
            default_version=item.get('draft_version',next(iter(exam['keys'])))
        default_answers=item.get('draft_answers',reading['answers'])
    versions=list(exam['keys'])
    version_options=[None,*versions] if studio_form and not saved_grade else versions
    version=b.selectbox('Answer-key version',version_options,index=version_options.index(default_version) if default_version in version_options else 0,format_func=lambda v:'Select a version…' if v is None else v,key='grade_version_'+widget)
    if studio_form:
        detected=reading.get('version')
        if detected in exam['keys']:
            b.caption(f'Detected version {detected} from the sheet. Verify the selection before saving.')
        elif detected is not None:
            b.warning(f'Detected version {detected}, which is not configured for this assessment. Select the appropriate key manually.')
        elif len(versions)>1:
            b.warning('Version mark is blank, ambiguous or unreadable. Select the correct key manually.')
        else:
            b.caption('No confident version mark; only one configured key. Verify before saving.')
    item['draft_version']=version
    n=exam['question_count']
    scan_col,control_col=st.columns([1.1,1])
    readable=True
    with scan_col:
        st.subheader('Scan preview')
        if item['manual']:
            st.warning('Automatic detection failed. Enter all responses manually by reviewing the original scan. '+item['reason'])
            try: st.image(cv2.cvtColor(decode_image(item['data']),cv2.COLOR_BGR2RGB),use_container_width=True)
            except (ValueError,cv2.error):
                readable=False
                st.error('Image is unreadable; do not save a grade from this file.')
        else:
            st.caption('Green: detected mark · orange: low confidence · blue: other bubbles')
            st.image(annotate(decode_image(item['roi_png']),exam['calibration']['rows'][:n],reading['answers'],reading['flags'],draw_numbers=not studio_form,version_row=exam['calibration'].get('version_row'),version=reading.get('version'),version_flag=reading.get('version_flag',True)),use_container_width=True)
    with control_col:
        st.subheader('Review responses')
        alerts=sum(reading['flags'])
        if alerts: st.warning(f'{alerts} of {n} questions need attention. Inspect the scan and correct the response column.')
        else: st.success('No low-confidence flags. Review detections before saving.')
        # Freeze the base for this widget visit; persist returned draft answers separately.
        if 'editor_base' not in item: item['editor_base']=list(default_answers)
        rows=[]
        for i in range(n):
            ratios=sorted(reading['ratios'][i],reverse=True)
            rows.append({'Question':i+1,'Detected':reading['answers'][i] or 'Blank','Response':item['editor_base'][i] or 'Blank','Review':'Check' if reading['flags'][i] else 'OK','Top fill':round(ratios[0],3),'Gap':round(ratios[0]-ratios[1],3)})
        edited=st.data_editor(pd.DataFrame(rows),hide_index=True,use_container_width=True,height=min(700,38*(n+1)+4),key='review_'+widget,disabled=['Question','Detected','Review','Top fill','Gap'],column_config={'Response':st.column_config.SelectboxColumn('Response',options=['Blank',*CHOICES],required=True),'Top fill':st.column_config.NumberColumn(format='%.3f'),'Gap':st.column_config.NumberColumn(format='%.3f')})
        answers=[None if a=='Blank' or pd.isna(a) else str(a) for a in edited['Response']]
        item['draft_answers']=answers
        result=score(answers,exam['keys'][version]) if version in exam['keys'] else None
        a,b,d=st.columns(3)
        a.metric('Score',f"{result['score']}/{result['max_points']}" if result is not None else '—')
        b.metric('Percent',f"{result['percent']:.2f}%" if result is not None else '—')
        d.metric('Corrections',sum(x!=y for x,y in zip(answers,reading['answers'])))
        if result is None: st.info('Select an answer-key version to calculate the score.')
        review_hash=hashlib.sha256(repr((student_id,version,answers)).encode()).hexdigest()[:16]
        review=st.checkbox('I reviewed the scan, student, key version, and all responses.',key='checked_'+widget+'_'+review_hash)
        replacing=bool(saved_grade)
        authorize=st.checkbox('Replace this saved grade with the reviewed responses',key='replace_'+widget) if replacing else True
        # For normal grading, already-graded students cannot be selected or overwritten.
        can_save=readable and result is not None and student_id in student_map and review and authorize and (replacing or student_id in available_map)
        if st.button('Update saved grade' if replacing else 'Save reviewed grade',type='primary',key='save_'+widget,disabled=not can_save):
            record={**result,'answers':answers,'automatic_answers':reading['answers'],'low_confidence':reading['flags'],'fill_ratios':reading['ratios'],'answer_key':exam['keys'][version],'corrected_questions':[i+1 for i,(x,y) in enumerate(zip(answers,reading['answers'])) if x!=y],'source_name':item['name'],'source_sha256':item['hash'],'manual_entry':item['manual'],'reviewed':True}
            if studio_form:
                record.update({'automatic_version':reading.get('version'),'version_low_confidence':reading.get('version_flag',True),'version_fill_ratios':reading.get('version_ratios',[])})
            try:
                save_grade(db,exam,student_map[student_id],version,record,iid,replace=replacing)
                item['saved']=True; item['saved_student_id']=student_id
                item['draft_answers']=list(answers); item['draft_version']=version
                st.session_state[notice_key]=f"Saved {student_map[student_id]['name']}: {result['score']}/{result['max_points']}."
                next_idx=next_ungraded_index(queue,idx)
                st.session_state[pending_key]=next_idx
                # Refresh saved/default answers and review consent even if this was the last sheet.
                st.session_state.pop(active_key,None)
                st.rerun()
            except ValueError as exc:
                st.error(str(exc))


def results_page(db):
    st.header('Results & export')
    a,b=st.columns(2)
    with a: c=get_course(db,'results_course')
    if not c: return
    with b: exam=get_assessment(db,c,'result_exam_'+str(c['_id']))
    if not exam: return
    grades=list(db.grades.find({'assessment_id':exam['_id']}).sort('student_name',1))
    roster=list(db.students.find({'course_id':c['_id']}).sort('name',1))
    records={g['student_id']:g for g in grades}
    pending=[s for s in roster if s['student_id'] not in records]
    a,b,d,e=st.columns(4)
    a.metric('Graded',len(grades)); b.metric('Not graded',len(pending)); d.metric('Roster size',len(roster)); e.metric('Average',f"{sum(g['percent'] for g in grades)/len(grades):.1f}%" if grades else '—')
    if grades:
        render_assessment_insights(grades,exam,len(pending))
        st.subheader('Grade reports & exports')
        summary=[grade_summary(g) for g in grades]
        details=[detailed_grade_row(g,exam) for g in grades]
        question_rows=[row for g in grades for row in individual_report_rows(g,exam)]
        sf=pd.DataFrame(summary); df=pd.DataFrame(details); long_df=pd.DataFrame(question_rows)
        st.dataframe(sf,hide_index=True,use_container_width=True)
        name=re.sub(r'[^a-zA-Z0-9_-]+','_',exam['title']).strip('_') or 'assessment'
        def csv_bytes(frame):return frame.map(export_safe).to_csv(index=False).encode('utf-8-sig')
        x,y,z=st.columns(3)
        x.download_button('Download grade summary CSV',csv_bytes(sf),file_name=f'{name}_grade_summary.csv',mime='text/csv')
        y.download_button('Download detailed CSV',csv_bytes(df),file_name=f'{name}_detailed_grades.csv',mime='text/csv',help='One row per student, with adjacent Response, Answer and Points columns for every question.')
        z.download_button('Download question-by-question CSV',csv_bytes(long_df),file_name=f'{name}_question_report.csv',mime='text/csv',help='One row per student per question, including the reviewed response, correct answer and points earned.')
        st.subheader('Student report')
        student_id=st.selectbox('Student',list(records),format_func=lambda s:f'{records[s]["student_name"]} · {s}',key='inspect_'+str(exam['_id']))
        r=records[student_id]
        st.caption(f"{r['student_name']} · {exam['title']} · Version {r['version']} · {r.get('source_name','Saved response sheet')}")
        p,q,v=st.columns(3)
        p.metric('Total points',f"{r['score']}/{r['max_points']}")
        q.metric('Percent',f"{r['percent']:.2f}%")
        v.metric('Questions',r['max_points'])
        rows=question_report(r,exam)
        student_frame=pd.DataFrame(rows,columns=['Question','Response','Answer','Points'])
        st.dataframe(student_frame,hide_index=True,use_container_width=True,column_config={
            'Question':st.column_config.NumberColumn('Question',format='%d'),
            'Response':st.column_config.TextColumn('Response',help='Final response after instructor review.'),
            'Answer':st.column_config.TextColumn('Answer',help='Correct answer for the stored test version.'),
            'Points':st.column_config.NumberColumn('Points',format='%d',help='Points earned: 1 for correct, 0 for incorrect or blank.')})
        if any(row['Answer']=='Unavailable' or row['Response']=='Unavailable' or row['Points'] is None for row in rows):
            st.warning('Some question-level information is unavailable in the saved record. No missing points were assumed or recalculated.')
        safe_id=re.sub(r'[^a-zA-Z0-9_-]+','_',str(student_id)).strip('_')[:80] or 'student'
        st.download_button('Download this student report CSV',csv_bytes(pd.DataFrame(individual_report_rows(r,exam))),file_name=f'{name}_{safe_id}_question_report.csv',mime='text/csv')
        with st.expander('Automatic detection details'):
            n=len(rows); detected=r.get('automatic_answers') or []; flags=r.get('low_confidence') or []
            st.caption('Original machine detection and review flags. The report above uses the final reviewed responses.')
            st.dataframe(pd.DataFrame({'Question':range(1,n+1),'Detected':[(detected[i] or 'Blank') if i<len(detected) else 'Unavailable' for i in range(n)],'Review flag':[flags[i] if i<len(flags) else None for i in range(n)]}),hide_index=True,use_container_width=True)
    else: st.info('No reviewed grades have been saved for this assessment.')
    with st.expander(f'Not yet graded ({len(pending)})',expanded=bool(pending) and not grades):
        if pending: st.dataframe(pd.DataFrame([{'Student ID':s['student_id'],'Student':s['name']} for s in pending]),hide_index=True,use_container_width=True)
        else: st.caption('All roster students have a saved grade.')


def main():
    db=load_db()
    try:
        account=authenticate(db)
    except PyMongoError:
        st.error('Unable to access instructor accounts. Check the database connection and retry.')
        st.stop()
    t,logout=st.columns([5,1])
    with t:
        st.title('BubbleSheet Studio')
        st.caption(f"Instructor workspace · {account['name']} ({account['email']})")
    with logout:
        if st.button('Sign out',use_container_width=True):
            st.session_state.clear(); st.rerun()
    page=st.radio('Workspace',['Courses & rosters','Assessments','Grade scans','Results & export'],horizontal=True,label_visibility='collapsed',key='navigation')
    st.divider()
    try:
        {'Courses & rosters':courses_page,'Assessments':assessments_page,'Grade scans':grading_page,'Results & export':results_page}[page](db)
    except PyMongoError:
        st.error('A database operation failed. Check your connection and access, then retry. No connection credentials are displayed.')


if __name__=='__main__': main()
