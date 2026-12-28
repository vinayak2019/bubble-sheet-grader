"""Frozen geometry for the original BubbleSheet Studio US-letter answer form."""
from pathlib import Path

FORM_ID = 'BSS-100-LTR-v1'
PAGE_WIDTH = 612.0
PAGE_HEIGHT = 792.0
QUESTION_COUNT = 100
COLUMNS = 4
CHOICES = 'ABCDE'
RADIUS = 5.0
COLUMN_ORIGINS = (44.0,177.0,310.0,443.0)
CHOICE_OFFSETS = (36.0,55.0,74.0,93.0,112.0)
VERSION_CENTERS = [(455.0+23.0*i,131.0) for i in range(5)]
MARKERS = [(29.,29.),(583.,29.),(29.,763.),(583.,763.)]
MARKER_SIZE = 13.5
# A short asymmetric bar beside the top-left square distinguishes upright scans.
ORIENTATION_RECT = (42.0,22.0,46.0,36.0)
ASSET_DIR=Path(__file__).resolve().parent/'templates'
PDF_PATH=ASSET_DIR/'BubbleSheet_Studio_100_Questions.pdf'
PNG_PATH=ASSET_DIR/'BubbleSheet_Studio_100_Questions.png'


def question_y(row):
    return 177.0+22.0*row+5.0*(row//5)


def question_centers():
    return [[(origin+offset,question_y(row)) for offset in CHOICE_OFFSETS]
            for origin in COLUMN_ORIGINS for row in range(25)]
