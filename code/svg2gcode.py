#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""svg2gcode.py — تحويل SVG إلى G-code لبلوتر القلم (GRBL).
الاستخدام:
    python svg2gcode.py drawing.svg out.gcode --width 420 --height 594
    python svg2gcode.py drawing.svg out.gcode --width 420 --height 594 --margin 10 --draw-feed 8000 --travel-feed 15000
القلم بينزل بـ M3 S1000 وبيرتفع بـ M5 (سولينويد على طرف D11).
"""
import sys, re, math, argparse
import xml.etree.ElementTree as ET

def mat_mul(a, b):
    return (a[0]*b[0]+a[2]*b[1], a[1]*b[0]+a[3]*b[1],
            a[0]*b[2]+a[2]*b[3], a[1]*b[2]+a[3]*b[3],
            a[0]*b[4]+a[2]*b[5]+a[4], a[1]*b[4]+a[3]*b[5]+a[5])

def parse_transform(t):
    m = (1,0,0,1,0,0)
    if not t: return m
    for name, args in re.findall(r'(\w+)\s*\(([^)]*)\)', t):
        v = [float(x) for x in re.findall(r'-?\d*\.?\d+(?:[eE][-+]?\d+)?', args)]
        if name == 'translate':  mm = (1,0,0,1, v[0] if v else 0, v[1] if len(v)>1 else 0)
        elif name == 'scale':    mm = (v[0],0,0, v[1] if len(v)>1 else v[0], 0,0)
        elif name == 'matrix':   mm = tuple(v[:6])
        elif name == 'rotate':
            a = math.radians(v[0]); c,s = math.cos(a), math.sin(a)
            mm = (c,s,-s,c,0,0)
        else: continue
        m = mat_mul(m, mm)
    return m

def apply(m, p):
    return (m[0]*p[0]+m[2]*p[1]+m[4], m[1]*p[0]+m[3]*p[1]+m[5])

def flatten_bezier(p0,p1,p2,p3,n=16):
    out=[]
    for i in range(1,n+1):
        t=i/n; u=1-t
        out.append((u*u*u*p0[0]+3*u*u*t*p1[0]+3*u*t*t*p2[0]+t*t*t*p3[0],
                    u*u*u*p0[1]+3*u*u*t*p1[1]+3*u*t*t*p2[1]+t*t*t*p3[1]))
    return out

def flatten_quad(p0,p1,p2,n=12):
    out=[]
    for i in range(1,n+1):
        t=i/n; u=1-t
        out.append((u*u*p0[0]+2*u*t*p1[0]+t*t*p2[0], u*u*p0[1]+2*u*t*p1[1]+t*t*p2[1]))
    return out

def path_to_polylines(d):
    toks = re.findall(r'([MmLlHhVvCcQqZz])|(-?\d*\.?\d+(?:[eE][-+]?\d+)?)', d)
    cmds=[]; cur=None
    for c,num in toks:
        if c:
            cur=c; cmds.append([c,[]])
        elif num!='' and cmds:
            cmds[-1][1].append(float(num))
    polys=[]; pos=(0.0,0.0); start=(0.0,0.0); pts=[]
    def flush():
        nonlocal pts
        if len(pts)>1: polys.append(pts)
        pts=[]
    i=0
    for c,args in cmds:
        rel = c.islower(); C=c.upper()
        k=0
        if C=='M':
            while k+1 < len(args) or (k==0 and len(args)>=2):
                x,y = args[k],args[k+1]
                p = (pos[0]+x,pos[1]+y) if rel else (x,y)
                flush(); pos=p; start=p; pts=[p]; k+=2
                C='L'
                if k>=len(args): break
        elif C=='L':
            while k+1 < len(args):
                x,y=args[k],args[k+1]
                p=(pos[0]+x,pos[1]+y) if rel else (x,y)
                pts.append(p); pos=p; k+=2
        elif C=='H':
            for x in args:
                p=(pos[0]+x,pos[1]) if rel else (x,pos[1]); pts.append(p); pos=p
        elif C=='V':
            for y in args:
                p=(pos[0],pos[1]+y) if rel else (pos[0],y); pts.append(p); pos=p
        elif C=='C':
            while k+5 < len(args):
                pts_=[args[k+j] for j in range(6)]
                p1=(pos[0]+pts_[0],pos[1]+pts_[1]) if rel else (pts_[0],pts_[1])
                p2=(pos[0]+pts_[2],pos[1]+pts_[3]) if rel else (pts_[2],pts_[3])
                p3=(pos[0]+pts_[4],pos[1]+pts_[5]) if rel else (pts_[4],pts_[5])
                pts += flatten_bezier(pos,p1,p2,p3); pos=p3; k+=6
        elif C=='Q':
            while k+3 < len(args):
                q=[args[k+j] for j in range(4)]
                p1=(pos[0]+q[0],pos[1]+q[1]) if rel else (q[0],q[1])
                p2=(pos[0]+q[2],pos[1]+q[3]) if rel else (q[2],q[3])
                pts += flatten_quad(pos,p1,p2); pos=p2; k+=4
        elif C=='Z':
            if pts:
                pts.append(start); flush()
            pos=start
    flush()
    return polys

def collect(elem, m, polys):
    m = mat_mul(m, parse_transform(elem.get('transform')))
    tag = elem.tag.split('}')[-1]
    def num(a, d=0.0):
        v = elem.get(a)
        if v is None: return d
        try: return float(re.findall(r'-?\d*\.?\d+', v)[0])
        except Exception: return d
    if tag=='path':
        d = elem.get('d','')
        for pl in path_to_polylines(d):
            polys.append([apply(m,p) for p in pl])
    elif tag=='line':
        polys.append([apply(m,(num('x1'),num('y1'))), apply(m,(num('x2'),num('y2')))])
    elif tag in ('polyline','polygon'):
        pts = [float(x) for x in re.findall(r'-?\d*\.?\d+(?:[eE][-+]?\d+)?', elem.get('points',''))]
        pl = [apply(m,(pts[i],pts[i+1])) for i in range(0,len(pts)-1,2)]
        if tag=='polygon' and pl: pl.append(pl[0])
        if len(pl)>1: polys.append(pl)
    elif tag=='rect':
        x,y,w,h = num('x'),num('y'),num('width'),num('height')
        pl=[(x,y),(x+w,y),(x+w,y+h),(x,y+h),(x,y)]
        polys.append([apply(m,p) for p in pl])
    elif tag in ('circle','ellipse'):
        cx,cy = num('cx'),num('cy')
        rx = num('r') or num('rx'); ry = num('r') or num('ry')
        pl=[]
        for i in range(73):
            a = 2*math.pi*i/72
            pl.append(apply(m,(cx+rx*math.cos(a), cy+ry*math.sin(a))))
        polys.append(pl)
    for ch in list(elem):
        collect(ch, m, polys)

def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('svg'); ap.add_argument('out')
    ap.add_argument('--width', type=float, default=420.0, help='عرض الورقة مم')
    ap.add_argument('--height', type=float, default=594.0, help='طول الورقة مم')
    ap.add_argument('--margin', type=float, default=10.0)
    ap.add_argument('--draw-feed', type=float, default=8000.0, help='سرعة الرسم مم/دقيقة')
    ap.add_argument('--travel-feed', type=float, default=15000.0, help='سرعة السفر مم/دقيقة')
    ap.add_argument('--pen-down', default='M3 S1000')
    ap.add_argument('--pen-up', default='M5')
    ap.add_argument('--flip-y', action='store_true', default=True)
    ap.add_argument('--exact', action='store_true', help='مقياس 1:1 — الوحدة في الـSVG = 1 مم، من غير تصغير أو تكبير')
    ap.add_argument('--origin-x', type=float, default=None, help='إزاحة أفقية مم (مع --exact)')
    ap.add_argument('--origin-y', type=float, default=None, help='إزاحة رأسية مم (مع --exact)')
    a = ap.parse_args()

    tree = ET.parse(a.svg); root = tree.getroot()
    polys=[]; collect(root,(1,0,0,1,0,0),polys)
    polys=[p for p in polys if len(p)>1]
    if not polys:
        print('مفيش مسارات في الملف'); sys.exit(1)
    xs=[p[0] for pl in polys for p in pl]; ys=[p[1] for pl in polys for p in pl]
    x0,x1,y0,y1 = min(xs),max(xs),min(ys),max(ys)
    w,h = max(x1-x0,1e-6), max(y1-y0,1e-6)
    avail_w = a.width - 2*a.margin; avail_h = a.height - 2*a.margin
    if a.exact:
        s = 1.0
        ox = (a.origin_x if a.origin_x is not None else a.margin) - x0
        oy = (a.origin_y if a.origin_y is not None else a.margin) - y0
        print('وضع 1:1: الرسم بيتطبع بمقاسه الحقيقي. عرض الرسم %.1f مم وطوله %.1f مم'%(w,h))
        if w > avail_w or h > avail_h:
            print('تحذير: الرسم أكبر من الورقة المتاحة (%.1f × %.1f مم) — هيتقص.'%(avail_w,avail_h))
    else:
        s = min(avail_w/w, avail_h/h)
        ox = a.margin + (avail_w - w*s)/2
        oy = a.margin + (avail_h - h*s)/2
    def tr(p):
        if a.exact:
            X = ox + p[0]
            Y = (a.height - oy) - p[1] if a.flip_y else oy + p[1]
            return X, Y
        X = ox + (p[0]-x0)*s
        Y = oy + (p[1]-y0)*s
        if a.flip_y: Y = a.height - Y
        return X, Y
    out=['; generated by svg2gcode.py','G21','G90','G92 X0 Y0',a.pen_up,'G0 X0 Y0 F%.0f'%a.travel_feed]
    n=0
    for pl in polys:
        p0=tr(pl[0])
        out.append('G0 X%.3f Y%.3f F%.0f'%(p0[0],p0[1],a.travel_feed))
        out.append(a.pen_down); out.append('G4 P0.15')
        for p in pl[1:]:
            q=tr(p)
            out.append('G1 X%.3f Y%.3f F%.0f'%(q[0],q[1],a.draw_feed)); n+=1
        out.append(a.pen_up); out.append('G4 P0.1')
    out += ['G0 X0 Y0 F%.0f'%a.travel_feed, a.pen_up]
    open(a.out,'w').write('\n'.join(out)+'\n')
    print('مسارات: %d  |  حركات رسم: %d  |  مقياس: %.4f  |  الملف: %s'%(len(polys),n,s,a.out))

if __name__=='__main__':
    main()
