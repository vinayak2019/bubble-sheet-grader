"""Headless adaptation of the supplied grading.py bubble detector."""
from __future__ import annotations
import cv2
import numpy as np
from studio_template import (FORM_ID, PAGE_WIDTH, PAGE_HEIGHT, RADIUS, VERSION_CENTERS,
                             ORIENTATION_RECT, question_centers, PNG_PATH)

CHOICES = 'ABCDE'
WIDTH = 1700


def decode_image(data: bytes) -> np.ndarray:
    img = cv2.imdecode(np.frombuffer(data, dtype=np.uint8), cv2.IMREAD_COLOR)
    if img is None or img.size == 0:
        raise ValueError('Cannot read this image. Upload PNG, JPEG or TIFF.')
    if img.shape[0] * img.shape[1] > 60_000_000:
        raise ValueError('Image exceeds 60 megapixels. Reduce scan resolution.')
    return img


def normalize(img: np.ndarray) -> np.ndarray:
    h, w = img.shape[:2]
    if h < 300 or w < 300:
        raise ValueError('Scan is too small; scan at 200–300 dpi.')
    return cv2.resize(img, (WIDTH, round(h * WIDTH / w)), interpolation=cv2.INTER_AREA if w > WIDTH else cv2.INTER_CUBIC)


def markers(gray: np.ndarray, required_kind=None):
    """Find one triangle or one solid square in each of four corner regions."""
    h, w = gray.shape
    blur = cv2.GaussianBlur(gray, (5, 5), 0)
    triangles = cv2.adaptiveThreshold(blur, 255, cv2.ADAPTIVE_THRESH_GAUSSIAN_C, cv2.THRESH_BINARY_INV, 31, 5)
    _, squares = cv2.threshold(blur, 0, 255, cv2.THRESH_BINARY_INV + cv2.THRESH_OTSU)

    def bucket(x, y):
        if x < .18*w and y < .18*h: return 0
        if x > .82*w and y < .18*h: return 1
        if x < .18*w and y > .82*h: return 2
        if x > .82*w and y > .82*h: return 3
        return None

    for kind, image in [('triangle', triangles), ('square', squares)]:
        if required_kind and kind!=required_kind: continue
        found = {}
        contours, _ = cv2.findContours(image, cv2.RETR_EXTERNAL, cv2.CHAIN_APPROX_SIMPLE)
        for c in contours:
            area = cv2.contourArea(c)
            peri = cv2.arcLength(c, True)
            if not peri: continue
            approx = cv2.approxPolyDP(c, (.04 if kind == 'triangle' else .02)*peri, True)
            x,y,bw,bh = cv2.boundingRect(approx)
            if bh == 0: continue
            if kind == 'triangle':
                ok = len(approx)==3 and 25 <= area <= 3000 and 7 <= bw <= 75 and 7 <= bh <= 75 and .4 <= bw/bh <= 2.5
            else:
                ok = len(approx)==4 and 450 <= area <= 0.015*w*h and 20 <= bw and 20 <= bh and .75 <= bw/bh <= 1.33 and area/(bw*bh) > .65
            k = bucket(x+bw/2, y+bh/2)
            if ok and k is not None and (k not in found or area > found[k][0]):
                found[k] = (area, (x+bw/2,y+bh/2), (x,y,bw,bh))
        if len(found) == 4:
            return kind, [list(found[k][1]) for k in range(4)], [list(found[k][2]) for k in range(4)]
    raise ValueError('Could not identify a marker in all four page corners. Use a full, upright scan with visible markers.')


def calibration(data: bytes, columns=4, min_bubble=15, max_bubble=50, padding=10, bottom_extend=50):
    img = normalize(decode_image(data))
    gray = cv2.cvtColor(img, cv2.COLOR_BGR2GRAY)
    kind, centers, boxes = markers(gray)
    h,w = gray.shape
    x0 = max(0, min(b[0] for b in boxes)+2*padding)
    y0 = max(0, min(b[1] for b in boxes)+2*padding)
    x1 = min(w, max(b[0]+b[2] for b in boxes)-2*padding)
    y1 = min(h, max(b[1]+b[3] for b in boxes)+2*bottom_extend)
    roi = gray[y0:y1,x0:x1]
    if roi.size == 0: raise ValueError('Invalid marker region.')
    edges = cv2.Canny(cv2.GaussianBlur(roi, (5,5), 1),50,150)
    contours,_ = cv2.findContours(edges,cv2.RETR_EXTERNAL,cv2.CHAIN_APPROX_SIMPLE)
    groups = [[] for _ in range(columns)]
    for c in contours:
        x,y,bw,bh = cv2.boundingRect(c)
        p = cv2.arcLength(c,True)
        circ = 4*np.pi*cv2.contourArea(c)/(p*p) if p else 0
        if bh and .6 <= bw/bh <= 1.4 and min_bubble <= bw <= max_bubble and .4 <= circ <= 1.3:
            col = min(columns-1, int((x+bw/2)*columns/roi.shape[1]))
            groups[col].append([int(v) for v in (x,y,bw,bh)])
    rows=[]
    for group in groups:
        grouped=[]
        for b in sorted(group,key=lambda a:a[1]+a[3]/2):
            cy=b[1]+b[3]/2
            if not grouped or abs(cy-np.mean([a[1]+a[3]/2 for a in grouped[-1]]))>10:
                grouped.append([b])
            else: grouped[-1].append(b)
        for row in grouped:
            if len(row)==5:
                rows.append(sorted(row,key=lambda a:a[0]))
    if not rows: raise ValueError('No five-choice rows detected. Adjust bubble size or column count and use a blank template.')
    blank_thresh=cv2.adaptiveThreshold(cv2.GaussianBlur(roi,(5,5),0),255,cv2.ADAPTIVE_THRESH_MEAN_C,cv2.THRESH_BINARY_INV,11,2)
    baseline=[[float(cv2.countNonZero(blank_thresh[y:y+bh,x:x+bw])/(bw*bh)) for x,y,bw,bh in row] for row in rows]
    cal={'algorithm': 'marker-warp-v1', 'width':w,'height':h,'marker_type':kind,'centers':centers,'roi':[x0,y0,x1,y1], 'rows':rows,'baseline':baseline,'columns':int(columns)}
    return cal, annotate(img[y0:y1,x0:x1],rows,[None]*len(rows),[False]*len(rows))


def builtin_calibration():
    """Use the immutable vector form geometry, not guesses from contour detection."""
    img=normalize(decode_image(PNG_PATH.read_bytes()))
    gray=cv2.cvtColor(img,cv2.COLOR_BGR2GRAY)
    kind,centers,_=markers(gray,required_kind='square')
    h,w=gray.shape
    sx,sy=w/PAGE_WIDTH,h/PAGE_HEIGHT
    def box(pt):
        x,y=pt; pad=RADIUS+1.0
        x0,y0=round((x-pad)*sx),round((y-pad)*sy)
        x1,y1=round((x+pad)*sx),round((y+pad)*sy)
        return [int(x0),int(y0),int(x1-x0),int(y1-y0)]
    rows=[[box(pt) for pt in row] for row in question_centers()]
    version_row=[box(pt) for pt in VERSION_CENTERS]
    x0,y0,x1,y1=ORIENTATION_RECT
    orient=[round(x0*sx),round(y0*sy),round(x1*sx),round(y1*sy)]
    cal={'algorithm':'studio-letter-v1','format_id':FORM_ID,'width':w,'height':h,
         'marker_type':kind,'centers':centers,'roi':[0,0,w,h],'rows':rows,
         'version_row':version_row,'orientation_bounds':orient,'columns':4}
    return cal,cv2.cvtColor(img,cv2.COLOR_BGR2RGB)


def studio_bubble_fill(gray, box):
    """Measure dark ink/pencil in the circle interior, excluding the printed rim.

    A small local paper estimate compensates for gray scans and uneven lighting.
    """
    x,y,w,h=box
    pad=max(3,round(min(w,h)*.2))
    x0,y0=max(0,x-pad),max(0,y-pad)
    x1,y1=min(gray.shape[1],x+w+pad),min(gray.shape[0],y+h+pad)
    patch=gray[y0:y1,x0:x1]
    if patch.size==0: raise ValueError('Bubble lies outside aligned scan.')
    paper=float(np.percentile(patch,90))
    if paper<80: raise ValueError('The scan is too dark near a response bubble.')
    cx,cy=x+(w-1)/2,y+(h-1)/2
    yy,xx=np.ogrid[y0:y1,x0:x1]
    # The full box contains the rim and margin. Only the central circle is sampled.
    radius=min(w,h)*.31
    mask=(xx-cx)**2+(yy-cy)**2<=radius**2
    if not mask.any(): raise ValueError('Bubble sample is empty.')
    threshold=paper-max(27.,paper*.11)
    return float(np.mean(patch[mask]<threshold))


def decide(values, fill, gap):
    order=np.argsort(values)
    i,j=int(order[-1]),int(order[-2])
    top,second=values[i],values[j]
    return (CHOICES[i] if top>fill else None,
            bool(top<=fill or top-second<gap or second>fill))


def annotate(roi, rows, answers, flags, *, draw_numbers=True, version_row=None, version=None, version_flag=False):
    vis=roi.copy()
    for q,row in enumerate(rows):
        selected=answers[q] if q<len(answers) else None
        for k,(x,y,w,h) in enumerate(row):
            color=(0,155,0) if selected==CHOICES[k] else ((0,140,255) if flags[q] else (210,125,20))
            cv2.rectangle(vis,(x,y),(x+w,y+h),color,2)
        if draw_numbers:
            x,y,_,_=row[0]
            cv2.putText(vis,str(q+1),(max(0,x-32),y+17),cv2.FONT_HERSHEY_SIMPLEX,.5,(90,45,10),1,cv2.LINE_AA)
    if version_row:
        for k,(x,y,w,h) in enumerate(version_row):
            color=(0,155,0) if version==CHOICES[k] else ((0,140,255) if version_flag else (210,125,20))
            cv2.rectangle(vis,(x,y),(x+w,y+h),color,2)
    return cv2.cvtColor(vis,cv2.COLOR_BGR2RGB)


def read_scan(data: bytes, cal: dict, n: int, fill=.20, gap=.03):
    if n < 1 or n > len(cal['rows']): raise ValueError('Answer key exceeds calibrated rows.')
    img=normalize(decode_image(data))
    studio=cal.get('algorithm')=='studio-letter-v1'
    kind, centers, _ = markers(cv2.cvtColor(img,cv2.COLOR_BGR2GRAY),required_kind='square' if studio else None)
    if kind != cal['marker_type']:
        raise ValueError('Scan marker type differs from the calibrated template.')
    transform=cv2.getPerspectiveTransform(np.float32(centers),np.float32(cal['centers']))
    if not np.isfinite(transform).all() or abs(np.linalg.det(transform)) < 1e-10:
        raise ValueError('Cannot align scan markers.')
    warped=cv2.warpPerspective(img,transform,(cal['width'],cal['height']),borderValue=(255,255,255))
    x0,y0,x1,y1=cal['roi']
    roi=warped[y0:y1,x0:x1]
    gray=cv2.cvtColor(roi,cv2.COLOR_BGR2GRAY)
    if studio:
        ox0,oy0,ox1,oy1=cal['orientation_bounds']
        patch=gray[oy0+2:oy1-2,ox0+1:ox1-1]
        if patch.size==0 or float(np.mean(patch<100))<.60:
            raise ValueError('Studio form orientation mark not found. Check that the correct form is scanned upright, with all four corner markers intact.')
        answers,flags,ratios=[],[],[]
        for row in cal['rows'][:n]:
            vals=[studio_bubble_fill(gray,b) for b in row]
            answer,flag=decide(vals,fill,gap)
            answers.append(answer);flags.append(flag);ratios.append(vals)
        vr=[studio_bubble_fill(gray,b) for b in cal['version_row']]
        ver,vflag=decide(vr,fill,gap)
        return {'answers':answers,'flags':flags,'ratios':ratios,'version':None if vflag else ver,
                'version_flag':vflag,'version_ratios':vr},roi
    thresh=cv2.adaptiveThreshold(cv2.GaussianBlur(gray,(5,5),0),255,cv2.ADAPTIVE_THRESH_MEAN_C,cv2.THRESH_BINARY_INV,11,2)
    answers, flags, ratios = [],[],[]
    for row_i,row in enumerate(cal['rows'][:n]):
        values=[]
        for choice_i,(x,y,w,h) in enumerate(row):
            b=thresh[y:y+h,x:x+w]
            if b.size != w*h: raise ValueError('Bubble lies outside aligned scan.')
            raw=float(cv2.countNonZero(b)/b.size)
            baseline=cal.get('baseline',[[0.]*5 for _ in cal['rows']])[row_i][choice_i]
            values.append(float(np.clip((raw-baseline)/max(1-baseline,.01),0,1)))
        order=np.argsort(values)
        i,j=int(order[-1]),int(order[-2])
        top,second=values[i],values[j]
        answers.append(CHOICES[i] if top>fill else None)
        flags.append(bool(top<=fill or top-second<gap or second>fill))
        ratios.append(values)
    return {'answers':answers,'flags':flags,'ratios':ratios},roi


def score(answers, key):
    if not key or len(answers)!=len(key): raise ValueError('Answer count must equal key length.')
    if any(a not in [None,*CHOICES] for a in answers): raise ValueError('Invalid response.')
    if any(a not in CHOICES or len(a)!=1 for a in key): raise ValueError('Invalid answer key.')
    correct=[int(a==b) for a,b in zip(answers,key)]
    total=sum(correct)
    return {'score':total,'max_points':len(key),'percent':round(100*total/len(key),2),'correctness':correct}
