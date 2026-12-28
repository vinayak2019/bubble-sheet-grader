from __future__ import annotations
import io, json, re
import pandas as pd
from omr import CHOICES


def read_roster(data, name):
    if name.lower().endswith('.xlsx'):
        frame=pd.read_excel(io.BytesIO(data),dtype=str,keep_default_na=False)
    else:
        frame=pd.read_csv(io.BytesIO(data),dtype=str,keep_default_na=False,encoding='utf-8-sig')
    frame.columns=[str(c).strip() for c in frame.columns]
    if frame.empty: raise ValueError('Roster has no data rows.')
    if len(frame)>10000: raise ValueError('Roster exceeds 10,000 rows.')
    return frame


def roster_records(frame, id_column, name_column, first=None, last=None, email=None):
    rows=[]; seen=set()
    for i,r in frame.iterrows():
        sid=str(r[id_column]).strip()
        name=str(r[name_column]).strip() if name_column else ' '.join(str(r[c]).strip() for c in [first,last] if c).strip()
        if not sid and not name: continue
        # Canvas gradebook exports may contain a points-possible metadata row.
        if not sid and name.lower()=='points possible': continue
        if not sid or not name: raise ValueError(f'Row {i+2}: student ID and name are required.')
        if sid in seen: raise ValueError(f'Duplicate student ID {sid!r} in roster (row {i+2}).')
        if len(sid)>200 or len(name)>500: raise ValueError(f'Row {i+2}: ID or name too long.')
        seen.add(sid)
        rows.append({'student_id':sid,'name':name,'email':str(r[email]).strip() if email else ''})
    if not rows: raise ValueError('No valid roster rows.')
    return rows


def parse_key(raw):
    raw=raw.strip()
    if not raw: raise ValueError('Enter an answer key.')
    if raw.startswith('['):
        vals=json.loads(raw)
        if not isinstance(vals,list): raise ValueError('JSON must be a list.')
        while vals and vals[-1] is None: vals.pop()
        vals=[str(v).strip().upper() if v is not None else '' for v in vals]
    else:
        cleaned=re.sub(r'[\s,;]+','',raw.upper())
        vals=list(cleaned)
    if not vals or any(len(v)!=1 or v not in CHOICES for v in vals):
        raise ValueError('Answer keys must contain A–E only (trailing JSON nulls are allowed).')
    if len(vals)>250: raise ValueError('Maximum 250 questions.')
    return vals


def pdf_pages(data, max_pages=200):
    import fitz
    with fitz.open(stream=data,filetype='pdf') as pdf:
        if pdf.needs_pass: raise ValueError('Password-protected PDFs are not supported.')
        if len(pdf)>max_pages: raise ValueError(f'PDF exceeds {max_pages} pages.')
        for p in pdf:
            # Normalize rendering size before the OMR stage.
            zoom=min(2.8,2300/max(p.rect.width,p.rect.height))
            pix=p.get_pixmap(matrix=fitz.Matrix(zoom,zoom),alpha=False)
            yield p.number+1,pix.tobytes('png')


def export_safe(value):
    if isinstance(value,str) and value.lstrip().startswith(('=','+','-','@','\t','\r')):
        return "'"+value
    return value
