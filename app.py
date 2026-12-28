from __future__ import annotations
import hashlib
import hmac
import os
import re
from pathlib import Path

import cv2
import pandas as pd
import pymongo
import streamlit as st
from pymongo.errors import PyMongoError, DuplicateKeyError

from database import configure, now, save_grade, upsert_roster
from inputs import export_safe, parse_key, pdf_pages, read_roster, roster_records
from omr import CHOICES, annotate, calibration, decode_image, read_scan, score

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


def authenticate():
    expected=str(setting('INSTRUCTOR_PASSWORD'))
    if len(expected)<12 or expected=='REPLACE_WITH_A_LONG_UNIQUE_PASSWORD':
        st.error('Set INSTRUCTOR_PASSWORD to a strong password of at least 12 characters in Streamlit Secrets or environment variables.')
        st.stop()
    if not st.session_state.get('authenticated',False):
        st.title('BubbleSheet Studio')
        st.caption('Instructor workspace · roster management and bubble-sheet grading')
        with st.form('login'):
            pw=st.text_input('Instructor password',type='password')
            if st.form_submit_button('Sign in',type='primary'):
                if hmac.compare_digest(pw.encode(),expected.encode()):
                    st.session_state['authenticated']=True
                    st.rerun()
                st.error('Incorrect password.')
        st.stop()


@st.cache_resource(show_spinner=False)
def connect(uri, name):
    client=pymongo.MongoClient(uri,serverSelectionTimeoutMS=7000,connectTimeoutMS=7000,appname='BubbleSheetStudio')
    client.admin.command('ping')
    return configure(client[name])


def load_db():
    uri=str(setting('MONGODB_URI'))
    name=str(setting('MONGODB_DATABASE','bubble_grading'))
    if not uri:
        st.error('MongoDB is not configured. Add MONGODB_URI to Streamlit Secrets or environment variables.')
        st.stop()
    try: return connect(uri,name)
    except (PyMongoError,ValueError) as exc:
        st.error('Could not connect to MongoDB or initialize its indexes. Check the URI, network access, database permissions, and credentials. Connection details are not shown for security.')
        st.stop()


def label_course(c): return f"{c['name']}  ·  {c['term']}"


def get_course(db, key):
    courses=list(db.courses.find().sort([('term',-1),('name',1)]))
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
    st.header('Courses & rosters')
    st.caption('Create reusable course rosters. Import a CSV or Excel file, then map its columns.')
    with st.expander('Create a course',expanded=db.courses.count_documents({})==0):
        with st.form('new_course',clear_on_submit=True):
            a,b=st.columns(2)
            name=a.text_input('Course name',placeholder='CHEM 121 · General Chemistry I')
            term=b.text_input('Term / section',placeholder='Fall 2026 · Section 1')
            if st.form_submit_button('Create course',type='primary'):
                if not name.strip() or not term.strip(): st.error('Course name and term are required.')
                else:
                    try:
                        db.courses.insert_one({'name':name.strip(),'term':term.strip(),'created_at':now()})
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
                upsert_roster(db,c['_id'],records)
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
    template=st.file_uploader('Blank answer sheet (one page)',type=['png','jpg','jpeg','tif','tiff','pdf'],key='template_'+cid)
    with st.expander('Template calibration and confidence settings'):
        a,b,d=st.columns(3)
        ncol=a.number_input('Question columns',1,6,4,1,key='cols_'+cid)
        minb=b.number_input('Minimum bubble width (normalized px)',8,60,15,1,key='min_'+cid)
        maxb=d.number_input('Maximum bubble width (normalized px)',10,100,50,1,key='max_'+cid)
        a,b=st.columns(2)
        fill=a.slider('Net fill threshold',.05,.8,.20,.01,key='fill_'+cid,help='Amount of extra dark fill beyond the blank template outline.')
        gap=b.slider('Confidence gap',.00,.30,.03,.01,key='gap_'+cid)
    if not template: return
    try:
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
                db.assessments.insert_one({'course_id':c['_id'],'title':title.strip(),'keys':keys,'question_count':n,'calibration':cal,'fill_threshold':float(fill),'confidence_gap':float(gap),'created_at':now()})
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
    st.caption('Upload scans, inspect detected marks, assign each sheet to a roster student, and save the reviewed grade. Loading a new batch replaces unsaved review state.')
    a,b=st.columns(2)
    with a: c=get_course(db,'grade_course')
    if not c: return
    with b: exam=get_assessment(db,c,'grade_exam_'+str(c['_id']))
    if not exam: return
    sid=str(exam['_id']); qkey='queue_'+sid
    students=list(db.students.find({'course_id':c['_id']}).sort('name',1))
    if not students: st.warning('Upload a roster for this course before grading.'); return
    student_map={s['student_id']:s for s in students}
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
    total=len(queue); done=sum(item['saved'] for item in queue)
    st.progress(done/total,text=f'{done} of {total} sheets saved')
    run=st.session_state.get('run_'+sid,0)
    idx=st.selectbox('Response sheet',range(total),format_func=lambda i:('✓ ' if queue[i]['saved'] else '')+f'{i+1}. {queue[i]["name"]}',key=f'page_{sid}_{run}')
    item=queue[idx]
    widget=f'{sid}_{run}_{idx}'
    if 'read' not in item:
        try:
            auto,roi=read_scan(item['data'],exam['calibration'],exam['question_count'],exam['fill_threshold'],exam['confidence_gap'])
            item['read']=auto; item['roi_png']=cv2.imencode('.png',roi)[1].tobytes(); item['manual']=False
        except (ValueError,cv2.error,RuntimeError) as exc:
            item['read']={'answers':[None]*exam['question_count'],'flags':[True]*exam['question_count'],'ratios':[[0.]*5 for _ in range(exam['question_count'])]}
            item['manual']=True; item['reason']=str(exc)[:160]
    reading=item['read']
    if item['saved']: st.success('This response has been saved. You can explicitly replace the existing student grade if needed.')
    a,b=st.columns(2)
    suggested=match_student(item['filename'],students) if item['page'] is None else None
    options=[None,*student_map]
    student_id=a.selectbox('Roster student',options,index=options.index(suggested) if suggested in student_map else 0,format_func=lambda x:'Select a student…' if x is None else f'{student_map[x]["name"]} · {x}',key='student_'+widget)
    version=b.selectbox('Answer-key version',list(exam['keys']),key='grade_version_'+widget)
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
            st.caption('Green: selected response · orange: low confidence · blue: other bubbles')
            st.image(annotate(decode_image(item['roi_png']),exam['calibration']['rows'][:n],reading['answers'],reading['flags']),use_container_width=True)
    with control_col:
        st.subheader('Review responses')
        alerts=sum(reading['flags'])
        if alerts: st.warning(f'{alerts} of {n} questions need attention. Inspect the scan and correct the response column.')
        else: st.success('No low-confidence flags. Review detections before saving.')
        rows=[]
        for i in range(n):
            ratios=sorted(reading['ratios'][i],reverse=True)
            rows.append({'Question':i+1,'Detected':reading['answers'][i] or 'Blank','Response':reading['answers'][i] or 'Blank','Review':'Check' if reading['flags'][i] else 'OK','Top fill':round(ratios[0],3),'Gap':round(ratios[0]-ratios[1],3)})
        edited=st.data_editor(pd.DataFrame(rows),hide_index=True,use_container_width=True,height=min(700,38*(n+1)+4),key='review_'+widget,disabled=['Question','Detected','Review','Top fill','Gap'],column_config={'Response':st.column_config.SelectboxColumn('Response',options=['Blank',*CHOICES],required=True),'Top fill':st.column_config.NumberColumn(format='%.3f'),'Gap':st.column_config.NumberColumn(format='%.3f')})
        answers=[None if a=='Blank' or pd.isna(a) else str(a) for a in edited['Response']]
        result=score(answers,exam['keys'][version])
        a,b,d=st.columns(3)
        a.metric('Score',f"{result['score']}/{result['max_points']}"); b.metric('Percent',f"{result['percent']:.2f}%"); d.metric('Corrections',sum(x!=y for x,y in zip(answers,reading['answers'])))
        review_hash=hashlib.sha256(repr((student_id,version,answers)).encode()).hexdigest()[:16]
        review=st.checkbox('I reviewed the scan, student, key version, and all responses.',key='checked_'+widget+'_'+review_hash)
        exists=db.grades.find_one({'assessment_id':exam['_id'],'student_id':student_id}) if student_id else None
        replace=False
        if exists:
            st.warning(f"This student already has a saved grade ({exists['score']}/{exists['max_points']}).")
            replace=st.checkbox('Replace the existing grade',key='replace_'+widget+'_'+student_id)
        if st.button('Save reviewed grade',type='primary',key='save_'+widget,disabled=not readable or not student_id or not review or (bool(exists) and not replace)):
            record={**result,'answers':answers,'automatic_answers':reading['answers'],'low_confidence':reading['flags'],'fill_ratios':reading['ratios'],'answer_key':exam['keys'][version],'corrected_questions':[i+1 for i,(x,y) in enumerate(zip(answers,reading['answers'])) if x!=y],'source_name':item['name'],'source_sha256':item['hash'],'manual_entry':item['manual'],'reviewed':True}
            try:
                save_grade(db,exam,student_map[student_id],version,record,replace=replace)
                item['saved']=True
                st.rerun()
            except ValueError as exc: st.error(str(exc))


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
        summary=[]; details=[]
        for g in grades:
            base={'Student ID':g['student_id'],'Student':g['student_name'],'Version':g['version'],'Total Score':g['score'],'Max Points':g['max_points'],'Percent':g['percent']}
            summary.append(base)
            details.append({**base,**{f'Q{i+1}':val for i,val in enumerate(g['correctness'])},**{f'Answer {i+1}':val or '' for i,val in enumerate(g['answers'])}})
        sf=pd.DataFrame(summary); df=pd.DataFrame(details)
        st.dataframe(sf,hide_index=True,use_container_width=True)
        name=re.sub(r'[^a-zA-Z0-9_-]+','_',exam['title']).strip('_') or 'assessment'
        safe_df=df.map(export_safe)
        safe_sf=sf.map(export_safe)
        x,y=st.columns(2)
        x.download_button('Download grade summary CSV',safe_sf.to_csv(index=False).encode('utf-8-sig'),file_name=f'{name}_grade_summary.csv',mime='text/csv')
        y.download_button('Download detailed CSV',safe_df.to_csv(index=False).encode('utf-8-sig'),file_name=f'{name}_detailed_grades.csv',mime='text/csv')
        st.subheader('Item analysis')
        item=[{'Question':i+1,'Correct (%)':round(100*sum(g['correctness'][i] for g in grades)/len(grades),1)} for i in range(exam['question_count'])]
        st.bar_chart(pd.DataFrame(item).set_index('Question'))
        with st.expander('Inspect a saved grade'):
            g=st.selectbox('Student',list(records),format_func=lambda s:f'{records[s]["student_name"]} · {s}',key='inspect_'+str(exam['_id']))
            r=records[g]
            st.caption(f"Version {r['version']} · {r['source_name']} · {'Manual entry' if r['manual_entry'] else 'Automatic detection with review'}")
            st.dataframe(pd.DataFrame({'Question':range(1,len(r['answers'])+1),'Detected':[a or 'Blank' for a in r['automatic_answers']],'Reviewed':[a or 'Blank' for a in r['answers']],'Key':r['answer_key'],'Correct':r['correctness'],'Flagged':r['low_confidence']}),hide_index=True,use_container_width=True)
    else: st.info('No reviewed grades have been saved for this assessment.')
    with st.expander(f'Not yet graded ({len(pending)})',expanded=bool(pending) and not grades):
        if pending: st.dataframe(pd.DataFrame([{'Student ID':s['student_id'],'Student':s['name']} for s in pending]),hide_index=True,use_container_width=True)
        else: st.caption('All roster students have a saved grade.')


def main():
    authenticate()
    db=load_db()
    t,logout=st.columns([5,1])
    with t:
        st.title('BubbleSheet Studio')
        st.caption('Instructor workspace')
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
