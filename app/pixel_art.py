"""Original pixel art for the dashboard. All textures are local and static."""
from functools import lru_cache
from random import Random

from PySide6.QtCore import Qt, QRect
from PySide6.QtGui import QImage, QPainter, QPixmap, QColor


def rect(p, x, y, w, h, color):
    p.fillRect(x, y, w, h, QColor(color))


def image(w,h):
    im = QImage(w,h,QImage.Format.Format_ARGB32_Premultiplied)
    im.fill(Qt.GlobalColor.transparent)
    return im


def bevel(p, x, y, w, h, fill, light, dark, step=2):
    rect(p,x,y,w,h,fill)
    rect(p,x,y,w-step,step,light)
    rect(p,x,y,step,h-step,light)
    rect(p,x+step,y+h-step,w-step,step,dark)
    rect(p,x+w-step,y+step,step,h-step,dark)


@lru_cache(maxsize=1)
def cube():
    """22 x 22 grass block, offset diamonds rendered on a 2:1 isometric grid."""
    im = image(22,22)
    rng = Random(71)
    light = ("#c69760","#b78250","#aa7246","#955d3c")
    dark = ("#835139","#704432","#956040","#59382b")
    with QPainter(im) as p:
        for i in range(11):
            for x,sgn in ((i,-1),(21-i,1)):
                top, bottom = 5-i//2, 15+i//2
                rect(p,x,top,1,bottom-top+1,"#272322")
                if i==0:
                    continue
                turf = 11-top+rng.randint(1,3)
                for y in range(top+1,bottom):
                    if y < 10-top:
                        color = rng.choice(("#8cc644","#98d24b","#b4de50","#75b846"))
                    elif y<turf:
                        color = rng.choice(("#72aa31","#5c8f2d","#7bbe37") if sgn < 0 else
                                           ("#457531","#3a652a","#588531"))
                    else:
                        color = rng.choice(light if sgn < 0 else dark)
                    rect(p,x,y,1,1,color)
    return im


def logo(size):
    return QPixmap.fromImage(cube()).scaled(size,size,Qt.AspectRatioMode.IgnoreAspectRatio,
                                          Qt.TransformationMode.FastTransformation)


@lru_cache(maxsize=1)
def panorama():
    """A valley on a 200 x 57 grid. Reused on every repaint without filtering."""
    im = image(200,57)
    rnd = Random(3811)
    with QPainter(im) as p:
        def fill(x,y,w,h,c):
            rect(p,x,y,w,h,c)
        def dabs(x,y,w,h,colors,n,size=2):
            for _ in range(n):
                fill(x+rnd.randrange(w),y+rnd.randrange(h),rnd.randint(1,size),1,rnd.choice(colors))

        # Dusk sky, square sun and elongated high clouds.
        for y,c in [(0,"#5471bc"),(5,"#707fcc"),(10,"#8b8eda"),(15,"#b199d0"),
                    (20,"#e59f9c"),(24,"#fdb182"),(29,"#ffc980"),(33,"#ffdb93")]:
            fill(0,y,200,57-y,c)
        for x,y,w in [(13,23,34),(89,10,23),(135,6,16),(172,13,30),(81,19,14),(108,21,11)]:
            fill(x,y,w,2,"#ffe2cb")
            fill(x+3,y-1,w//2,1,"#ffefdc")
            fill(x+1,y+2,w-1,1,"#e6b0c1")
            fill(x-5,y+2,4,1,"#ffd5bb")
        fill(120,9,15,15,"#30fff7b0")
        fill(122,11,11,11,"#5dffe48d")
        fill(123,12,9,9,"#fff9bf")
        fill(124,13,7,7,"#fffddf")
        for x,y in ((68,5),(116,4),(158,8),(186,4),(94,4),(155,14)):
            fill(x,y,1,1,"#fff0dc")
        def terrain(points, top, body, step):
            for a,b in zip(points,points[1:]):
                for x in range(a[0],b[0],step):
                    y = round(a[1]+(b[1]-a[1])*(x-a[0])/(b[0]-a[0]))
                    fill(x,y,step,57-y,body)
                    fill(x,y,step,2,top)
        terrain([(0,15),(30,26),(63,23),(78,32),(102,21),(120,32),(133,28),
                 (152,17),(163,25),(179,16),(202,26)],"#9682aa","#817398",3)
        terrain([(0,20),(55,16),(89,32),(105,29),(118,36),(145,27),(155,32),
                 (175,23),(202,27)],"#60688b","#545d7c",4)
        # Fine silhouettes across the far bank.
        for x in range(55,203,3):
            y = 36-min(9,abs(119-x)//5)+rnd.randint(-2,2)
            h = rnd.randrange(1,5)
            fill(x,y-h,2,h+2,"#455675")
            fill(x-1,y-h+1,4,h+1,"#455675")
            fill(x,y,4,18,"#374c6a")
        fill(0,37,200,20,"#5479a1")
        fill(0,39,200,18,"#47739a")
        fill(0,47,200,10,"#36648b")
        dabs(76,38,90,18,("#7f92b3","#657fa7","#809baa"),51,7)
        for i in range(9):
            x=125+rnd.randrange(-6,5)
            w=rnd.randint(4,10)
            fill(x,38+i*2,w,1,("#faac85","#fbcd98","#ef957d")[i%3])
        # Grass capped cliffs. Each tile has distinct top, face and lower shadow.
        def land(x,y,w):
            fill(x,y,w,57-y,"#48343b")
            for b in range(y+3,57,5):
                for a in range(x,x+w,5):
                    color=rnd.choice(("#885945","#85503c","#754738","#65403b"))
                    fill(a,b,min(5,x+w-a),4,color)
                    fill(a,b+4,min(5,x+w-a),1,"#553539")
                    fill(a+1,b+1,2,1,"#a16d4a")
                    fill(a+3,b+3,1,1,"#51363a")
            fill(x,y,w,4,"#548437")
            fill(x,y,w,2,"#91bc43")
            fill(x,y,w,1,"#c0da57")
            for a in range(x,x+w,3):
                fill(a,y+2,2,rnd.randrange(1,4),"#436a35")
                if rnd.random()<.28:
                    fill(a,y-2,1,2,"#98bb45")
        land(0,32,80)
        land(73,36,18)
        land(84,40,18)
        land(93,45,16)
        land(104,51,11)
        land(135,52,65)
        land(142,46,58)
        land(149,40,51)
        land(157,34,43)
        land(189,30,11)
        # Stream spills into the lake.
        for x,y,w in [(174,34,9),(172,40,10),(169,46,11),(165,52,14)]:
            fill(x,y,w,57-y,"#3474a5")
            fill(x,y,w,1,"#83d6de")
            fill(x+1,y+1,2,5,"#50a9cc")
            fill(x+w-2,y+1,1,5,"#2b5c93")
            fill(x+4,y+2,1,3,"#67c4da")
        def oak(x,y,t,scale):
            fill(x-2,y-t,5,t,"#473438")
            fill(x-1,y-t,2,t,"#986143")
            fill(x+1,y-t,1,t,"#704533")
            for off,dy,w,h in [(-10,-6,21,8),(-7,-11,16,8),(-4,-14,10,5)]:
                a,b=x+off*scale,y-t+dy*scale
                w,h=w*scale,h*scale
                fill(a,b,w,h,"#264437")
                fill(a,b,w-1,h-2,"#376139")
                fill(a,b,round(w*.61),h-2,"#608b36")
                fill(a,b,w,1,"#92b346")
                dabs(a+1,b+1,w-3,h-2,("#4c7c35","#324e38","#254637","#7b9f3c"),w*h//4)
                dabs(a,b,w//2,2,("#a3c84b","#86b546"),w//3)
        oak(82,36,8,1)
        oak(166,34,11,1)
        oak(195,30,9,1)
        for x,y,c in [(150,40,"#f56e60"),(155,40,"#ffdf6f"),(186,34,"#ff9f92"),(93,45,"#ffec82")]:
            fill(x,y-3,1,3,"#70ab33")
            fill(x-1,y-4,3,2,c)
            fill(x,y-4,1,1,"#fff9cd")
        # Shade the left side behind the digits using a stepped dusk gradient.
        for x in range(0,115,4):
            alpha = min(199,round((115-x)*3.0))
            p.fillRect(x,0,4,57,QColor(12,18,38,alpha))
    return im

DARK="#22242a"
GOLD="#ffd665"


def slab(p,x,y,w,h,fill,light,dark,edge="#282727",step=2):
    """Squared edges and a fixed light source for every control."""
    rect(p,x,y,w,h,edge)
    bevel(p,x+step,y+step,w-2*step,h-2*step,fill,light,dark,step)


def icon(size=256):
    return cube().scaled(size,size,Qt.AspectRatioMode.IgnoreAspectRatio,Qt.TransformationMode.FastTransformation)


@lru_cache(maxsize=4)
def landscape(width,height):
    im=panorama().scaled(width//2,height//2,Qt.AspectRatioMode.IgnoreAspectRatio,Qt.TransformationMode.FastTransformation)
    w,h=im.width(),im.height()
    # A small timber cottage just above the bank.
    x,y=round(w*.75),round(h*.65)
    with QPainter(im) as p:
        def ink(a,b,c,d,color):
            rect(p,x+a,y+b,c,d,color)
        ink(-7,-8,17,10,"#382630")
        ink(-6,-7,14,8,"#a76637")
        for b in (-6,-4,-2,0):
            ink(-6,b,14,1,"#764430")
        ink(-5,-5,4,4,"#56322c")
        ink(-4,-4,2,2,"#ffda78")
        ink(1,-5,4,6,"#56322c")
        ink(2,-4,2,2,"#fff4b4")
        ink(5,-14,3,7,"#734444")
        ink(5,-14,3,1,"#472c37")
        for level in range(6):
            ink(-9+level*2,-8-level,21-3*level,2,"#482c38")
            ink(-8+level*2,-9-level,19-3*level,1,"#ad4e38")
            ink(-8+level*2,-9-level,8-level,1,"#ed8351")
        ink(5,-17,2,1,"#bda0bc")
        ink(6,-19,3,1,"#bea7bb")
        ink(8,-21,3,1,"#cab4c5")
    return im


def glyph(p,name,x,y,colour,scale=2):
    """Integer grid icons including keyboard focus and press states."""
    shapes={
        "close":("##....##","###..###",".######.","..####..","..####..",".######.","###..###","##....##"),
        "min":("#######","#######"),
        "pause":("###..###",)*8,
        "play":("##......","####....","######..","########","########","######..","####....","##......"),
        "check":(".......#","......##",".....###","#...###.","##.###..","#####...","####....",".##....."),
        "swap":("......#..","......##.","#########","......##.","......#..","..#......",".##......","#########",".##......","..#......"),
        "down":("########","..####..","...##..."),
        "locale":("...###...",".##.#.##.",".#.#.#.#.","#..#.#..#","#########","#..#.#..#",".#.#.#.#.",".##.#.##.","...###...")
    }
    shape=shapes[name]
    x,y=int(x)-len(shape[0])*scale//2,int(y)-len(shape)*scale//2
    for i,line in enumerate(shape):
        for j,on in enumerate(line):
            if on=="#":
                rect(p,x+j*scale,y+i*scale,scale,scale,colour)
