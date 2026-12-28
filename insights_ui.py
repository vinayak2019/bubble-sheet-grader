"""Interactive Results dashboard with assessment and question-level analytics."""
from __future__ import annotations
import re
import hashlib
import altair as alt
import pandas as pd
import streamlit as st
from analytics import GROUPS, analyze_assessment, choice_distribution, item_export_row
from inputs import export_safe

GROUP_COLORS=['#24946A','#D95D55','#D9A032','#8A96A5']


def csv_bytes(frame):return frame.map(export_safe).to_csv(index=False).encode('utf-8-sig')


def pct(x):return '—' if x is None else f'{100*x:.1f}%'


def dec(x):return '—' if x is None else f'{x:.2f}'


def selected_chart_question(event):
    try:
        values=event['selection'].get('question_pick',[])
        if values and isinstance(values,list):
            q=values[0]['Question'];return int(q[0] if isinstance(q,list) else q)
        if isinstance(values,dict) and 'Question' in values:
            q=values['Question'];return int(q[0] if isinstance(q,list) else q)
    except (KeyError,TypeError,ValueError,IndexError,AttributeError):pass
    return None


def selected_table_question(event,frame):
    try:
        rows=event['selection']['rows']
        if rows:return int(frame.iloc[rows[0]]['Question'])
    except (KeyError,TypeError,ValueError,IndexError,AttributeError):pass
    return None


def sync_selection(state,key,source,selection,question_count):
    """Only react to changed chart/table selection; dropdown remains usable."""
    last=key+'_'+source+'_last'
    prev=state.get(last)
    if selection!=prev:
        state[last]=selection
        if selection is not None and 1<=selection<=question_count:state[key]=selection


def render_assessment_insights(grades,assessment,ungraded_count=0):
    st.subheader('Assessment insights')
    st.caption('Analyze saved, instructor-reviewed responses. Students with no saved grade are excluded from all item statistics.')
    versions=sorted({g['version'] for g in grades},key=str)
    # Use a string sentinel that cannot be a valid version label (version names exclude brackets).
    all_versions='[All versions by question number]'
    version_options=[all_versions,*versions] if len(versions)>1 else versions
    exam_id=str(assessment['_id'])
    chosen=st.selectbox('Analyze test version',version_options,format_func=lambda v:'All versions · by question number' if v==all_versions else f'Version {v}',key='analysis_version_'+exam_id)
    scoped=grades if chosen==all_versions else [g for g in grades if g['version']==chosen]
    if chosen==all_versions:
        st.warning('Pooled statistics compare question positions. If versions reorder or change question content, select each version separately; distractor counts below remain separated by version.')
    analysis=analyze_assessment(scoped,assessment);summary=analysis['summary'];items=analysis['items']
    item_df=pd.DataFrame([item_export_row(i) for i in items])
    scope_id=exam_id+'_'+hashlib.sha256(str(chosen).encode()).hexdigest()[:12]
    title_slug=re.sub(r'[^A-Za-z0-9_-]+','_',assessment['title']).strip('_') or 'assessment'
    version_slug='all_positions' if chosen==all_versions else (re.sub(r'[^A-Za-z0-9_-]+','_',chosen) or 'version')
    a,b,c,d,e=st.columns(5)
    a.metric('Analyzed grades',summary['students']);b.metric('Mean score',f"{summary['mean']:.1f}%" if summary['mean'] is not None else '—')
    c.metric('Median score',f"{summary['median']:.1f}%" if summary['median'] is not None else '—')
    d.metric('Score SD',f"{summary['sd']:.1f} pp" if summary['sd'] is not None else '—',help='Sample standard deviation of percentage scores.')
    e.metric('KR-20',dec(summary['kr20']),help='Internal-consistency estimate based on complete binary scores; can be negative or undefined.')
    st.caption(f"KR-20 uses {summary['complete_n']} complete grade records. Overall ungraded roster students: {ungraded_count} (not counted as unanswered).")
    if summary['students']<20:st.info('This cohort is small. Treat discrimination, reliability and difficulty estimates as exploratory rather than definitive.')
    with st.expander('Score distribution'):
        hist=pd.DataFrame({'Score (%)':[g['percent'] for g in scoped]})
        score_chart=alt.Chart(hist).mark_bar(color='#6354AE').encode(x=alt.X('Score (%):Q',bin=alt.Bin(step=10,extent=[0,100]),title='Percent score'),y=alt.Y('count():Q',title='Students'),tooltip=[alt.Tooltip('count():Q',title='Students')]).properties(height=190)
        st.altair_chart(score_chart,use_container_width=True)
    st.subheader('Question dashboard')
    st.caption('Click a question bar or select a row in the item table to inspect its student groups. Use the question selector to navigate directly.')
    chart_rows=[]
    for item in items:
        for group,count in zip(GROUPS,(item['correct'],item['incorrect'],item['blank'],item['unknown'])):
            chart_rows.append({'Question':item['question'],'Group':group,'Students':count})
    chart_df=pd.DataFrame(chart_rows)
    selection=alt.selection_point(name='question_pick',fields=['Question'],toggle=False,clear='dblclick')
    chart=alt.Chart(chart_df).mark_bar().encode(
        x=alt.X('Question:O',title='Question',sort='ascending',axis=alt.Axis(labelAngle=0,labelOverlap=True)),
        y=alt.Y('Students:Q',title='Students',stack='zero'),
        color=alt.Color('Group:N',scale=alt.Scale(domain=list(GROUPS),range=GROUP_COLORS),legend=alt.Legend(title=None,orient='top')),
        order=alt.Order('Group:N',sort='ascending'),
        opacity=alt.condition(selection,alt.value(1),alt.value(.40)),
        tooltip=[alt.Tooltip('Question:O'),alt.Tooltip('Group:N'),alt.Tooltip('Students:Q')]
    ).add_params(selection).properties(height=230)
    chart_event=st.altair_chart(chart,use_container_width=True,key='question_chart_'+scope_id,on_select='rerun',selection_mode='question_pick')
    question_key='question_detail_'+scope_id
    count=len(items)
    sync_selection(st.session_state,question_key,'chart',selected_chart_question(chart_event),count)
    cols=['Question','Correct','Incorrect','Not attempted','Unavailable','Correct (%)','Difficulty','Blank (%)','Corrected point-biserial','Upper-lower discrimination','Review flag']
    table_event=st.dataframe(item_df[cols],hide_index=True,use_container_width=True,height=min(385,40+35*count),key='question_table_'+scope_id,on_select='rerun',selection_mode='single-row',column_config={
        'Correct (%)':st.column_config.NumberColumn('Correct (%)',format='%.1f'),
        'Blank (%)':st.column_config.NumberColumn('Blank (%)',format='%.1f'),
        'Corrected point-biserial':st.column_config.NumberColumn('Corrected point-biserial',format='%.2f'),
        'Upper-lower discrimination':st.column_config.NumberColumn('Upper-lower discrimination',format='%.2f')})
    sync_selection(st.session_state,question_key,'table',selected_table_question(table_event,item_df),count)
    st.download_button('Download item statistics CSV',csv_bytes(item_df),file_name=f'{title_slug}_{version_slug}_item_statistics.csv',mime='text/csv',key='item_csv_'+scope_id)
    question=st.selectbox('Question to inspect',list(range(1,count+1)),format_func=lambda q:f'Question {q}',key=question_key)
    item=items[question-1];rows=analysis['rows'][question-1]
    st.markdown(f'### Question {question} · student groups and item statistics')
    a,b,c,d=st.columns(4)
    a.metric('Correct',item['correct']);b.metric('Incorrect',item['incorrect']);c.metric('Not attempted',item['blank']);d.metric('Difficulty index',pct(item['p']),help='Fraction correct among grades with known reviewed responses and points, including blank responses. A higher proportion correct means an easier item.')
    if item['unknown']:st.warning(f"{item['unknown']} grade record(s) lack usable response/point data for this item and are excluded from its difficulty denominator.")
    st.caption(f"{item['difficulty']} by heuristic thresholds (<30% hard, 30–79.9% moderate, ≥80% easy). Not attempted means a saved sheet with a reviewed blank response, never an ungraded student.")
    x,y,z=st.columns(3)
    x.metric('Accuracy if attempted',pct(item['attempt_accuracy']));y.metric('Omission rate',pct(item['omission']));z.metric('95% interval for % correct',f"{pct(item['wilson_low'])}–{pct(item['wilson_high'])}" if item['wilson_low'] is not None else '—',help='Wilson binomial interval; uncertainty indicator for comparable cohorts, not a change to the observed class score.')
    with st.container(border=True):
        st.markdown('**How well does this question discriminate?**')
        a,b,c=st.columns(3)
        a.metric('Corrected point-biserial',dec(item['rpb']));b.metric('Upper–lower difference',dec(item['upper_lower']));c.metric('KR-20 without this item',dec(item['kr20_deleted']))
        st.caption(f"Point-biserial uses {item['rpb_n']} students with valid item scores and complete other-question scores. The selected question is excluded from the comparison score to avoid part–whole correlation.")
        if item['rpb'] is not None:
            if item['rpb']<0:st.warning('Negative discrimination: students scoring higher on the other questions tended to do worse on this item. Check the key, clarity, distractors, or mismatch with instruction.')
            elif item['rpb']<.10:st.info('Weak positive discrimination: this item separates higher and lower rest scores only weakly. Check the content and answer patterns.')
            elif item['rpb']<.30:st.caption('Modest positive discrimination; interpret alongside the difficulty and response distribution.')
            else:st.success('Positive discrimination: students who performed better on the other questions tended to answer this item correctly.')
        else:st.caption('Correlation not estimable: too few valid records or no variation in the item/rest scores.')
        if item['upper_lower'] is not None:st.caption(f"Upper group: {item['upper_n']} students, {pct(item['upper_correct'])} correct. Lower group: {item['lower_n']} students, {pct(item['lower_correct'])} correct. Groups are the top/bottom approximately 27% by other-question score, including boundary ties.")
        else:st.caption('Upper/lower estimate requires at least eight complete rest scores and separated groups; overlapping ties prevent a misleading comparison.')
        if item['kr20_change'] is not None:st.caption(f"Change in KR-20 after excluding this item: {item['kr20_change']:+.2f} on the same complete cohort. Reliability is not content validity; do not discard an item on this number alone.")
    st.markdown('**Answer-choice and distractor analysis**')
    choices=pd.DataFrame(choice_distribution(rows))
    if not choices.empty:
        max_cols=3 if len(versions)<=3 else 2
        choice_chart=alt.Chart(choices).mark_bar().encode(x=alt.X('Choice:N',sort=['A','B','C','D','E','Blank','Unavailable'],title='Reviewed response'),y=alt.Y('Students:Q',title='Students'),color=alt.Color('Role:N',scale=alt.Scale(domain=['Correct answer','Distractor','Not attempted','Mixed / missing key','Unavailable'],range=['#24946A','#D95D55','#D9A032','#7766AB','#8A96A5']),legend=alt.Legend(title=None,orient='top')),tooltip=['Version','Choice','Role','Students','Share (%)','Mean other questions (%)']).properties(height=155)
        if choices['Version'].nunique()>1:choice_chart=choice_chart.facet(facet=alt.Facet('Version:N',title='Version'),columns=max_cols).resolve_scale(y='shared')
        st.altair_chart(choice_chart,use_container_width=True)
        st.dataframe(choices,hide_index=True,use_container_width=True)
    st.caption('Compare popular wrong answers and other-question scores of students choosing them. A frequent distractor may signal a misconception, but read its wording before drawing conclusions.')
    st.markdown('**Students by outcome**')
    labels=[f"{g} ({sum(r['Group']==g for r in rows)})" for g in GROUPS[:3]]
    shown_groups=list(GROUPS[:3])
    if item['unknown']:
        shown_groups.append('Unavailable');labels.append(f"Unavailable ({item['unknown']})")
    tabs=st.tabs(labels)
    group_columns=['Student ID','Student','Version','Response','Answer','Points','Exam %','Other questions %']
    for tab,group in zip(tabs,shown_groups):
        with tab:
            subset=[r for r in rows if r['Group']==group]
            if subset:st.dataframe(pd.DataFrame(subset)[group_columns],hide_index=True,use_container_width=True)
            else:st.caption(f'No students in this group.')
    st.download_button('Download selected question student groups CSV',csv_bytes(pd.DataFrame(rows)),file_name=f'{title_slug}_{version_slug}_Q{question}_student_groups.csv',mime='text/csv',key=f'question_groups_{scope_id}_{question}')
    with st.expander('How the statistics are calculated'):
        st.markdown('''- **Difficulty index:** correct ÷ (correct + incorrect + not attempted). It is also called item facility; higher percentages mean easier items. Unavailable records are excluded. The hard/moderate/easy categories are review heuristics, not universal standards.
- **Attempt accuracy:** correct ÷ (correct + incorrect). **Omission rate:** blank ÷ valid reviewed responses. The interval is a 95% Wilson interval for the observed proportion.
- **Corrected point-biserial:** Pearson correlation of the 0/1 item score with the sum of all other item scores. Requires at least five valid pairs and nonzero variation. Positive values indicate higher-rest-score students tend to answer correctly; negative values warrant review.
- **Upper–lower discrimination:** fraction correct in the upper group minus fraction correct in the lower group. Rank by rest score, use approximately 27% per group with boundary ties, and require at least eight valid pairs and nonoverlapping groups.
- **KR-20:** internal consistency for dichotomous items, computed only from complete grades with at least five students, at least two items and varying total scores. KR-20 without the selected item uses the same complete cohort. Negative or undefined estimates are possible.
- These statistics describe the selected cohort and version/positions. They cannot prove poor wording, learning deficits, or validity. Small samples and intentionally easy mastery questions require particular care.''')
