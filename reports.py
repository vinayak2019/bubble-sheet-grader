"""Version-aware grade reports using the saved reviewed response and grading snapshot."""
from __future__ import annotations


def grade_summary(grade):
    return {
        'Student ID':grade['student_id'],
        'Student':grade['student_name'],
        'Version':grade['version'],
        'Total Score':grade['score'],
        'Max Points':grade['max_points'],
        'Percent':grade['percent'],
    }


def question_report(grade, assessment):
    """A row for each graded question (one point possible per question).

    Never substitute the automatically detected mark for the reviewed response.
    Never use a later key in preference to the saved answer-key snapshot.
    Older grades without a snapshot use their saved version in the assessment.
    Missing data is marked unavailable, rather than confused with a blank or zero.
    """
    n=int(grade.get('max_points',assessment.get('question_count',0)))
    responses=grade.get('answers') or []
    points=grade.get('correctness') or []
    snapshot=grade.get('answer_key')
    if snapshot is None:
        snapshot=assessment.get('keys',{}).get(grade.get('version'),[])
    rows=[]
    for i in range(n):
        response=('Blank' if responses[i] in (None,'') else responses[i]) if i<len(responses) else 'Unavailable'
        answer=snapshot[i] if i<len(snapshot) and snapshot[i] else 'Unavailable'
        earned=points[i] if i<len(points) else None
        rows.append({'Question':i+1,'Response':response,'Answer':answer,'Points':earned})
    return rows


def detailed_grade_row(grade,assessment):
    """Wide, one row per student, with adjacent response/answer/points columns."""
    row=grade_summary(grade)
    for q in question_report(grade,assessment):
        prefix=f"Q{q['Question']}"
        for field in ('Response','Answer','Points'):
            row[f'{prefix} {field}']=q[field]
    return row


def individual_report_rows(grade,assessment):
    """Individual and long-form CSVs share the same question-level record format."""
    context={**grade_summary(grade),'Assessment':assessment['title']}
    return [{**context,**q} for q in question_report(grade,assessment)]
