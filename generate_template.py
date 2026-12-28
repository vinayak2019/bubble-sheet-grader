"""Regenerate the original print template. Dev-only dependency: reportlab."""
from reportlab.pdfgen import canvas
from reportlab.lib.pagesizes import letter
import fitz
from studio_template import (FORM_ID,PAGE_HEIGHT,MARKERS,MARKER_SIZE,ORIENTATION_RECT,
                             COLUMN_ORIGINS,CHOICE_OFFSETS,VERSION_CENTERS,CHOICES,RADIUS,
                             question_y,question_centers,PDF_PATH,PNG_PATH)


def generate():
    PDF_PATH.parent.mkdir(parents=True,exist_ok=True)
    c=canvas.Canvas(str(PDF_PATH),pagesize=letter,pageCompression=1)
    c.setTitle('BubbleSheet Studio - 100-question answer sheet')
    c.setAuthor('BubbleSheet Studio')
    c.setSubject('Original US Letter OMR response form, BSS-100-LTR-v1')
    def text(x,y,s,size=9,font='Helvetica',align='left',gray=0):
        c.setFillGray(gray);c.setFont(font,size)
        {'left':c.drawString,'right':c.drawRightString,'center':c.drawCentredString}[align](x,PAGE_HEIGHT-y,s)
    def line(x0,y0,x1,y1,gray=.55,width=.55):
        c.setStrokeGray(gray);c.setLineWidth(width);c.line(x0,PAGE_HEIGHT-y0,x1,PAGE_HEIGHT-y1)
    def rect(x0,y0,x1,y1):
        c.setFillGray(0);c.rect(x0,PAGE_HEIGHT-y1,x1-x0,y1-y0,fill=1,stroke=0)
    def bubble(x,y,filled=False,r=RADIUS):
        c.setStrokeGray(0.2);c.setLineWidth(.68);c.setFillGray(0)
        c.circle(x,PAGE_HEIGHT-y,r,stroke=1,fill=int(filled))
    def field(x0,x1,label,y):
        text(x0,y,label,8,'Helvetica-Bold',gray=.18);line(x0,y+16,x1,y+16,gray=.42,width=.6)
    for x,y in MARKERS:
        r=MARKER_SIZE/2;rect(x-r,y-r,x+r,y+r)
    rect(*ORIENTATION_RECT)
    text(54,34,'BubbleSheet Studio',17.5,'Helvetica-Bold')
    text(558,28,'MULTIPLE-CHOICE ANSWER SHEET',9.4,'Helvetica-Bold','right')
    text(558,39,'100 questions  |  A-E',8.6,'Helvetica','right',.22)
    line(53,45,559,45,gray=.25,width=.9)
    field(53,329,'Student name',57);field(350,559,'Student ID',57)
    field(53,246,'Course / section',88);field(265,425,'Assessment',88);field(445,559,'Date',88)
    bubble(58,124,True,4.5)
    text(70,121,'Fill one circle completely for each answer.',8.6)
    text(70,133,'Erase changes fully. Leave unused questions blank.',8.6)
    text(355,128,'TEST VERSION',8.3,'Helvetica-Bold')
    for letter_,(x,y) in zip(CHOICES,VERSION_CENTERS):
        text(x,119,letter_,8.5,'Helvetica-Bold','center');bubble(x,y)
    line(44,145,568,145,gray=.2,width=.85)
    for col,origin in enumerate(COLUMN_ORIGINS):
        text(origin+18,159,'Q',8.2,'Helvetica-Bold','right',.25)
        for letter_,dx in zip(CHOICES,CHOICE_OFFSETS):
            text(origin+dx,159,letter_,9,'Helvetica-Bold','center')
        line(origin+4,165,origin+122,165,gray=.52,width=.5)
        if col:
            line(origin-4,151,origin-4,735,gray=.77,width=.48)
        for r in range(25):
            y=question_y(r)
            q=col*25+r+1
            text(origin+19,y+3.1,str(q),9.2,'Helvetica-Bold','right')
            for dx in CHOICE_OFFSETS: bubble(origin+dx,y)
            if r in (4,9,14,19):line(origin+4,y+13.3,origin+122,y+13.3,gray=.83,width=.45)
    line(52,744,560,744,gray=.36,width=.65)
    text(53,758,'Print in portrait at 100% (Actual size). Keep all four corner squares visible.',7.6,gray=.22)
    text(559,770,FORM_ID,7.5,'Helvetica-Bold','right',.28)
    c.showPage();c.save()
    with fitz.open(PDF_PATH) as doc:
        assert len(doc)==1
        pix=doc[0].get_pixmap(dpi=200,alpha=False)
        pix.save(PNG_PATH)
    return PDF_PATH,PNG_PATH

if __name__=='__main__':
    print(*generate())
