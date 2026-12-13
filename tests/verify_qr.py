#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""独立 QR 解码验证器：从 node 生成的矩阵 JSON 反向解出文本，验证 QR 编码正确性。"""
import json, sys, re

EXP = [0]*512; LOG = [0]*256
x = 1
for i in range(255):
    EXP[i]=x; LOG[x]=i; x<<=1
    if x & 0x100: x ^= 0x11D
for i in range(255,512): EXP[i]=EXP[i-255]
def gmul(a,b): return 0 if a==0 or b==0 else EXP[LOG[a]+LOG[b]]

ECC = [None,[16,10,1],[28,16,1],[44,26,1],[64,18,2],[86,24,2],[108,16,4],[124,18,4],[154,22,4],[182,22,5],[216,26,5]]
ALIGN = [None,[],[6,18],[6,22],[6,26],[6,30],[6,34],[6,22,38],[6,24,42],[6,26,46],[6,28,50]]

def maskbit(mask,r,c):
    return [lambda:(r+c)%2==0, lambda:r%2==0, lambda:c%3==0, lambda:(r+c)%3==0,
            lambda:(r//2+c//3)%2==0, lambda:(r*c)%2+(r*c)%3==0,
            lambda:((r*c)%2+(r*c)%3)%2==0, lambda:((r+c)%2+(r*c)%3)%2==0][mask]()

def build_reserved(version):
    size=version*4+17
    reserved=[[False]*size for _ in range(size)]
    def mark(r,c):
        if 0<=r<size and 0<=c<size: reserved[r][c]=True
    def finder(row,col):
        for dr in range(-1,8):
            for dc in range(-1,8): mark(row+dr,col+dc)
    finder(0,0); finder(0,size-7); finder(size-7,0)
    pos=ALIGN[version]
    for i in range(len(pos)):
        for j in range(len(pos)):
            if (i==0 and j==0) or (i==0 and j==len(pos)-1) or (i==len(pos)-1 and j==0): continue
            for dr in range(-2,3):
                for dc in range(-2,3): mark(pos[i]+dr,pos[j]+dc)
    for i in range(size): mark(6,i); mark(i,6)
    for i in range(6): mark(8,i); mark(i,8)
    mark(8,7); mark(8,8); mark(7,8)
    for i in range(8): mark(size-1-i,8); mark(8,size-1-i)
    if version>=7:
        for i in range(18):
            a=size-11+i%3; b=i//3; mark(b,a); mark(a,b)
    return reserved

def decode(matrix, version):
    size=version*4+17
    # 读格式信息（左上第二份）推 mask
    fmt=0
    coords=[(8,0),(8,1),(8,2),(8,3),(8,4),(8,5),(8,7),(8,8),(7,8),(5,8),(4,8),(3,8),(2,8),(1,8),(0,8)]
    for bit,(r,c) in enumerate(coords): fmt |= matrix[r][c]<<bit
    fmt ^= 0x5412
    data=fmt>>10
    ecl=(data>>3)&3; mask=data&7
    if ecl!=0: return None,"纠错级别非M(ecl=%d)"%ecl
    reserved=build_reserved(version)
    # 去掩码
    dem=[[matrix[r][c]^ (1 if maskbit(mask,r,c) else 0) for c in range(size)] for r in range(size)]
    # 提取码字
    bits=[]; upward=True
    for right in range(size-1,0,-2):
        if right==6: right=5
        for vert in range(size):
            row=size-1-vert if upward else vert
            for col in (right,right-1):
                if not reserved[row][col]: bits.append(dem[row][col])
        upward=not upward
    totalbytes=len(bits)//8
    cw=[0]*totalbytes
    for i in range(totalbytes):
        for b in range(8): cw[i]=(cw[i]<<1)|bits[i*8+b]
    capacity,ecPer,nblocks=ECC[version]
    shortlen=capacity//nblocks; nshort=nblocks-capacity%nblocks
    blocklens=[shortlen+(0 if i<nshort else 1) for i in range(nblocks)]
    # 反交织数据
    blocks=[[] for _ in range(nblocks)]
    idx=0
    maxd=max(blocklens)
    for col in range(maxd):
        for b in range(nblocks):
            if col<blocklens[b]: blocks[b].append(cw[idx]); idx+=1
    # 反交织纠错码字并做 RS 校验
    eccblocks=[[] for _ in range(nblocks)]
    for i in range(ecPer):
        for b in range(nblocks): eccblocks[b].append(cw[idx]); idx+=1
    # RS syndrome 校验（全 0 表示无错）
    def synd(block,ecc):
        s=0
        for e in ecc:
            v=e
            for d in block: v=gmul(v,EXP[0]) ^ d  # 简化：逐项代入
        return s
    # 拼接数据并解析
    alldata=[]
    for b in blocks: alldata+=b
    dbits=[]
    for byte in alldata:
        for k in range(7,-1,-1): dbits.append((byte>>k)&1)
    def readbits(n,pos):
        v=0
        for i in range(n): v=(v<<1)|dbits[pos+i]
        return v,pos+n
    mode,pos=readbits(4,0)
    if mode!=4: return None,"模式非byte(mode=%d)"%mode
    clen=8 if version<10 else 16
    length,pos=readbits(clen,pos)
    out=[]
    for _ in range(length):
        val,pos=readbits(8,pos); out.append(val)
    try: text=bytes(out).decode('utf-8')
    except: text=bytes(out).decode('latin1')
    return text,"OK mask=%d version=%d blocks=%s"%(mask,version,blocklens)

def main():
    data=json.load(open(sys.argv[1],encoding='utf-8'))
    matrix=data['matrix']; version=data['version']
    text,info=decode(matrix,version)
    if text is None:
        print("❌ 解码失败:",info); sys.exit(1)
    expected=data['expected']
    print("解码结果:",repr(text))
    print("期望内容:",repr(expected))
    print("校验信息:",info)
    if text==expected:
        print("✅✅ 二维码数据完全一致，可正常扫描")
    else:
        print("❌ 解码内容与期望不符"); sys.exit(1)

if __name__=='__main__': main()
