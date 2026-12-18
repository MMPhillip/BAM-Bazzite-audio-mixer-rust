"""Allocation rules independent of GTK and the audio controller."""
from math import ceil

def pages(keys, width, height, table, min_width, min_height, page):
    cols = 1 if table else max(1, (width+8)//(min_width+8))
    cols = min(cols, max(1,len(keys)))
    rows = max(1,(height+6)//(min_height+6))
    capacity = cols*rows
    total = max(1,ceil(len(keys)/capacity))
    page = min(max(0,page),total-1)
    visible = keys[page*capacity:(page+1)*capacity]
    used = max(1,ceil(len(visible)/cols))
    return page,total,cols,used,visible
