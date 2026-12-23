"""bbro - the block order of a function as GCC lays it out (pass bb-reorder: find_traces + connect_traces), simulated from a
dump of the pass, and asked `what if a block had another frequency`.

Where a function differs from the original only in the order of its blocks, the order is decided by this pass: it grows traces
from the hottest block, round by round (rounds with falling thresholds on branch probability and block frequency), takes
the next start block from a Fibonacci heap keyed by frequency, and then chains the traces. The dump of the pass holds what the
simulator needs - the blocks with their frequencies, the edges with their probabilities and flags, the log of the pass and
its `Final order:`:
  GCC 4.6               `-fdump-rtl-bbro` (<source>.206r.bbro)                  -> load / sim / connect (the round scripts)
  GCC 4.7 and later     `-fdump-rtl-bbro-details-blocks` (<source>.NNNr.bbro)   -> load5 / sim5 (bb-reorder.c of 4.9, 5)
  (`recoder variants --dump=<option> --keep DIR` leaves one per variant; the plain -fdump-rtl-bbro of GCC 4.7+ has the log
  but neither blocks nor edges: such a dump is refused with the option to use.)

  graph(dump, symbol)                 the graph of one function of a dump (learned=True: with the exceptions of connect_traces
                                      the real final order shows - an edge that is no fall-through, a trace end that is not
                                      duplicated; they are read from this very dump, so the base order is reproduced)
  order(g, freq={bb: f}, eover={}, prob={})   the final order the pass gives the graph - with other block frequencies: the
                                      frequency of an edge follows its source block (frequency x probability), as in the
                                      compiler; prob: other edge probabilities
  flow(g, prob)                       the block frequencies other edge probabilities would give - an estimate
  replay(dump, symbol)                does the simulator give the order the compiler wrote into the dump? (no learning)
  against(base, variant, symbol)      the base graph with the block frequencies and edge probabilities of a really compiled
                                      variant: is the simulated order the variant's real order? - the check of the simulator
                                      itself; a variant whose blocks carry other numbers is paired by graph shape; a miss
                                      says what it stands on (own: is the variant's own dump replayed?)
  blocks(dump, symbol)                the blocks in the final order: frequency, size, source lines, edges
  rtlmap(g)                           GCC 4.6: which block of the RTL listing of the dump is which entry of `Final order:` -
                                      read from the second `Reordered sequence:` (blocks the cleanup merged, blocks of one jump
                                      the pass put in), not paired by order; block sizes, the exact branch probabilities and
                                      the sizes / lines of `blocks` stand on it
  functions(dump)                     the symbols of a dump

What the pass of GCC 4.9 / 5 does differently from 4.6 (sim5 says it in full): whether a block is copied is a matter of its
size in bytes (in Thumb-2 code a jump is 2 bytes: a block is copied into a trace end when it is one 16-bit insn, or up to 16
bytes where the edge is hot), `hot` is measured against the frequency of the entry block, a function that is `unlikely
executed` is laid out for size (original order), and the dump is another one. The thresholds of the rounds, the heap, the
choice of the best successor and the chaining are those of 4.6.

Verified: GCC 4.6.3 (round 67, a function of 796 blocks) - of 22 really compiled source variants with the CFG of the base the
simulated order was the compiler's for 21, the plain replay gives the compiler's order for 20 of the 22 functions of that CU.
Round 68 (a function of 349 blocks, 23 fix-up blocks in its RTL listing; one of 81 with 3 merged copies): with the RTL blocks
paired by rtlmap all 79 REG_BR_PROB notes reach their edges (paired by order: 2) and the insn counts agree with the sizes of the
log; --against with the probabilities of the variant and the pairing by shape predicts 28 of 29 real variants (before: 2 of
13 comparable ones). The size estimate of `blocks` is the log's size for all 686 blocks of two CUs whose size the log names.
GCC 5.4 / 4.9.3: see the evidence lines of the command (report.py). What it does not do: the frequencies a source change gives
the blocks are not known to it - they come from a dump of the variant, from --freq, or from --prob, whose
frequencies are an estimate.

Command: recoder bbro <dump> [function ...] [--blocks] [--freq BB=F,...] [--prob SRC-DST=P,...] [--against VARIANT_DUMP] [--show N]
(The GCC 4.6 simulator and the heap come from the scripts of the recovery rounds as they were verified there - compact code,
kept as it was; the functions above are the interface.)"""
import re, sys, os

EXACT = True        # the exact branch probabilities of the REG_BR_PROB notes instead of the rounded per cent of the dump
OVR = False         # (experiments of the rounds, off: an edge into a block with one predecessor takes that block's frequency)
TWO = False         # (off: the second edge of a two-way block gets what the first leaves)

# ---------------------------------------------------------------- the heap (GCC fibheap.c: the order of equal keys is the order of its lists)
LMIN = -(1 << 63)
class N:
    __slots__ = ('key', 'data', 'parent', 'child', 'left', 'right', 'degree', 'mark')
    def __init__(s, key, data=None):
        s.key = key; s.data = data; s.parent = None; s.child = None
        s.left = s; s.right = s; s.degree = 0; s.mark = 0
    def cmp(s, o): return -1 if s.key < o.key else (1 if s.key > o.key else 0)
    def remove(s):
        ret = None if s is s.left else s.left
        if s.parent is not None and s.parent.child is s: s.parent.child = ret
        s.right.left = s.left; s.left.right = s.right
        s.parent = None; s.left = s; s.right = s
        return ret
    def insert_after(a, b):
        if a is a.right:
            a.right = b; a.left = b; b.right = a; b.left = a
        else:
            b.right = a.right; a.right.left = b; a.right = b; b.left = a
    def insert_before(s, b): s.left.insert_after(b)
    def link(s, parent):
        if parent.child is None: parent.child = s
        else: parent.child.insert_before(s)
        s.parent = parent; parent.degree += 1; s.mark = 0
class H:
    def __init__(s): s.root = None; s.min = None; s.n = 0
    def insert_root(s, x):
        if s.root is None: s.root = x; x.left = x; x.right = x; return
        s.root.insert_after(x)
    def insert(s, key, data, node=None):
        x = node or N(key, data)
        x.key = key; x.data = data
        s.insert_root(x)
        if s.min is None or x.key < s.min.key: s.min = x
        s.n += 1; return x
    def cut(s, x, p):
        x.remove(); p.degree -= 1; s.insert_root(x); x.parent = None; x.mark = 0
    def ccut(s, y):
        while (z := y.parent) is not None:
            if y.mark == 0: y.mark = 1; return
            s.cut(y, z); y = z
    def replace(s, x, key):
        if key > x.key:
            s.delete(x); nx = N(key, x.data); s.insert(key, x.data, nx); return nx
        ok = x.key; x.key = key; y = x.parent
        if ok == key and ok != LMIN: return x
        if y is not None and x.cmp(y) <= 0: s.cut(x, y); s.ccut(y)
        if x.cmp(s.min) <= 0: s.min = x
        return x
    def remove_root(s, x):
        if x.left is x: s.root = None
        else: s.root = x.remove()
    def extract(s):
        ret = s.min
        if ret is None: return None
        x = ret.child; orig = None
        while x is not orig and x is not None:
            if orig is None: orig = x
            y = x.right; x.parent = None; s.insert_root(x); x = y
        s.remove_root(ret); s.n -= 1
        if s.n == 0: s.min = None
        else: s.min = ret.right; s.consolidate()
        return ret
    def consolidate(s):
        a = [None] * 65
        while (w := s.root) is not None:
            x = w; s.remove_root(w); d = x.degree
            while a[d] is not None:
                y = a[d]
                if x.cmp(y) > 0: x, y = y, x
                y.link(x); a[d] = None; d += 1
            a[d] = x
        s.min = None
        for e in a:
            if e is not None:
                s.insert_root(e)
                if s.min is None or e.cmp(s.min) < 0: s.min = e
    def delete(s, x):
        s.replace(x, LMIN)
        assert x is s.min, 'cannot force min'
        s.extract()

# ---------------------------------------------------------------- the simulator (find_traces, connect_traces)
BT=[400,200,100,0,0];ET=[500,200,50,0,0]
class G: pass
def sect(dump,sym):
    t=open(dump,errors='replace').read();i=t.index('('+sym+')');i=t.rindex(';; Function',0,i);j=t.find('\n;; Function',i+10);return t[i:j if j>0 else len(t)]
def load(dump,sym):
    s=sect(dump,sym);g=G();L=s.split('\n');g.lines=L
    a=next(i for i,l in enumerate(L) if l.startswith('STC - round 1'));z=next(i for i,l in enumerate(L) if l.startswith('Final order:'))
    g.log=[l for l in L[a:z] if re.match(r'STC|Getting|Basic block \d+ was|  Possible|Changing key|Rotating|Selecting|Duplicated|Block \d+ ',l)]
    fo=[int(x) for x in L[z+1].split()];g.final=fo;g.final0=list(fo)
    new={k+2:b for k,b in enumerate(fo)};g.map=new
    g.freq={};g.succ={};cur=None
    blk=re.compile(r'Basic block (\d+) , .*freq (-?\d+)')
    for k in range(z,len(L)):
        m=blk.match(L[k])
        if m:
            cur=int(m.group(1));cb=new.get(cur,-cur)
            if cb in g.succ: break
            g.freq[cb]=int(m.group(2));g.succ[cb]=[];mode=None;continue
        if cur is None: continue
        l=L[k]
        if l.startswith('Successors:'): mode='s';l=l[11:]
        elif l.startswith('Predecessors:') : mode='p';l=''
        elif not l.startswith('  ') and l.strip()=='' : mode=None
        elif re.match(r'(;;|Registers|Invalid|\d+ registers|\()',l): mode=None
        if mode=='s':
            for m in re.finditer(r'(\d+|EXIT|ENTRY)(?: \[([\d.]+)%\])?(?:\s+\(([^)]*)\))?',re.sub(r'count:\d+','',l)):
                d=m.group(1);d=-1 if d in('EXIT','1') else new.get(int(d),-int(d))
                g.succ[cb].append([d,round(float(m.group(2) or 0)*100),set((m.group(3) or '').split(','))])
    g.exact=set()
    return g
def exactprobs(g,dump,sym):
    """bbsim3: exact branch probabilities from REG_BR_PROB notes (dump % has 0.1% precision).
    The insn stream has fixup jump blocks inserted by cfg_layout_finalize, so stream bb numbers are
    mapped to original numbers by dropping the fixups (new jump-only blocks) and zipping with Final order."""
    import os
    if RTLMAP and rtlmap(g) is not None: return _exact46(g,rtlmap(g))      # (the blocks of the RTL listing paired as the dump names them - below: by order, where it does not)
    L=g.lines;k=max(i for i,l in enumerate(L) if l.startswith('Final order:'))
    pre=dump.replace('206r.bbro','205r.dce')
    newu=set(int(x) for x in re.findall(r'scanning new insn with uid = (\d+)',chr(10).join(L)))
    if pre!=dump and os.path.exists(pre):
        ps=sect(pre,sym);maxuid=max(int(x) for x in re.findall(r'^\((?:insn|call_insn|jump_insn|code_label|note|barrier)\S* (\d+) ',ps,re.M))
    else: maxuid=min(newu)-1 if newu else 1<<30
    blks=[];cur=None;labs=[]
    for l in L[k:]:
        m=re.match(r'\(code_label(?:/s)? (\d+) ',l)
        if m: labs.append(int(m.group(1)));continue
        m=re.match(r'\(note (\d+) .*\[bb (\d+)\] NOTE_INSN_BASIC',l)
        if m: cur={'bb':int(m.group(2)),'ins':[],'labs':labs,'p':None,'tgt':None};labs=[];blks.append(cur);continue
        if cur is None: continue
        m=re.match(r'\((insn|call_insn|jump_insn)\S* (\d+) \d+ \d+ \d+ (\(\w+)?',l)
        if m:
            if m.group(1)=='insn' and m.group(3) in ('(use','(clobber'): continue
            cur['ins'].append((m.group(1),int(m.group(2))))
        if cur['ins'] and cur['ins'][-1][0]=='jump_insn':
            m=re.search(r'\(label_ref:SI (\d+)\)',l)
            if m and cur['tgt'] is None: cur['tgt']=int(m.group(1))
            m=re.search(r'REG_BR_PROB \(const_int (\d+)',l)
            if m: cur['p']=int(m.group(1))
    fix=[i for i,x in enumerate(blks) if len(x['ins'])==1 and x['ins'][0][0]=='jump_insn' and (x['ins'][0][1]>maxuid or x['ins'][0][1] in newu)]
    extra=len(blks)-len(g.final)
    if extra<0 or len(fix)<extra: return
    drop=set(fix[:extra]) if len(fix)==extra else set(sorted(fix,key=lambda i:(blks[i-1]['ins'][-1][0]=='jump_insn' if blks[i-1]['ins'] else 1))[:extra])
    keep=[x for i,x in enumerate(blks) if i not in drop]
    lab={}
    for i,x in enumerate(blks):
        if i in drop: continue
        for q in x['labs']: lab[q]=x
    orig={id(x):o for x,o in zip(keep,g.final)}
    for x in keep:
        b=orig[id(x)]
        if x['p'] is None or b not in g.succ: continue
        es=g.succ[b];t=lab.get(x['tgt'])
        if t is None: continue
        tb=orig[id(t)];tk=[e for e in es if e[0]==tb];ot=[e for e in es if e[0]!=tb]
        if len(es)==2 and len(tk)==1 and len(ot)==1:
            p=x['p']
            if abs(tk[0][1]-p)>6 or abs(ot[0][1]-(10000-p))>6: g.badexact=getattr(g,'badexact',[])+[(b,tb,p,tk[0][1])];continue
            tk[0][1]=p;ot[0][1]=10000-p;g.exact.add(b)
def prep(g):
    for q in (0,1,-1,-0): g.succ.pop(q,None)
    intr=set()
    for l in g.lines:
        if l.startswith('Trace ') and '):' in l: intr|=set(int(x) for x in re.findall(r'(\d+) \[',l.split('):',1)[1]))
    g.dups={}
    dorig={int(y):int(x) for x,y in re.findall(r'Duplicated bb (\d+) \(created bb (\d+)\)',chr(10).join(g.lines))}
    g.dsrc=set(dorig.values());g.dorig=dorig
    if intr:
        for m in [b for b in g.succ if b not in intr]:
            sm=sorted(e[0] for e in g.succ[m])
            cand=[x for x in intr if x in g.succ and sorted(e[0] for e in g.succ[x])==sm and g.freq[x]>=g.freq[m]]
            if m in dorig: cand=[dorig[m]]
            g.dups[m]=cand
        for m,c in g.dups.items():
            x=c[0] if len(c)==1 else None
            for b in g.succ:
                for e in g.succ[b]:
                    if e[0]==m and x is not None: e[0]=x
            if x is not None: g.freq[x]=g.freq[x]
            del g.succ[m];g.freq.pop(m,None)
        g.final=[b if b in g.succ else (g.dups[b][0] if len(g.dups.get(b,[]))==1 else b) for b in g.final]
    g.pred={b:[] for b in g.succ};ent=None
    for b,es in g.succ.items():
        for e in es:
            if len(e)==3: e.append(b)
            if e[0] in g.pred: g.pred[e[0]].append(e)
    for b,es in g.succ.items():
        for e in es:
            f=(g.freq[b]*e[1]+5000)//10000
            if OVR and b not in g.exact and e[0] in g.pred and len(g.pred[e[0]])==1 and abs(f-g.freq[e[0]])<=1+g.freq[b]//1000: f=g.freq[e[0]]
            if len(e)==4: e.append(f)
            else: e[4]=f
        if TWO and len(es)==2 and b not in g.exact:
            for x,y in ((es[0],es[1]),(es[1],es[0])):
                sx=x[0] in g.pred and len(g.pred[x[0]])==1;sy=y[0] in g.pred and len(g.pred[y[0]])==1
                if sx and not sy and abs(g.freq[b]-x[4]-y[4])<=2+g.freq[b]//1000: y[4]=max(0,g.freq[b]-x[4])
def calib(g):
    seenk=set()
    for l in g.log:
        m=re.match(r'Changing key for bb (\d+) from -?\d+ to (-\d+)',l) or re.match(r'  Possible .*: (\d+) \(key: (-\d+)\)',l)
        if not m: continue
        b,k=int(m.group(1)),-int(m.group(2))
        if b not in g.pred: continue
        if k<1000000:
            if b not in seenk:
                seenk.add(b)
                if k!=g.freq[b] and b in g.dsrc: g.freq[b]=k
            continue
        p=(k-1000000-g.freq[b])//100
        es=[e for e in g.pred[b] if abs(e[4]-p)<=1+g.freq[e[3]]//900]
        if es and not any(e[4]==p for e in es): min(es,key=lambda e:abs(e[4]-p))[4]=p
def sim(g,freq=None,copyable=(),calls=(),entry=2,eover=None):
    """bbsim4 (dv7): freq overrides {bb:freq}; an edge's frequency follows its SOURCE block only
    (EDGE_FREQUENCY = src freq x prob) - the dv5/dv6 rule that gave a single-pred destination its own overridden
    frequency is gone (a dead guard removed by VRP leaves the switch edge into the case head unscaled).
    eover: {(src,dst): edge frequency} explicit edge overrides."""
    copyable=copyable or g.copy;calls=calls or getattr(g,'calls',());F=dict(g.freq);F.update(freq or {})
    def ef(e):
        if eover and (e[3],e[0]) in eover: return eover[(e[3],e[0])]
        if freq and e[3] in freq: return (F[e[3]]*e[1]+5000)//10000
        return e[4]
    log=[];vis={};eot=set();heapof={};traces=[]
    def key(b):
        p=0
        for e in g.pred[b]:
            if (e[3] in eot) or 'dfs_back' in e[2]: p=max(p,ef(e))
        return -(1000000+100*p+F[b]) if p else -F[b]
    heap=H();heapof[entry]=[heap,heap.insert(key(entry),entry)];mx=F[entry]
    for r in range(5):
        log.append('STC - round %d'%(r+1));new=H();bt=10*BT[r];et=mx*ET[r]//1000
        while heap.n:
            b=heap.extract().data;heapof.pop(b);log.append('Getting bb %d'%b)
            if r<4 and F[b]<et:
                k=key(b);heapof[b]=[new,new.insert(k,b)];log.append('  Possible start point of next round: %d (key: %d)'%(b,k));continue
            n=len(traces);tr=[b];traces.append((r+1,tr))
            while True:
                vis[b]=n
                if b in heapof: h,x=heapof.pop(b);h.delete(x)
                log.append('Basic block %d was visited in trace %d'%(b,n))
                call=b in calls;best=None;bp=bf=-1<<30
                for e in g.succ[b]:
                    d,pr,fl=e[:3]
                    if d not in g.succ or d in vis and vis[d]!=n: continue
                    if call:
                        if 'can_fallthru' in fl: best=e
                        continue
                    if 'can_fallthru' not in fl or fl&{'ab','eh','abcall','complex'} or pr<bt or ef(e)<et: continue
                    fq=F[d];dp=bp//10;df=bf//10
                    if best is None: ok=True
                    elif pr>bp+dp: ok=True
                    elif pr<bp-dp: ok=False
                    elif fq<bf-df: ok=True
                    elif fq>bf+df: ok=False
                    else: ok=g.prev.get(d)==b
                    if ok: best=e;bp=pr;bf=fq
                if best is not None and len(g.pred[best[0]])>=2 and best[0] in copyable: best=None
                for e in g.succ[b]:
                    d=e[0]
                    if e is best or d not in g.succ or d in vis: continue
                    k=key(d)
                    if d in heapof:
                        h,x=heapof[d]
                        if x.key!=k: log.append('Changing key for bb %d from %d to %d.'%(d,x.key,k));heapof[d]=[h,h.replace(x,k)]
                    else:
                        w=heap
                        if r<4 and F[d]<et and ('can_fallthru' not in e[2] or 'complex' in e[2] or e[1]<bt or ef(e)<et): w=new
                        heapof[d]=[w,w.insert(k,d)];log.append('  Possible start of %s round: %d (key: %d)'%('this' if w is heap else 'next',d,k))
                if best is None: break
                if best[0] in vis:
                    if best[0]!=b and ef(best)>4*F[best[0]]//5 and best[0]!=g.first:
                        log.append('Rotating loop %d - %d'%(best[0],b))
                        i0=tr.index(best[0]);loop=tr[i0:];bb=be=None;bq=-1;pref=False
                        for c in loop:
                            for e in g.succ[c]:
                                if e[0] not in g.succ or vis.get(e[0])==n or 'can_fallthru' not in e[2] or e[2]&{'ab','eh'}: continue
                                cp=e[0] not in vis or any(t[1][0]==e[0] for t in traces[:-1])
                                if pref:
                                    if cp and ef(e)>bq: bq=ef(e);be=e;bb=c
                                elif cp: pref=True;bq=ef(e);be=e;bb=c
                                elif be is None or ef(e)>bq: bq=ef(e);be=e;bb=c
                        if bb is not None: j=loop.index(bb);tr[i0:]=loop[j+1:]+loop[:j+1];b=bb
                    break
                bk=best
                for e in g.succ[b]:
                    d=e[0]
                    if e is not best and d in g.succ and 'can_fallthru' in e[2] and not e[2]&{'ab','eh'} and d not in vis and len(g.pred[d])==1 and len(g.succ[d])==1 and 'can_fallthru' in g.succ[d][0][2] and g.succ[d][0][0]==best[0] and 2*F[d]>=ef(best): bk=e;break
                b=bk[0];tr.append(b)
            eot.add(b)
            for e in g.succ[b]:
                d=e[0]
                if d not in g.succ or d in vis: continue
                if d in heapof:
                    h,x=heapof[d];k=key(d)
                    if x.key!=k: log.append('Changing key for bb %d from %d to %d.'%(d,x.key,k));heapof[d]=[h,h.replace(x,k)]
        heap=new
    return log,traces,F,ef
def connect(g,traces,F=None,ef=None):
    """bbsim4: F / ef of the simulated scenario (sim's 3rd / 4th results) - the copy decisions use them"""
    F=F or g.freq;ef=ef or (lambda e:e[4])
    tl=[t[1] for t in traces];st={t[0]:i for i,t in enumerate(tl)};en={t[-1]:i for i,t in enumerate(tl)};con=set();out=[];cn=[]
    res={}  # bbsim3: duplicate_block moves EDGE_FREQUENCY to the copy; copy_bb_p refuses once the original's frequency is 0
    ok=lambda e:'can_fallthru' in e[2] and not e[2]&{'ab','eh'} and (e[3],e[0]) not in getattr(g,'nocf',())
    for i in range(len(tl)):
        if i in con: continue
        con.add(i);ch=[i];t2=i
        while t2>0:
            best=None;bl=0
            for e in g.pred[tl[t2][0]]:
                if ok(e) and e[3] in en and en[e[3]] not in con and (best is None or e[1]>best[1] or e[1]==best[1] and len(tl[en[e[3]]])>bl): best=e;bl=len(tl[en[e[3]]])
            if best is None: break
            t2=en[best[3]];con.add(t2);ch.insert(0,t2);cn.append((best[3],best[0]))
        t=i
        while True:
            best=None;bl=0
            for e in g.succ[tl[t][-1]]:
                if e[0] in g.succ and ok(e) and e[0] in st and st[e[0]] not in con and (best is None or e[1]>best[1] or e[1]==best[1] and len(tl[st[e[0]]])>bl): best=e;bl=len(tl[st[e[0]]])
            if best is None:
                best=None;nb=None;tc=False
                for e in g.succ[tl[t][-1]]:
                    if e[0] not in g.succ or not ok(e): continue
                    if best is None or e[1]>best[1]:
                        if e[0] in st and len(tl[st[e[0]]])==1: best=e;tc=True;nb=None;continue
                        b2=None
                        for e2 in g.succ[e[0]]:
                            d=e2[0]
                            if d not in g.succ: 
                                if b2 is None: best=e;b2=e2;nb=None;tc=True
                                continue
                            if ok(e2) and d in st and st[d] not in con and ef(e2)>=g.fth and (b2 is None or e2[1]>b2[1] or e2[1]==b2[1] and len(tl[st[d]])>len(tl[st[b2[0]]] if b2[0] in st else [])):
                                best=e;b2=e2;nb=d;tc=True
                if tc and best[0] in g.dupset and tl[t][-1] not in getattr(g,'nodup',()) and res.get(best[0],F[best[0]])>0 and (ef(best)>=g.fth and ef(best)>=10 or g.cnt.get(best[0],9)<=1):
                    res[best[0]]=max(0,res.get(best[0],F[best[0]])-ef(best));tl.append([('dup',best[0])]);ch.append(len(tl)-1);cn.append(('dup',best[0]))
                    if nb is not None: t=st[nb];con.add(t);ch.append(t);cn.append((best[0],nb));continue
                break
            t=st[best[0]];con.add(t);ch.append(t);cn.append((best[3],best[0]))
        for c in ch: out+=[x[1] if isinstance(x,tuple) else x for x in tl[c]]
    return out,cn
def setup(dump,sym):
    g=load(dump,sym)
    if EXACT: exactprobs(g,dump,sym)
    prep(g);calib(g);m={}
    prevs=[int(x) for x in re.findall(r'^\s*\d+ bb (\d+)\s+\[',chr(10).join(g.lines),re.M)]
    ids=sorted(b for b in g.succ if b>=2);g.prev={b:a for a,b in zip(ids,ids[1:])};g.first=2
    nc=set(int(x) for x in re.findall(r"^Block (\d+) can't",chr(10).join(g.log),re.M));g.nocopy=nc
    cnt={};last={};cur=None;k=max(i for i,l in enumerate(g.lines) if l.startswith('Final order:'))
    for l in g.lines[k:]:
        m=re.match(r'\(note .*\[bb (\d+)\] NOTE_INSN_BASIC',l)
        if m: cur=g.map.get(int(m.group(1)));cnt[cur]=0
        elif re.match(r'\((insn|call_insn|jump_insn)',l) and cur:
            cnt[cur]+=2 if l.startswith('(call') else 1;last[cur]=l.startswith('(call')
    import os
    pre=dump.replace('206r.bbro','205r.dce')
    newu=set(int(x) for x in re.findall(r'scanning new insn with uid = (\d+)',chr(10).join(g.lines)))
    if True:
        if pre!=dump and os.path.exists(pre):
            ps=sect(pre,sym);maxuid=max(int(x) for x in re.findall(r'^\((?:insn|call_insn|jump_insn|code_label|note|barrier)\S* (\d+) ',ps,re.M))
        else: maxuid=min(newu)-1 if newu else 1<<30
        k=max(i for i,l in enumerate(g.lines) if l.startswith('Final order:'))
        blks=[];cur=None
        for l in g.lines[k:]:
            m=re.match(r'\(note (\d+) .*\[bb (\d+)\] NOTE_INSN_BASIC',l)
            if m: cur=[int(m.group(1)),[]];blks.append(cur);continue
            if cur is None: continue
            m=re.match(r'\((insn|call_insn|jump_insn)\S* (\d+) \d+ \d+ \d+ (\(\w+)?',l)
            if m:
                if m.group(1)=='insn' and m.group(3) in ('(use','(clobber'): continue
                cur[1].append((m.group(1),int(m.group(2))))
        fix=[i for i,(nu,ins) in enumerate(blks) if len(ins)==1 and ins[0][0]=='jump_insn' and (ins[0][1]>maxuid or ins[0][1] in newu)]
        extra=len(blks)-len(g.final)
        if extra>=0 and len(fix)>=extra:
            # drop fixups: prefer those whose previous block does not end in a jump
            drop=set(fix[:extra]) if len(fix)==extra else set(sorted(fix,key=lambda i:(blks[i-1][1][-1][0]=='jump_insn' if blks[i-1][1] else 1))[:extra])
            keep=[x for i,x in enumerate(blks) if i not in drop]
            cnt={};last={}
            for ob,(nu,ins) in zip(g.final,keep):
                body=[t for t in ins]
                if body and body[-1][0]=='jump_insn': body=body[:-1]
                cnt[ob]=len(body)+(1 if ins and ins[-1][0]=='jump_insn' else 0);last[ob]=bool(body) and body[-1][0]=='call_insn' and sum(1 for e in g.succ.get(ob,[]) if not e[2]&{'eh','ab','abcall'})<=1
            g.prebased=True
    if RTLMAP and rtlmap(g) is not None: cnt,last=_sizes46(g,rtlmap(g));g.prebased=True      # (read from the dump's own pairing of the RTL blocks, where it has one)
    g.cnt=cnt;g.dupset=set(int(x) for x in re.findall(r'Duplicated bb (\d+)',chr(10).join(g.lines)));g.fth=max(e[4] for e in g.succ[2]) if 0 else g.freq.get(2,10000)//10;g.copy={b for b in g.succ if b not in nc and len(g.pred[b])>=2 and g.freq[b]>0 and cnt.get(b,9)<=1};g.calls={b for b,v in last.items() if v};return g

# ---------------------------------------------------------------- GCC 4.6: the blocks of the RTL listing against `Final order:`
RTLMAP = True        # pair the RTL blocks with the entries of `Final order:` as the second `Reordered sequence:` names them (off: by order, as before)
FIXJUMP = False      # (off: a jump the pass put at the end of a block when it left cfglayout mode counts as an insn of the block, as it did when the simulator was checked against real compiles - with it left out the function of 796 blocks is not replayed)
_SEQ46 = re.compile(r'^ (\d+) (?:bb (\d+)|(compensation)|duplicate of (\d+))\s+\[(-?\d+)\]')
_INS46 = re.compile(r'\((insn|call_insn|jump_insn)\S* (\d+) \d+ \d+ \d+ (\(\w+)?')
_LAB46 = re.compile(r'\(label_ref(?::\w+)? (\d+)\)')

def _rtl46(lines):
    """The blocks of an RTL listing (GCC 4.6) in its order -> [dict(bb, labs = [labels in front of it], ins = [[kind, uid,
    text]] (use / clobber insns left out), p = the REG_BR_PROB of the jump at its end, tgt = the label that jump goes to)]."""
    blks = []; cur = None; labs = []; last = None
    for l in lines:
        m = re.match(r'\(code_label(?:/\w+)* (\d+) ', l)
        if m: labs.append(int(m.group(1))); last = None; continue
        m = re.match(r'\(note (\d+) .*\[bb (\d+)\] NOTE_INSN_BASIC', l)
        if m: cur = dict(bb=int(m.group(2)), ins=[], labs=labs, p=None, tgt=None); labs = []; blks.append(cur); last = None; continue
        if cur is None: continue
        m = _INS46.match(l)
        if m:
            last = None
            if m.group(1) == 'insn' and m.group(3) in ('(use', '(clobber'): continue
            last = [m.group(1), int(m.group(2)), l]; cur['ins'].append(last)
        elif l.startswith('('): last = None; continue                    # (a note, a barrier)
        elif last is not None: last[2] += '\n' + l
        if last is not None and last[0] == 'jump_insn':
            m = _LAB46.search(l)
            if m and cur['tgt'] is None: cur['tgt'] = int(m.group(1))
            m = re.search(r'REG_BR_PROB \(const_int (\d+)', l)
            if m: cur['p'] = int(m.group(1))
    return blks

def rtlmap(g):
    """GCC 4.6: which block of the RTL listing of the dump is which entry of `Final order:`.
    The pass numbers the blocks anew twice: when the order is found (the listing `Basic block N` behind the first `Reordered
    sequence:` - block k + 2 is the k-th entry of `Final order:`), and again when it leaves cfglayout mode. In between the
    cleanup merges blocks (`Merged blocks A and B.`: a copy into the block in front of it, a block into its only predecessor)
    and the fix-up puts a block of one jump behind a block that no longer falls through. So the RTL listing has other blocks
    than `Final order:` has entries, and pairing the two by order goes wrong behind the first merge. The second `Reordered
    sequence:` names, for every block of the RTL listing in its order, the number it had in the first numbering (`bb M`) or
    says `compensation` (a fix-up block): the pairing is read from it, not guessed.
    -> dict(rows = [dict(rtl = its number in the RTL listing, parts = [index into `Final order:`, ...] - the block itself and
            the blocks merged into it, in the order of their code; none for a fix-up block -, fix, cut = {index: uids of the
            insns that block brought into the merge})], at = {index into `Final order:`: (row, place among its parts)},
            gone = [indices that have no block in the RTL listing - removed by the cleanup], fixups, merged (blocks that stand
            in another one), blocks = the RTL blocks (_rtl46), newu = uids of the insns made after the order was found)
       or None when the dump does not have the two listings, or they do not fit its RTL (the callers then pair by order)."""
    if hasattr(g, '_rtl'): return g._rtl
    g._rtl = None; L = g.lines; n = len(g.final)
    z = next((i for i, l in enumerate(L) if l.startswith('Final order:')), None)
    seq = [i for i in range(z, len(L)) if L[i].startswith('Reordered sequence:')] if z is not None else []
    if len(seq) < 2: return None
    r1, r2 = seq[0], seq[-1]; parts = {}; cut = {}; cur = None; newu = set()
    for l in L[r1:r2]:
        m = re.match(r'Merging block (\d+) into block (\d+)\.\.\.', l)
        if m: cur = [int(m.group(1)), []]; continue
        m = re.match(r'Merged (?:blocks )?(\d+) and (\d+)', l)
        if m:
            a, b = int(m.group(1)), int(m.group(2)); parts[a] = parts.get(a, [a]) + parts.pop(b, [b])
            if cur is not None and cur[0] == b: cut[b] = set(cur[1])
            cur = None; continue
        m = re.match(r'scanning new insn with uid = (\d+)', l)
        if m: newu.add(int(m.group(1))); continue
        if cur is not None:
            m = re.match(r'(?:verify found no changes in insn with uid = |rescanning insn with uid = |changing bb of uid )(\d+)', l)
            if m: cur[1].append(int(m.group(1)))
    ent = []
    for l in L[r2 + 1:]:
        m = _SEQ46.match(l)
        if not m: break
        ent.append(m)
    blks = _rtl46(L[r2 + 1 + len(ent):])
    if not ent or [x['bb'] for x in blks] != [int(m.group(1)) for m in ent]: return None
    rows = []; at = {}
    for k, m in enumerate(ent):
        M = int(m.group(2)) if m.group(2) is not None else None
        if M is None or M - 2 >= n: rows.append(dict(rtl=int(m.group(1)), parts=[], fix=True, cut={})); continue      # (a block made after the order was found)
        ps = [p - 2 for p in parts.get(M, [M])]
        if any(not 0 <= p < n or p in at for p in ps): return None
        rows.append(dict(rtl=int(m.group(1)), parts=ps, fix=False, cut={p - 2: cut[p] for p in parts.get(M, [M])[1:] if p in cut}))
        for j, p in enumerate(ps): at[p] = (k, j)
    g._rtl = dict(rows=rows, at=at, gone=sorted(set(range(n)) - set(at)), fixups=sum(1 for r in rows if r['fix']), merged=sum(len(r['parts']) - 1 for r in rows if r['parts']), blocks=blks, newu=newu)
    return g._rtl

def _segs46(g, m):
    """The insns of every entry of `Final order:` that has a block in the RTL listing -> {index: dict(ins = [[kind, uid, text]]
    | None (it stands merged in another block and the dump does not say where it begins), jump = the jump the pass put at its
    end when it left cfglayout mode | None, row, first / last = it begins / ends its RTL block)}. A merged block is taken
    apart by the uids the merge names (`Merging block B into block A...` lists the insns of B)."""
    out = {}
    for k, (row, x) in enumerate(zip(m['rows'], m['blocks'])):
        ps = row['parts']
        if not ps: continue
        rest = list(x['ins']); jump = None; segs = {}
        if rest and rest[-1][0] == 'jump_insn' and rest[-1][1] in m['newu']: jump = rest.pop()
        for p in reversed(ps[1:]):
            u = row['cut'].get(p)
            if u is None: rest = None; break
            i = len(rest)
            while i > 0 and rest[i - 1][1] in u: i -= 1
            segs[p] = rest[i:]; rest = rest[:i]
        if rest is not None: segs[ps[0]] = rest
        for j, p in enumerate(ps):
            out[p] = dict(ins=segs.get(p) if rest is not None else None, jump=jump if j == len(ps) - 1 else None, row=k, first=j == 0, last=j == len(ps) - 1)
    return out

def _exact46(g, m):
    """exactprobs with the pairing of rtlmap: the REG_BR_PROB note of the jump that ends an RTL block belongs to the last
    entry of `Final order:` in it, the label in front of it to the first."""
    lab = {}
    for row, x in zip(m['rows'], m['blocks']):
        if not row['parts']: continue
        for q in x['labs']: lab[q] = g.final[row['parts'][0]]
    for row, x in zip(m['rows'], m['blocks']):
        if not row['parts'] or x['p'] is None: continue
        b = g.final[row['parts'][-1]]; tb = lab.get(x['tgt'])
        if b not in g.succ or tb is None: continue
        es = g.succ[b]; tk = [e for e in es if e[0] == tb]; ot = [e for e in es if e[0] != tb]
        if len(es) == 2 and len(tk) == 1 and len(ot) == 1:
            p = x['p']
            if abs(tk[0][1] - p) > 6 or abs(ot[0][1] - (10000 - p)) > 6: g.badexact = getattr(g, 'badexact', []) + [(b, tb, p, tk[0][1])]; continue
            tk[0][1] = p; ot[0][1] = 10000 - p; g.exact.add(b)

def _sizes46(g, m):
    """The insn count of each block and whether it ends in a call, as setup takes them, with the pairing of rtlmap
    -> (cnt, last). A block that stands merged where the dump does not say where it begins has no count (it is not copied)."""
    cnt = {}; last = {}; S = _segs46(g, m)
    for p in (p for row in m['rows'] for p in row['parts']):              # (in the order of the listing: of a block and its copy the later one counts, as before)
        s = S[p]
        if s['ins'] is None: continue
        ob = g.final[p]; ins = s['ins'] + ([s['jump']] if (s['jump'] is not None and not FIXJUMP) else [])      # (FIXJUMP, see above)
        body = ins[:-1] if ins and ins[-1][0] == 'jump_insn' else ins
        cnt[ob] = len(ins); last[ob] = bool(body) and body[-1][0] == 'call_insn' and sum(1 for e in g.succ.get(ob, []) if not e[2] & {'eh', 'ab', 'abcall'}) <= 1
    return cnt, last

_LEN46 = {'*epilogue_insns': 44, 'sibcall_epilogue': 44, '*arm_cmpdi_unsigned': 8, '*arm_movdi_vfp': 8}      # (lengths the machine description of GCC 4.6 writes out; checked against the sizes the log names)

def _len46(kind, text, thumb):
    """The length the size estimate of a listing (blocks) takes for an insn of a GCC 4.6 dump: _len5, and the patterns of 4.6
    that have a fixed length of their own. Not used by the simulator, which counts insns for these dumps."""
    m = re.findall(r'\{([^{}]+)\}', text); name = m[-1].split()[-1] if m else ''
    return _LEN46[name] if name in _LEN46 else _len5(kind, text, thumb)

def _reprob(g, prob):
    """A copy of a GCC 4.6 graph with other edge probabilities ({(source, destination): 1/10000}): the frequency of such an
    edge is that of its source block x the new probability (the edges, and the lists of predecessors, in their order)."""
    h = G(); h.__dict__.update(g.__dict__); h.succ = {b: [list(e) for e in es] for b, es in g.succ.items()}; h.pred = {b: [] for b in g.pred}
    for b, es in h.succ.items():
        for e in es:
            if (b, e[0]) in prob: e[1] = prob[(b, e[0])]; e[4] = (g.freq[b] * e[1] + 5000) // 10000
            if e[0] in h.pred: h.pred[e[0]].append(e)
    for b in h.pred:                                                      # (the order of the predecessors is that of g)
        o = {id_: i for i, id_ in enumerate((e[3], e[0]) for e in g.pred[b])}; h.pred[b].sort(key=lambda e: o.get((e[3], e[0]), len(o)))
    return h

# ---------------------------------------------------------------- GCC 4.7 and later (4.9, 5): the dump reader
class DumpError(Exception): pass

DUMP5 = '-fdump-rtl-bbro-details-blocks'        # what a dump of GCC 4.7+ needs: the blocks (-blocks) with the probabilities and flags of their edges (-details)
_HEAD5 = re.compile(r'^;; Function .*\((\S+), funcdef_no=\d+[^\n]*$', re.M)
_FL5 = dict(FALLTHRU='fallthru', ABNORMAL='ab', ABNORMAL_CALL='abcall', EH='eh', PRESERVE='preserve', FAKE='fake', DFS_BACK='dfs_back', CAN_FALLTHRU='can_fallthru',
            IRREDUCIBLE_LOOP='irreducible', SIBCALL='sibcall', LOOP_EXIT='loop_exit', TRUE_VALUE='true', FALSE_VALUE='false', EXECUTABLE='exec', CROSSING='crossing')
_COMPLEX5 = {'ab', 'abcall', 'eh', 'preserve'}                                  # EDGE_COMPLEX
_INSN5 = re.compile(r'\((insn|call_insn|jump_insn|code_label|note|barrier|jump_table_data|debug_insn)(?:/\w+)* (\d+) ')
_BLK5 = re.compile(r'basic block (\d+), loop depth \d+, count -?\d+, freq (-?\d+)')
_EDGE5 = re.compile(r'\s+(\d+|ENTRY|EXIT)(?: \[([\d.]+)%\])?\s*(?:count:\d+)?\s*(?:\(([A-Z_,]+)\))?\s*$')
_TEXT5 = {}

def _text5(dump):
    """The text of a dump and where its functions stand: {symbol: (start, end, header line)} - read once per file state."""
    st = os.stat(dump); k = (os.path.abspath(dump), st.st_mtime_ns, st.st_size)
    if k not in _TEXT5:
        with open(dump, errors='replace') as f: t = f.read()
        ms = list(re.finditer(r'^;; Function [^\n]*$', t, re.M)); idx = {}
        for i, m in enumerate(ms):
            h = m.group(0); m5 = re.search(r'\((\S+), funcdef_no=\d+', h)
            if m5: idx.setdefault(m5.group(1), (m.start(), ms[i + 1].start() if i + 1 < len(ms) else len(t), h))
        while len(_TEXT5) >= 3: _TEXT5.pop(next(iter(_TEXT5)))                               # (the base, a variant, one more)
        _TEXT5[k] = dict(t=t, idx=idx)
    return _TEXT5[k]

def is5(dump, sym=None):
    """Is the dump (the function sym of it) one of GCC 4.7 or later - `;; Function name (symbol, funcdef_no=...)` headers?"""
    c = _text5(dump); return bool(c['idx']) if sym is None else sym in c['idx']

def _len5(kind, text, thumb):
    """The least length in bytes the compiler takes for an insn of a block when it asks whether the block is small enough to
    be copied (get_attr_min_length) - read off the pattern name and the operands the dump prints. Thumb-2: 2 for the 16-bit
    forms the machine description names, 4 otherwise; ARM: 4. The sizes the log gives (`Block N can't be copied because its
    size = S`) go before this estimate; it is for the blocks the base compile did not ask about."""
    if kind == 'insn' and re.match(r'\(insn(?:/\w+)* \d+ \d+ \d+ \d+ \((use|clobber) ', text): return 0
    m = re.findall(r'\{([^{}]+)\}', text); name = m[-1].split()[-1] if m else ''
    if name in _NOLEN5: return 0
    if name in _LEN5: return _LEN5[name]
    if not thumb: return 2 if kind == 'jump_insn' and name in _JUMP2 else 4          # (ARM code: 4, but a jump counts 2 - see setup5)
    ce = 2 if '(cond_exec ' in text else 0                               # (an insn of an IT block: the estimate adds the IT)
    if name.endswith(('_short', '_shortim')): return 2 + ce
    if kind == 'jump_insn': return 2 if name in _JUMP2 else 4
    if kind == 'call_insn': return 4
    L = text.split('\n'); d = re.search(r'\(set \((reg|mem)(?:/\w+)*:\w+ (\d+)?', L[0]); reg = r'\(reg(?:/\w+)*:\w+ (\d+) '
    s = next((l.strip() for l in L[1:] if re.match(r' {8}\(', l)), ''); o = next((l.strip() for l in L[1:] if re.match(r' {12}\(', l)), '')
    lo = lambda x: x is not None and int(x.group(1)) < 8
    if name in _MOV5:                                                    # a move: 16 bits between core registers (a byte: also the store of a low register)
        r = re.match(reg, s)
        if d and d.group(1) == 'reg' and r: return (2 if int(d.group(2)) < 16 and int(r.group(1)) < 16 else 4) + ce
        if name == '*arm_movqi_insn' and d and d.group(1) == 'mem' and lo(r):          # strb of a low register at [low] / [low, #0..31] / [low, low]
            t = text.replace('\n', ' '); a = re.search(r'\(set \(mem(?:/\w+)*:QI \((?:reg(?:/\w+)*:SI (\d+) |plus:SI \(reg(?:/\w+)*:SI (\d+) [^()]*(?:\[[^\]]*\]\s*)*\)\s*\((?:const_int (-?\d+)|reg(?:/\w+)*:SI (\d+) ))', t)
            if a and int(a.group(1) or a.group(2)) < 8 and (a.group(1) is not None or (a.group(3) is not None and 0 <= int(a.group(3)) <= 31) or (a.group(4) is not None and int(a.group(4)) < 8)): return 2 + ce
        return 4 + ce
    if name == '*thumb2_movdf_vfp': return (4 if any(16 <= int(x) < 100 for x in re.findall(reg, text)) else 8) + ce          # (a double in core registers: two words)
    if name.startswith('unaligned_load'):                                # ldr into a low register: 16 bits
        return (2 if d and d.group(1) == 'reg' and int(d.group(2) or 99) < 8 else 4) + ce
    if name == '*arm_cmpsi_insn':                                        # cmp reg, reg / cmp low, #0..255
        a = re.match(r'\(compare:\w+ ' + reg, s); k = re.match(r'\(const_int (-?\d+)', o)
        return (2 if re.match(reg, o) or (k and lo(a) and 0 <= int(k.group(1)) <= 255) else 4) + ce
    if name == '*arm_addsi3':                                            # add rd, rd, rm (either operand)
        a = re.match(r'\(plus:\w+ ' + reg, s); b = re.match(reg, o)
        return (2 if d and a and b and (d.group(2) in (a.group(1), b.group(1)) or max(int(d.group(2) or 99), int(a.group(1)), int(b.group(1))) < 8) else 4) + ce
    if name == '*thumb2_movcond': return 8
    if name == '*movsi_compare0': return 2 if all(int(x) < 8 for x in re.findall(reg, text)) else 4
    return 4 + ce

_NOLEN5 = {'force_register_use', 'prologue_use', 'blockage', 'stack_tie'}
_LEN5 = {'*arm_return': 12, '*cond_return': 12, '*cond_return_inverted': 12, '*arm_movdi': 8, '*movdf_soft_insn': 8}       # (lengths the machine description writes out)
_JUMP2 = {'*arm_jump', 'arm_cond_branch', '*arm_cond_branch', '*thumb2_jump', '*thumb2_cbz', '*thumb2_cbnz'}
_MOV5 = {'*thumb2_movsi_vfp', '*thumb2_movsi_insn', '*thumb2_movhi_insn', '*arm_movqi_insn', '*thumb2_movqi_insn'}

def load5(dump, sym):
    """The graph of one function of a dump of GCC 4.7+ as the pass found it: g.freq (the frequencies the traces were built
    with: the `Trace N (round R): bb [freq]` lines), g.succ {bb: [[destination, probability, flags], ...]} in the order of the
    compiler's edge lists (-1: the exit), g.predsrc {bb: [source, ...]} likewise, g.ins {bb: [[kind, uid, text], ...]}, g.labels,
    g.final. The blocks are those of the dump_flow_info listing behind the first `Reordered sequence:` (numbered in the final
    order: block k + 2 of the listing is the k-th of `Final order:`)."""
    c = _text5(dump); a_, z_, head = c['idx'][sym]; L = c['t'][a_:z_].split('\n'); g = G(); g.lines = L; g.gcc = 5; g.head = head
    g.once = '(executed once)' in head; g.unlikely = '(unlikely executed)' in head; g.hotfn = head.rstrip().endswith('(hot)')
    a = next(i for i, l in enumerate(L) if l.startswith('STC - round 1')); z = next(i for i, l in enumerate(L) if l.startswith('Final order:'))
    r1 = next(i for i in range(z, len(L)) if L[i].startswith('Reordered sequence:'))
    r2 = next((i for i in range(r1 + 1, len(L)) if L[i].startswith('Reordered sequence:')), len(L))
    g.log = [l for l in L[a:r1] if re.match(r'STC|Getting|Basic block \d+ was|  Possible|Changing key|Rotating|Selecting|Duplicated|Block \d+ |Connection', l)]
    g.pre = L[:a]; fo = [int(x) for x in L[z + 1].split()]; g.final = fo; new = {k + 2: b for k, b in enumerate(fo)}; g.map = new
    blocks = {}; cur = None; mode = None; last = None
    for l in L[r1:r2]:
        m = _BLK5.match(l)
        if m:
            cur = dict(n=int(m.group(1)), freq=int(m.group(2)), succ=[], pred=[], ins=[], labels=[]); blocks[cur['n']] = cur; mode = None; last = None; continue
        if cur is None: continue
        if l.startswith(' pred:'): mode = 'p'; l = l[6:]
        elif l.startswith(' succ:'): mode = 's'; l = l[6:]
        elif mode and not l.startswith('             '): mode = None
        if mode:
            m = _EDGE5.match(l)
            if m: cur['pred' if mode == 'p' else 'succ'].append((m.group(1), round(float(m.group(2) or 0) * 100), set(_FL5.get(x, x.lower()) for x in (m.group(3) or '').split(',') if x)))
            continue
        m = _INSN5.match(l)
        if m:
            last = None
            if m.group(1) == 'code_label': cur['labels'].append(int(m.group(2)))
            elif m.group(1) in ('insn', 'call_insn', 'jump_insn'): last = [m.group(1), int(m.group(2)), l]; cur['ins'].append(last)
        elif last is not None and (l.startswith('    ') or l.startswith(' -> ')): last[2] += '\n' + l
    if not blocks: raise DumpError('%s %s: the dump has no block listing behind `Reordered sequence:` - a dump of GCC 4.7 or later must be made with %s (the blocks, and the probabilities and flags of their edges)' % (os.path.basename(dump), sym, DUMP5))
    if not any(e[1] or e[2] for b in blocks.values() for e in b['succ']): raise DumpError('%s %s: the block listing has no edge probabilities and flags - make the dump with %s' % (os.path.basename(dump), sym, DUMP5))
    body = sorted(n for n in blocks if n >= 2)
    if body != sorted(new): raise DumpError('%s %s: the block listing (%d blocks) is not the one of `Final order:` (%d)' % (os.path.basename(dump), sym, len(body), len(new)))
    tf = {}
    for l in L[a:z]:
        if l.startswith('Trace ') and '):' in l:
            for b, f in re.findall(r'(\d+) \[(-?\d+)\]', l.split('):', 1)[1]): tf[int(b)] = int(f)
    old = lambda n: -1 if n in ('EXIT', '1') else 0 if n in ('ENTRY', '0') else new[int(n)]
    g.freq = {}; g.succ = {}; g.predsrc = {}; g.ins = {}; g.labels = {}; g.after = {}
    for n in body:
        b = blocks[n]; ob = new[n]; g.after[ob] = b['freq']; g.freq[ob] = tf.get(ob, b['freq'])
        g.succ[ob] = [[old(d), p, fl | ({'complex'} if fl & _COMPLEX5 else set())] for d, p, fl in b['succ']]
        g.predsrc[ob] = [old(s) for s, p, fl in b['pred']]; g.ins[ob] = b['ins']
        for q in b['labels']: g.labels[q] = ob
    g.entryfreq = blocks[0]['freq'] if 0 in blocks else None
    es = [old(d) for d, p, fl in blocks[0]['succ']] if 0 in blocks else []
    g.entry = es[0] if es else fo[0]
    g.exact = set(); g.intrace = set(tf)
    return g

def exact5(g):
    """The exact probabilities of two-way branches: the REG_BR_PROB note of the jump (the dump prints per cent with one decimal)."""
    for b, es in g.succ.items():
        ins = g.ins.get(b) or []
        if len(es) != 2 or not ins or ins[-1][0] != 'jump_insn': continue
        t = ins[-1][2]; mp = re.search(r'REG_BR_PROB (?:\(const_int )?(\d+)', t); ml = re.search(r'\(label_ref(?::\w+)? (\d+)\)', t)
        if not mp or not ml or g.labels.get(int(ml.group(1))) is None: continue
        tb = g.labels[int(ml.group(1))]; tk = [e for e in es if e[0] == tb]; ot = [e for e in es if e[0] != tb]; p = int(mp.group(1))
        if len(tk) != 1 or len(ot) != 1: continue
        if abs(tk[0][1] - p) > 6 or abs(ot[0][1] - (10000 - p)) > 6: g.badexact = getattr(g, 'badexact', []) + [(b, tb, p, tk[0][1])]; continue
        tk[0][1] = p; ot[0][1] = 10000 - p; g.exact.add(b)

def setup5(dump, sym):
    """load5 + what the pass reads besides the graph: the blocks that end in a call, the blocks that cannot be copied at all
    (a jump table at their end), the sizes of the blocks (the log's where it names one, else an estimate), which block stood
    behind which before the pass (the tie-break of better_edge_p), whether the code is Thumb (for the size estimate), the
    length a jump counts with (g.ujl). The graph is the one BEFORE the pass: the copies the pass made are folded back."""
    g = load5(dump, sym)
    if EXACT: exact5(g)
    g.dupins = {int(y): int(x) for x, y in re.findall(r'Duplicated bb (\d+) \(created bb (\d+)\)', '\n'.join(g.log))}
    def root(b):
        while b in g.dupins: b = g.dupins[b]
        return b
    # the graph before the pass: every copy the pass made is folded back into its block - the edge that was redirected to the
    # copy leads to the block again, the copy and its own edges go; a copy made while the traces were found (the header of a
    # loop) stands in the `Trace` lines with the frequency it took from the block: the block gets it back
    g.early_copy = any(m in g.intrace for m in g.dupins); moved_ = {}
    for m in sorted(g.dupins):
        if m in g.intrace and root(m) in g.freq: g.freq[root(m)] += g.freq.get(m, 0)
    for b, es in g.succ.items():
        for e in es:
            if e[0] in g.dupins:
                if b not in g.dupins: moved_.setdefault(root(e[0]), []).append(b)
                e[0] = root(e[0])
    for m in g.dupins:
        for q in (g.succ, g.freq, g.predsrc): q.pop(m, None)
        for q in [k for k, v in g.labels.items() if v == m]: del g.labels[q]
    for b in g.predsrc: g.predsrc[b] = [s for s in g.predsrc[b] if s not in g.dupins] + moved_.get(b, [])
    g.final = [root(b) for b in g.final]; ins = dict(g.ins)
    prep(g); keep = dict(g.freq)
    for b in g.pred:                                                     # the predecessors in the order of the compiler's list; an edge that was redirected to a copy: behind them
        o = {s: i for i, s in enumerate(g.predsrc.get(b, []))}; g.pred[b].sort(key=lambda e: o.get(e[3], len(o)))
    calib(g); g.freq = keep
    t = '\n'.join(g.lines); g.thumb = bool(re.search(r'\{\*?thumb[12]?_', t)) or bool(re.search(r'\{\*?thumb[12]?_', _text5(dump)['t'][:4000000]))
    # the length of a jump the pass measures block sizes against: the LEAST length the machine description can give a jump -
    # 2 bytes for the ARM port of GCC 4.7+ in Thumb and in ARM code alike (the length of `b` is written as `2 where Thumb-2 and
    # near, else 4`, and the least length takes the smaller arm of a condition on the distance), as the logs show: a block of
    # one ARM insn (`size = 4`) is refused while the traces are found
    g.ujl = 2
    real = lambda b: ins.get(b, [])
    g.calls = {b for b in g.succ if real(b) and real(b)[-1][0] == 'call_insn'}
    g.condjump = {b for b in g.succ if real(b) and real(b)[-1][0] == 'jump_insn' and '(if_then_else' in real(b)[-1][2] and '(label_ref' in real(b)[-1][2]}
    g.nodupb = {b for b in g.succ if real(b) and (real(b)[-1][0] == 'jump_insn' and re.search(r'casesi|tablejump|addr_diff_vec|addr_vec', real(b)[-1][2]) or any('UNSPEC_PIC_BASE' in i[2] or '{tlscall}' in i[2] for i in real(b)))}
    g.size = {int(b): int(s) for b, s in re.findall(r"^Block (\d+) can't be copied because its size = (\d+)\.", '\n'.join(g.log), re.M)}
    g.est = {b: sum(_len5(i[0], i[2], g.thumb) for i in real(b)) for b in g.succ}
    for b in set(g.dupins.values()):                                     # (a block the pass did copy was small enough for it, whatever the estimate says)
        if b in g.est and b not in g.size: g.est[b] = min(g.est[b], 8 * g.ujl)
    g.cnt = {b: len(real(b)) for b in g.succ}
    red = set()
    for l in g.pre:
        m = re.match(r'Redirecting fallthru edge (\d+)->(\d+) to (\d+)', l)
        if m: red.add((int(m.group(1)), int(m.group(3))))
    ids = sorted(g.succ); nxt = {a: b for a, b in zip(ids, ids[1:])}
    g.adj = {(b, e[0]) for b, es in g.succ.items() for e in es if 'fallthru' in e[2] and ((b, e[0]) not in red or nxt.get(b) == e[0])}
    g.first = g.entry; g.prev = {b: a for a, b in zip(ids, ids[1:])}
    cr = sorted(g.dupins); g.nextbb = cr[0] if cr else (max(max(g.succ), max(g.map.values())) + 1)
    g.copy = set(); g.dupset = set(g.dupins.values()); g.fth = g.freq.get(g.entry, 10000) // 10
    return g

def sim5(g, freq=None, eover=None, log=None, prob=None):
    """The pass of GCC 4.9 / 5 (bb-reorder.c: find_traces, find_traces_1_round, rotate_loop, copy_bb_p, connect_traces - the
    code for speed and the one for size of a function that is `unlikely executed`) on graph g, with other block frequencies
    (freq) and edge frequencies (eover) -> the final order (a copy of a block stands as the block it is a copy of).
    What differs from the pass of GCC 4.6 the simulator above follows: the size of a block decides whether it is copied (its
    least length in bytes against the least length of a jump - 2, in ARM and in Thumb code - or 8 times that where the code may
    grow and the block is hot), not an insn count; `hot` is measured against the frequency of the entry block (a block below 1/1000 of
    it is not, and in a function that is executed once a block below 2/3 of it); a copy takes its edge away from the block
    (frequency and predecessor count: a block with one predecessor left is not copied again); the header of a loop with
    few iterations is copied to the end of its trace and the one of a rotated loop behind the block in front of it; a
    function optimised for size keeps the original order (key = block index, one round)."""
    F = dict(g.freq); F.update(freq or {}); base = g.freq; log = [] if log is None else log
    emap = {}; succ = {}
    for b, es in g.succ.items():
        succ[b] = []
        for e in es:
            n = list(e); emap[id(e)] = n; succ[b].append(n)
            if prob and (b, e[0]) in prob: n[1] = prob[(b, e[0])]; n[4] = None          # another probability: the edge frequency follows it
    pred = {b: [emap[id(e)] for e in es] for b, es in g.pred.items()}
    for_size = g.unlikely; entry = g.entry; og = {}; nextbb = [g.nextbb]
    ent = g.entryfreq if g.entryfreq is not None and F[entry] == base.get(entry) else F[entry]       # the frequency of the entry block (ENTRY): with another frequency for the first block it is that one
    nocf = getattr(g, 'nocf', ()); nodup = getattr(g, 'nodup', ())
    def ef(e):
        if eover and (e[3], e[0]) in eover: return eover[(e[3], e[0])]
        s = e[3]
        if e[4] is None or F[s] != base.get(s): return (F[s] * e[1] + 5000) // 10000
        return e[4]
    def hot(f):                                                              # maybe_hot_frequency_p (the profile is a guessed one)
        if g.unlikely: return False
        if g.hotfn: return True
        if g.once and f < ent * 2 // 3: return False
        return f >= ent // 1000
    npred = lambda b: len(pred[b]) + (1 if b == entry else 0)
    cx = lambda e: 'can_fallthru' in e[2] and 'complex' not in e[2]
    def size(b):
        o = og.get(b, b); return g.size[o] if o in g.size else g.est.get(o, 99)
    def copyp(b, grow):                                                      # copy_bb_p
        if not F[b] or npred(b) < 2 or og.get(b, b) in g.nodupb or len(succ[b]) > 8: return False
        s = size(b)
        if s <= g.ujl * (8 if grow and not for_size and hot(F[b]) else 1): return True
        log.append("Block %d can't be copied because its size = %d." % (b, s)); return False
    vis = {}; start_of = {}; end_of = {}; heapof = {}; traces = []
    def copy_bb(old, e, t):                                                  # duplicate_block + copy_bb: edge e goes to the copy
        n = nextbb[0]; nextbb[0] += 1; og[n] = og.get(old, old); f = ef(e)
        ps = pred[old]; i = next(k for k, x in enumerate(ps) if x is e); ps[i] = ps[-1]; ps.pop()          # (unordered_remove)
        e[4] = f; F[n] = f; F[old] = max(0, F[old] - f); e[0] = n; pred[n] = [e]; succ[n] = []
        for s in succ[old]:
            ne = [s[0], s[1], set(s[2]), n, None]; succ[n].append(ne)
            if s[0] >= 0: pred[s[0]].append(ne)
        vis[n] = t; log.append('Duplicated bb %d (created bb %d)' % (old, n)); return n
    def key(b):                                                              # bb_to_key
        if for_size: return b
        p = 0
        for e in pred[b]:
            if e[3] in end_of or 'dfs_back' in e[2]:
                f = ef(e)
                if f > p: p = f
        return -(1000000 + 100 * p + F[b]) if p else -F[b]
    def better(b, e, pr, fq, bp, bf, cur):                                   # better_edge_p
        if for_size: return cur is None or cur[0] > e[0]
        if cur is None: return True
        dp = bp // 10; df = bf // 10
        if pr > bp + dp: return True
        if pr < bp - dp: return False
        if fq < bf - df: return True
        if fq > bf + df: return False
        return (b, e[0]) in g.adj
    def rekey(d):
        h, x = heapof[d]; k = key(d)
        if x.key != k: log.append('Changing key for bb %d from %d to %d.' % (d, x.key, k)); heapof[d] = [h, h.replace(x, k)]
    def rotate(back, tr, t):                                                 # rotate_loop -> the block the trace ends in
        blocks = tr['blocks']; i0 = blocks.index(back[0]); loop = blocks[i0:]; bb = be = None; bq = -1; pref = False
        for c in loop:
            for e in succ[c]:
                d = e[0]
                if d < 0 or vis.get(d) == t or not cx(e): continue
                cp = d not in vis or d in start_of
                if pref:
                    if cp and ef(e) > bq: bq = ef(e); be = e; bb = c
                elif cp: pref = True; bq = ef(e); be = e; bb = c
                elif be is None or ef(e) > bq: bq = ef(e); be = e; bb = c
        if bb is None: return back[3]
        j = loop.index(bb); blocks[i0:] = loop[j + 1:] + loop[:j + 1]
        if i0 > 0:
            pv = blocks[i0 - 1]
            if len(succ[pv]) == 1:
                hd = succ[pv][0][0]
                if hd >= 0 and og.get(hd, hd) in g.condjump and copyp(hd, False): blocks.insert(i0, copy_bb(hd, succ[pv][0], t))
        return bb
    heap = H(); heapof[entry] = [heap, heap.insert(key(entry), entry)]; mx = F[entry]
    for r in range(4):
        log.append('STC - round %d' % (r + 1)); new = H(); bt = 10 * BT[r]; et = mx * ET[r] // 1000
        push = lambda b: not for_size and r < 3 and F[b] < et                # push_to_next_round_p
        while heap.n:
            b = heap.extract().data; heapof.pop(b); log.append('Getting bb %d' % b)
            if push(b):
                k = key(b); heapof[b] = [new, new.insert(k, b)]; log.append('  Possible start point of next round: %d (key: %d)' % (b, k)); continue
            t = len(traces); tr = dict(round=r, blocks=[b], length=0); traces.append(tr)
            while True:
                vis[b] = t
                if b in heapof: h, x = heapof.pop(b); h.delete(x)
                tr['length'] += 1; log.append('Basic block %d was visited in trace %d' % (b, t))
                call = og.get(b, b) in g.calls; best = None; bp = bf = 0
                for e in succ[b]:
                    d = e[0]
                    if d < 0 or d in vis and vis[d] != t: continue
                    if call:
                        if 'can_fallthru' in e[2]: best = e; bp = e[1]; bf = F[d]
                        continue
                    if not cx(e) or (not for_size and (e[1] < bt or ef(e) < et)): continue
                    if better(b, e, e[1], F[d], bp, bf, best): best = e; bp = e[1]; bf = F[d]
                if best is not None and npred(best[0]) >= 2 and copyp(best[0], False): best = None
                if best is not None and for_size and (len(succ[best[0]]) > 1 or npred(best[0]) > 1): best = None
                for e in succ[b]:
                    d = e[0]
                    if e is best or d < 0 or d in vis: continue
                    if d in heapof: rekey(d)
                    else:
                        k = key(d); w = heap
                        if (not cx(e) or e[1] < bt or ef(e) < et) and push(d): w = new
                        heapof[d] = [w, w.insert(k, d)]; log.append('  Possible start of %s round: %d (key: %d)' % ('this' if w is heap else 'next', d, k))
                if best is None: break
                d = best[0]
                if vis.get(d) == t:                                          # a loop is closed
                    if d != b:
                        if ef(best) > 4 * F[d] // 5:
                            if d != g.first: log.append('Rotating loop %d - %d' % (d, b)); b = rotate(best, tr, t)
                        elif len(succ[b]) == 1 and copyp(d, not for_size and hot(ef(best))):
                            b = copy_bb(d, best, t); tr['blocks'].append(b); tr['length'] += 1
                    break
                for e in succ[b]:                                            # A -> B -> C with B only between them: A B C
                    x = e[0]
                    if e is not best and cx(e) and x >= 0 and x not in vis and npred(x) == 1 and len(succ[x]) == 1 and cx(succ[x][0]) and succ[x][0][0] == d and (for_size or 2 * F[x] >= ef(best)):
                        best = e; log.append('Selecting BB %d' % x); break
                b = best[0]; tr['blocks'].append(b)
            start_of[tr['blocks'][0]] = t; end_of[b] = t
            for e in succ[b]:
                if e[0] >= 0 and e[0] not in vis and e[0] in heapof: rekey(e[0])
        heap = new
    # connect_traces
    n = len(traces); con = [False] * n; out = []; fth = mx * 100 // 1000; first = lambda t: traces[t]['blocks'][0]; last = lambda t: traces[t]['blocks'][-1]
    ln = lambda t: traces[t]['length']; ok = lambda e: cx(e) and (og.get(e[3], e[3]), og.get(e[0], e[0])) not in nocf
    def cbetter(e, src, bl, cur):                                            # connect_better_edge_p
        if cur is None: return True
        if for_size: return (cur[3] > e[3]) if src else (cur[0] > e[0])
        if e[1] != cur[1]: return e[1] > cur[1]
        return ln(end_of[e[3]] if src else start_of[e[0]]) > bl
    for i in range(n):
        if con[i]: continue
        t = i; con[t] = True; t2 = t; pre = []
        while t2 > 0:
            best = None; bl = 0
            for e in pred[first(t2)]:
                if ok(e) and e[3] in end_of and not con[end_of[e[3]]] and cbetter(e, True, bl, best): best = e; bl = ln(end_of[e[3]])
            if best is None: break
            t2 = end_of[best[3]]; con[t2] = True; pre.insert(0, t2); log.append('Connection: %d %d' % (best[3], best[0]))
        out += pre + [t]; lt = t
        while True:
            best = None; bl = 0
            for e in succ[last(t)]:
                d = e[0]
                if d >= 0 and ok(e) and d in start_of and not con[start_of[d]] and cbetter(e, False, bl, best): best = e; bl = ln(start_of[d])
            if for_size:
                if best is None: break
                d = best[0]
                if d > last(t) + 1 and len(pred[d]) + (1 if d == entry else 0) - sum(1 for e in pred[d] if 'dfs_back' in e[2]) != 1: break
                if lt != start_of[d] - 1: break
                log.append('Connection: %d %d' % (best[3], d)); t = start_of[d]; out.append(t); con[t] = True; lt = t; continue
            if best is not None:
                log.append('Connection: %d %d' % (best[3], best[0])); t = start_of[best[0]]; out.append(t); con[t] = True; lt = t; continue
            nxt = None; tc = False                                           # connect by a copy of one block
            for e in succ[last(t)]:
                d = e[0]
                if d < 0 or not ok(e) or not (best is None or e[1] > best[1]): continue
                if d in start_of and ln(start_of[d]) == 1: best = e; tc = True; continue
                b2 = None; b2l = 0
                for e2 in succ[d]:
                    d2 = e2[0]
                    if d2 < 0 or (cx(e2) and d2 in start_of and not con[start_of[d2]] and ef(e2) >= fth and (b2 is None or e2[1] > b2[1] or (e2[1] == b2[1] and ln(start_of[d2]) > b2l))):
                        best = e; b2 = e2; b2l = ln(start_of[d2]) if d2 >= 0 else 1 << 31; nxt = d2; tc = True
            if not (tc and og.get(last(t), last(t)) not in nodup and copyp(best[0], not for_size and hot(ef(best)) and ef(best) >= fth)): break
            log.append('Connection: %d %d %s' % (best[3], best[0], '' if nxt is None else 'exit' if nxt < 0 else nxt))
            traces[t]['blocks'].append(copy_bb(best[0], best, t))
            if nxt is None or nxt < 0: break
            t = start_of[nxt]; out.append(t); con[t] = True; lt = t
    seq = [b for t in out for b in traces[t]['blocks']]; fo = [og.get(b, b) for b in seq]
    g.sim_traces = traces; g.sim_log = log; g.sim_copies = {i for i, b in enumerate(seq) if b in og}
    return fo

def learn5(g, rounds=80):
    """The exceptions of connect_traces the real order of the dump shows (as learn does for a dump of GCC 4.6): an edge the
    pass did not take as a connection (g.nocf), a trace end behind which it made no copy (g.nodup). -> the base order comes out."""
    g.nocf = set(); g.nodup = set()
    for it in range(rounds):
        fo = sim5(g)
        if fo == g.final: return True
        k = next((i for i, (a, b) in enumerate(zip(fo, g.final)) if a != b), None)
        if k is None or k == 0: return False
        a, d = fo[k - 1], fo[k]
        if k in g.sim_copies:
            if a in g.nodup: return False
            g.nodup.add(a)
        elif any(e[0] == d for e in g.succ.get(a, [])) and (a, d) not in g.nocf: g.nocf.add((a, d))
        else: return False
    return sim5(g) == g.final

def logdiff(g, n=3):
    """Where the log of the simulated pass leaves the log of the dump (GCC 4.7+): None, or (line number, [real lines], [simulated lines])."""
    real = [l.rstrip() for l in g.log]; log = []; sim5(dict_nocf(g), log=log); s = [l.rstrip() for l in log]
    k = next((i for i, (a, b) in enumerate(zip(real, s)) if a != b), None)
    if k is None: return None if len(real) == len(s) else (min(len(real), len(s)), real[len(s):len(s) + n], s[len(real):len(real) + n])
    return (k, real[k:k + n], s[k:k + n])

def dict_nocf(g):
    """g without the learned exceptions (a shallow copy)."""
    h = G(); h.__dict__.update(g.__dict__); h.nocf = set(); h.nodup = set(); return h

# ---------------------------------------------------------------- the interface
_HEAD = re.compile(r'^;; Function .*\((\S+?)\)(?: \((?:executed once|unlikely executed|hot)\))*\s*$', re.M)      # (the profile note of the function may follow its symbol)

def functions(dump):
    """The symbols of the functions of a bbro dump (GCC 4.6: `;; Function name (symbol)`, GCC 4.7 and later:
    `;; Function name (symbol, funcdef_no=..., ...)`), in the order of the dump."""
    if is5(dump): return [m.group(1) for m in _HEAD5.finditer(_text5(dump)['t'])]
    with open(dump, errors='replace') as f: t = f.read()
    return _HEAD.findall(t)

def _check(dump, sym):
    """-> 5 for a function of a dump of GCC 4.7 or later, 46 for one of GCC 4.6; DumpError when the dump has no such function."""
    if is5(dump, sym): return 5
    with open(dump, errors='replace') as f: t = f.read()
    if '(%s)' % sym not in t:
        fs = functions(dump)
        raise DumpError('%s: no function %s in the dump (its functions: %s%s)' % (dump, sym, ', '.join(fs[:8]), ' ...' if len(fs) > 8 else ''))
    return 46

def learn(g, rounds=80):
    """The exceptions of connect_traces that the real final order of the dump shows, learned by running the simulator against
    it: an edge the pass did not take as a fall-through (g.nocf), a trace end behind which it did not duplicate (g.nodup).
    -> True when the simulated order is then the real one."""
    g.nocf = set(); g.nodup = set()
    log, tr, F, ef = sim(g); g.tr = tr; g.simlog = log
    for it in range(rounds):
        fo, cn = connect(g, tr)
        if fo == g.final: return True
        k = next((i for i, (a, b) in enumerate(zip(fo, g.final)) if a != b), None)
        if k is None or k == 0: return False
        a, d = fo[k - 1], fo[k]
        if d in g.dupset and g.final[k] != d and a not in g.nodup: g.nodup.add(a)
        elif any(e[0] == d for e in g.succ.get(a, [])) and (a, d) not in g.nocf: g.nocf.add((a, d))
        else: return False
    return connect(g, tr)[0] == g.final

def graph(dump, sym, exact=True, learned=True):
    """The graph of one function of a dump -> g (g.final = the real final order, g.freq = {bb: frequency}, g.succ = the edges).
    learned: with the connect exceptions of this dump (learn; g.learned = did the base order come out). Blocks with more than
    eight successors are not copied (copy_bb_p)."""
    global EXACT
    v = _check(dump, sym); keep = EXACT; EXACT = bool(exact)
    try:
        try: g = setup5(dump, sym) if v == 5 else setup(dump, sym)
        except (StopIteration, ValueError, KeyError, IndexError) as e:
            raise DumpError('%s %s: the dump of the function cannot be read (%s: %s) - a function with one block has no trace log%s' % (os.path.basename(dump), sym, type(e).__name__, str(e)[:80], '; a dump of GCC 4.7 or later must be made with %s' % DUMP5 if v == 5 else ''))
    finally: EXACT = keep
    g.gcc = v; g.nocf = set(); g.nodup = set(); g.learned = None
    if v == 5:
        if learned: g.learned = learn5(g)
        return g
    g.copy = set(b for b in g.copy if len(g.succ.get(b, [])) <= 8); g.entry = getattr(g, 'entry', None) or g.first      # (the block the flow enters at - flow)
    if learned: g.learned = learn(g)
    return g

def order(g, freq=None, eover=None, prob=None):
    """The final block order the pass gives graph g; freq = {bb: frequency} in place of the dump's, eover = {(source, destination):
    edge frequency}, prob = {(source, destination): probability of the edge in 1/10000}."""
    if getattr(g, 'gcc', 46) == 5: return sim5(g, freq=freq, eover=eover, prob=prob)
    if prob: g = _reprob(g, prob)
    log, tr, F, ef = sim(g, freq=freq, eover=eover)
    return connect(g, tr, F, ef)[0]

def flow(g, prob, sweeps=20000):
    """The block frequencies other edge probabilities would give: prob = {(source, destination): probability
    in 1/10000} - the other edges of a source block share what is left in the proportion they had. The flow through the graph
    (one unit entering, every block passing its inflow on along its edges) is solved for the probabilities of the dump and for
    the new ones; each block's frequency of the dump is scaled by the ratio of the two, and all of them so that the hottest
    block keeps the frequency the hottest had (the compiler scales to it). -> ({bb: frequency} of the blocks whose frequency
    changes, {(source, destination): probability} with the shares of the other edges filled in).
    An estimate: the compiler computes the frequencies once, early, and every later pass only adjusts them."""
    P = {}
    for b, es in g.succ.items():
        giv = {e[0]: prob[(b, e[0])] for e in es if (b, e[0]) in prob}
        if not giv: continue
        rest = max(0, 10000 - sum(giv.values())); oth = [e for e in es if e[0] not in giv]; tot = sum(e[1] for e in oth)
        for e in es: P[(b, e[0])] = giv[e[0]] if e[0] in giv else (rest * e[1] // tot if tot else rest // max(1, len(oth)))
    def solve(pr):
        x = dict.fromkeys(g.succ, 0.0); order_ = [b for b in g.final if b in g.succ]
        order_ = list(dict.fromkeys(order_ + list(g.succ)))
        for it in range(sweeps):
            d = 0.0
            for b in order_:
                v = (1.0 if b == g.entry else 0.0) + sum(x[e[3]] * pr.get((e[3], b), e[1]) / 10000.0 for e in g.pred[b])
                d = max(d, abs(v - x[b])); x[b] = v
            if d < 1e-12: break
        return x
    s0 = solve({}); s1 = solve(P); raw = {b: (g.freq[b] * s1[b] / s0[b] if s0[b] > 0 else g.freq[b]) for b in g.succ}
    k = max(g.freq.values()) / max(raw.values()) if max(raw.values()) > 0 else 1.0
    fr = {b: int(round(v * k)) for b, v in raw.items()}
    return {b: f for b, f in fr.items() if f != g.freq[b]}, P

def _iso(g, gv):
    """{block of gv: block of g} when the two graphs have the same shape - the blocks paired from the entry along the successor
    lists in their order (a source edit that leaves the control flow alone may still renumber the blocks) - else None."""
    if len(g.succ) != len(gv.succ): return None
    ge, ve = getattr(g, 'entry', None) or g.first, getattr(gv, 'entry', None) or gv.first
    m = {ve: ge}; back = {ge: ve}; todo = [(ge, ve)]
    while todo:
        b, v = todo.pop(); sb, sv = g.succ[b], gv.succ[v]
        if len(sb) != len(sv): return None
        for eb, ev in zip(sb, sv):
            if (eb[0] < 0) != (ev[0] < 0): return None
            if eb[0] < 0: continue
            if ev[0] in m:
                if m[ev[0]] != eb[0]: return None
            elif eb[0] in back: return None
            else: m[ev[0]] = eb[0]; back[eb[0]] = ev[0]; todo.append((eb[0], ev[0]))
    return m if len(m) == len(g.succ) else None

def _renumber(gv, m):
    """gv with its blocks named as m says (what against compares: frequencies, edges, sizes, the final order)."""
    h = G(); h.__dict__.update(gv.__dict__); f = lambda b: b if b < 0 else m[b]
    h.freq = {f(b): x for b, x in gv.freq.items() if b in m}; h.final = [f(b) for b in gv.final]
    for k in ('est', 'cnt'):
        if hasattr(gv, k): setattr(h, k, {f(b): x for b, x in getattr(gv, k).items() if b in m})
    h.succ = {f(b): [[f(e[0])] + list(e[1:3]) + [f(e[3])] + list(e[4:]) for e in es] for b, es in gv.succ.items()}
    if hasattr(gv, 'entry'): h.entry = f(gv.entry)
    return h

def moved(a, b):
    """Places at which two orders differ, and the first of them (-1: none)."""
    n = sum(1 for x, y in zip(a, b) if x != y) + abs(len(a) - len(b))
    return n, next((i for i, (x, y) in enumerate(zip(a, b)) if x != y), -1 if len(a) == len(b) else min(len(a), len(b)))

def replay(dump, sym, exact=True):
    """Does the simulator, by itself, give the order the compiler wrote into the dump? -> dict(func, blocks, same, at, real, sim)."""
    g = graph(dump, sym, exact, learned=False); fo = order(g); n, k = moved(fo, g.final)
    return dict(func=sym, blocks=len(g.final), same=fo == g.final, places=n, at=k, real=g.final, sim=fo)

def against(base, variant, sym, exact=True):
    """The check against a real compile: the graph of the base dump with the block frequencies of the variant dump (the blocks
    whose frequency is another one) -> dict(func, blocks, comparable (the two dumps have the same blocks), same_cfg (and the same
    successors), changed = {bb: [base frequency, variant frequency]}, real_moved (places at which the variant's real order
    differs from the base's), right (the simulated order is the variant's real order), places / at (where it is not),
    learned (the base order is reproduced), sim, real)."""
    g = graph(base, sym, exact); gv = graph(variant, sym, exact, learned=False); v5 = g.gcc == 5 and gv.gcc == 5
    if g.gcc != gv.gcc: raise DumpError('%s and %s are dumps of different compilers (GCC 4.6 / GCC 4.7 or later)' % (os.path.basename(base), os.path.basename(variant)))
    out = dict(func=sym, blocks=len(g.final), learned=bool(g.learned), comparable=set(g.succ) == set(gv.succ))
    try: out['own'] = order(gv) == gv.final                             # (does the simulator, by itself, give the variant's order from the variant's own dump?)
    except Exception: out['own'] = None
    same = lambda: all(sorted(e[0] for e in g.succ[b]) == sorted(e[0] for e in gv.succ[b]) for b in g.succ)
    if not (out['comparable'] and same()):                               # the same control flow under other block numbers?
        m = _iso(g, gv)
        if m: gv = _renumber(gv, m); out['comparable'] = True; out['renumbered'] = sum(1 for a, b in m.items() if a != b)
    if not out['comparable']:
        ob, ov = sorted(set(g.succ) - set(gv.succ)), sorted(set(gv.succ) - set(g.succ))
        return dict(out, same_cfg=False, why='the variant has other blocks than the base (%d / %d%s) and the two graphs do not have the same shape: the edit changed the control flow, not only frequencies' % (
            len(gv.succ), len(g.succ), '; only in the base: %s, only in the variant: %s' % (' '.join(map(str, ob[:6])) or '-', ' '.join(map(str, ov[:6])) or '-') if len(gv.succ) == len(g.succ) else ''))
    out['same_cfg'] = same()
    fr = {b: gv.freq[b] for b in g.succ if b in gv.freq and gv.freq[b] != g.freq[b]}; pr = None
    if out['same_cfg']:                                                  # the probabilities of the variant's edges go into the base graph too (a frequency that changes mostly comes from one)
        pv = {(b, e[0]): e for b, es in gv.succ.items() for e in es}; pr = {}; fl = set()
        for b, es in g.succ.items():
            for e in es:
                x = pv[(b, e[0])]
                if x[1] != e[1]: pr[(b, e[0])] = x[1]
                if x[2] != e[2]: fl.add(b)
        sz = (lambda q: q.est) if v5 else (lambda q: q.cnt)
        out.update(probs=len(pr), other_flags=len(fl), other_code=sum(1 for b in g.succ if sz(g).get(b) != sz(gv).get(b)))
    fo = order(g, freq=fr, prob=pr) if pr else order(g, freq=fr); n, k = moved(fo, gv.final)
    out['paired'] = None if v5 else (rtlmap(g) is not None and rtlmap(gv) is not None)       # (GCC 4.6: are the blocks of the RTL listings paired as the dumps name them?)
    warn = []
    if fo != gv.final:                                                   # a miss: what the prediction stands on, said
        if out['paired'] is False: warn.append('a dump has no second `Reordered sequence:` that fits its RTL listing - block sizes and exact probabilities are paired by order')
        if not out['same_cfg']: warn.append('the successors of some blocks differ: only the frequencies were put in, not the probabilities')
        if out['own']: warn.append('the variant\'s own dump is replayed, so the miss lies in what the base graph keeps (sizes, calls, the exceptions learned from the base order)')
        elif out['own'] is False: warn.append('the variant\'s own dump is not replayed either: its order is outside what the simulator models')
    return dict(out, changed={b: [g.freq[b], fr[b]] for b in sorted(fr)}, real_moved=moved(g.final, gv.final)[0], right=fo == gv.final, places=n, at=k, sim=fo, real=gv.final, warn=warn)

def what_if(dump, sym, freq=None, exact=True, prob=None, flowed=True):
    """The order with other block frequencies -> dict(func, blocks, learned, freq = {bb: [dump, asked]}, places (at which the order
    differs from the dump's), at, order, base, unknown = [blocks the function does not have]). freq = {bb: frequency | ('x', factor)}.
    prob = {(source, destination): probability in 1/10000} - the other edges of the source block share the rest (GCC 4.6 dumps
    as well: there the frequency of an edge is that of its source block x its probability, so a branch whose probability a
    source change moves - the condition of a loop the pass rotates - can be asked without changing a block frequency);
    flowed: the block frequencies that follow from the new probabilities (flow) are put in too, below the ones asked for
    -> also prob = {'source-destination': [dump, asked]}, flow = {bb: [dump, estimated]}, bad_edges = [edges the function does not have]."""
    g = graph(dump, sym, exact); freq = freq or {}; unknown = sorted(b for b in freq if b not in g.succ)
    fr = {b: (int(round(g.freq[b] * f[1])) if isinstance(f, tuple) else f) for b, f in freq.items() if b in g.succ}; out = {}; P = None
    if prob:                                                              # (GCC 4.6 graphs too: the edge takes the new probability - _reprob -, the block frequencies the flow gives)
        have = {(b, e[0]): e[1] for b, es in g.succ.items() for e in es}; bad = sorted(k for k in prob if k not in have); pr = {k: v for k, v in prob.items() if k in have}
        fl, P = flow(g, pr)
        if not flowed: fl = {}
        out = dict(prob={'%d-%d' % k: [have[k], v] for k, v in sorted(P.items()) if have[k] != v}, flow={b: [g.freq[b], f] for b, f in sorted(fl.items()) if b not in fr}, bad_edges=['%d-%d' % k for k in bad])
        fr = {**fl, **fr}
    fo = order(g, freq=fr, prob=P) if P else order(g, freq=fr); n, k = moved(fo, g.final)
    return dict(out, func=sym, blocks=len(g.final), learned=bool(g.learned), freq={b: [g.freq[b], f] for b, f in sorted(fr.items()) if b in freq}, places=n, at=k, order=fo, base=g.final, unknown=unknown)

def blocks(dump, sym, exact=True):
    """The blocks of a function in the final order of the dump -> [dict(bb, freq, size (bytes; GCC 4.7+: the log's or the
    estimate, est = True), lines = [first, last source line of its insns], file, succ = [[destination | 'exit', probability in
    1/10000, flags]], copy (it stands here as a copy of bb))] - what the numbers of --freq / --prob name.
    GCC 4.7+: no = the number the block carries in the block listing of the dump (behind `Reordered sequence:` the pass has
    renumbered the blocks in the final order: entry k of `Final order:` is block k + 2 there, and the `pred:` / `succ:` lines of
    the listing name those numbers - block 122 of the listing is not bb 122 of the pass and of this command).
    GCC 4.6: size / lines / file / call are read from the RTL listing as rtlmap pairs it (size: the log's `Block N can't be
    copied because its size = S` where it names the block, else the estimate of _len46), with insns (its insn count), merged =
    [the blocks it shares one block of the listing with], jump = 'insn' | 'block' (the pass put a jump at its end / a block of one
    jump behind it when it left cfglayout mode), gone (the cleanup behind the pass removed it: no size, no lines); a dump whose
    listings do not fit has none of them."""
    g = graph(dump, sym, exact, learned=False); rows = []; seen = set(); v5 = g.gcc == 5; src = re.sub(r'\.\d+r\.bbro$', '', os.path.basename(dump))
    def where(ins):
        loc = [(f, int(n)) for i in ins for f, n in re.findall(r' (\S+):(\d+) -?\d+ \{', i[2])]
        loc = [x for x in loc if os.path.basename(x[0]) == src] or loc                        # (the lines of the dump's own source file, where the block has any)
        return dict(lines=[min(n for f, n in loc), max(n for f, n in loc)] if loc else None, file=os.path.basename(loc[0][0]) if loc else None)
    m = None if v5 else rtlmap(g)
    if m is not None:                                                    # GCC 4.6: the insns of each entry, from the RTL listing as the dump pairs it (rtlmap)
        S = _segs46(g, m); t = '\n'.join(g.lines); thumb = bool(re.search(r'\{\*?thumb[12]?_', t))
        logsz = {int(b): int(s) for b, s in re.findall(r"^Block (\d+) can't be copied because its size = (\d+)\.", t, re.M)}
    for k, b in enumerate(g.final):
        r = dict(bb=b, freq=g.freq.get(b), copy=b in seen, succ=[['exit' if e[0] < 0 else e[0], e[1], sorted(e[2] - {'complex'})] for e in g.succ.get(b, [])]); seen.add(b)
        if v5: r.update(no=k + 2, size=g.size.get(b, g.est.get(b)), est=b not in g.size, call=b in g.calls, **where(g.ins.get(b, [])))      # (no: its number in the block listing of the dump - the pass renumbers the blocks in the final order)
        elif m is not None:
            s = S.get(k); b0 = g.final0[k]                               # (b0: the number the log of the pass knows the block by - a copy has one of its own)
            if s is None: r.update(size=None, insns=None, lines=None, file=None, gone=True)      # no block in the RTL listing: the cleanup behind the pass removed it
            else:
                row = m['rows'][s['row']]; ins = s['ins']; sz = logsz.get(b0, logsz.get(b) if b0 != b else None)
                if ins is None: r.update(size=sz, est=False, insns=None, lines=None, file=None)
                else: r.update(size=sz if sz is not None else sum(_len46(i[0], i[2], thumb) for i in ins), est=sz is None, insns=len(ins), call=bool(ins) and ins[-1][0] == 'call_insn', **where(ins))
                if len(row['parts']) > 1: r['merged'] = [g.final[p] for p in row['parts'] if p != k]      # (it stands in one block of the RTL listing with these)
                nx = m['rows'][s['row'] + 1] if s['row'] + 1 < len(m['rows']) else None
                if s['jump'] is not None or (s['last'] and nx is not None and nx['fix']): r['jump'] = 'block' if s['jump'] is None else 'insn'      # (the pass put a jump behind it: a block of its own / at its end)
        rows.append(r)
    return rows

def _around(a, k, n=8):
    return ' '.join(str(x) for x in a[max(0, k - 2):k + n])

def run(dump, funcs=(), freq=None, variant=None, show=8, out=print, prob=None, flowed=True, listing=False):
    """The command -> dict(dump, funcs = [result per function], ok). Without --freq / --prob / --against: the replay check of the
    named functions (none named: of every function of the dump). listing: the blocks of the functions instead (--blocks)."""
    syms = list(funcs) or functions(dump)
    if not syms: raise DumpError('%s: no function of a bbro dump in it (`;; Function ... (symbol)` / `;; Function ... (symbol, funcdef_no=...)` headers)' % dump)
    res = []; ok = True
    for s in syms:
        try:
            if listing:
                rows = blocks(dump, s); r = dict(func=s, mode='blocks', blocks=len(rows), rows=rows)
                out('  %s: %d blocks in the final order of the dump (bb, frequency, size in bytes - ~ an estimate -, source lines, successors with their probability)' % (s, len(rows)))
                if rows and 'no' in rows[0]:
                    out('    (bb: the number the pass knows the block by - its log, `Final order:`, --freq / --prob, the successors below. #N: the number the block carries in the block listing of the dump,'
                        ' where the pass has renumbered the blocks in the final order - the `basic block N` headers and their `pred:` / `succ:` lines behind `Reordered sequence:` name these, not the bb numbers)')
                for x in rows:
                    tags = (['copy'] if x['copy'] else []) + (['one block with bb %s in the RTL listing' % ' '.join(map(str, x['merged']))] if x.get('merged') else []) + \
                           ([{'insn': '+ a jump at its end', 'block': '+ a block of one jump behind it'}[x['jump']]] if x.get('jump') else []) + (['removed by the cleanup behind the pass'] if x.get('gone') else [])
                    out('    bb %-5d %sfreq %-6s %s%s -> %s%s' % (x['bb'], '%-5s ' % ('#%d' % x['no']) if 'no' in x else '', x['freq'], 'size %s%-4s ' % ('~' if x.get('est') else ' ', '-' if x['size'] is None else x['size']) if 'size' in x else '',
                        'lines %-11s ' % ('-' if not x.get('lines') else '%d' % x['lines'][0] if x['lines'][0] == x['lines'][1] else '%d-%d' % tuple(x['lines'])) if 'lines' in x else '',
                        '  '.join('%s (%.1f%%%s)' % (e[0], e[1] / 100.0, '' if 'can_fallthru' in e[2] else ', no fall-through') for e in x['succ']) or '-', '   [%s]' % '; '.join(tags) if tags else ''))
                if any('insns' in x for x in rows):            # (GCC 4.6: how the blocks of the RTL listing were paired with the entries)
                    r['rtl'] = dict(mapped=sum(1 for x in rows if not x.get('gone')), merged=sum(1 for x in rows if x.get('merged')), gone=sum(1 for x in rows if x.get('gone')), jump_blocks=sum(1 for x in rows if x.get('jump') == 'block'))
                    out('    RTL listing: %d of %d entries have their block in it (%d of them in a block the cleanup merged), %d removed by the cleanup; the pass put %d block(s) of one jump in' % (
                        r['rtl']['mapped'], len(rows), r['rtl']['merged'], r['rtl']['gone'], r['rtl']['jump_blocks']))
                elif rows and 'size' not in rows[0]: out('    (no sizes and source lines: the dump has no second `Reordered sequence:` that fits its RTL listing)')
            elif variant:
                r = against(dump, variant, s); r['mode'] = 'against'
                if not r['comparable']: out('  %-40s %4d blocks  not comparable: %s' % (s[:40], r['blocks'], r['why']))
                else:
                    more = ''
                    if r.get('probs'): more += ' and %d edge(s) with another probability' % r['probs']
                    if r.get('renumbered'): more += ' (%d block(s) of the variant carry other numbers: paired by the shape of the graph, named as in the base)' % r['renumbered']
                    if r.get('other_flags') or r.get('other_code'): more += ' (%d block(s) with other edge flags, %d with other code than in the base: the variant differs in more than frequencies)' % (r.get('other_flags') or 0, r.get('other_code') or 0)
                    out('  %-40s %4d blocks  %d block(s) with another frequency%s in the variant, its real order differs from the base at %d place(s): the simulated order is %s%s' % (
                        s[:40], r['blocks'], len(r['changed']), more, r['real_moved'], 'the real one' if r['right'] else 'NOT the real one (%d place(s), first at %d: real %s | simulated %s)' % (r['places'], r['at'], _around(r['real'], r['at'], show), _around(r['sim'], r['at'], show)),
                        '' if r['learned'] else '   [the base order itself is not reproduced]'))
                    for w in r.get('warn') or (): out('      ! %s' % w)
                    ok = ok and r['right']
            elif freq or prob:
                r = what_if(dump, s, freq, prob=prob, flowed=flowed); r['mode'] = 'what-if'
                asked = ['bb %d %d -> %d' % (b, v[0], v[1]) for b, v in r['freq'].items()] + ['edge %s %.2f%% -> %.2f%%' % (k, v[0] / 100.0, v[1] / 100.0) for k, v in (r.get('prob') or {}).items()]
                fl = r.get('flow') or {}
                if fl: asked.append('%d block frequencies follow from the probabilities (estimated: %s%s)' % (len(fl), ', '.join('bb %d %d -> %d' % (b, v[0], v[1]) for b, v in list(fl.items())[:12]), ' ...' if len(fl) > 12 else ''))
                out('  %-40s %4d blocks  %s: the order differs from the dump\'s at %d place(s)%s%s%s' % (s[:40], r['blocks'], ', '.join(asked) or 'no block of the function named', r['places'],
                    '' if r['at'] < 0 else ', first at %d: dump %s | with the frequencies %s' % (r['at'], _around(r['base'], r['at'], show), _around(r['order'], r['at'], show)),
                    '   (no block %s)' % ', '.join(map(str, r['unknown'] + (r.get('bad_edges') or []))) if r['unknown'] or r.get('bad_edges') else '', '' if r['learned'] else '   [the order of the dump itself is not reproduced: read with care]'))
            else:
                r = replay(dump, s); r['mode'] = 'replay'
                out('  %-40s %4d blocks  the simulated order is %s' % (s[:40], r['blocks'], "the compiler's" if r['same'] else "NOT the compiler's (%d place(s), first at %d: real %s | simulated %s)" % (r['places'], r['at'], _around(r['real'], r['at'], show), _around(r['sim'], r['at'], show))))
                ok = ok and r['same']
        except DumpError as e:
            r = dict(func=s, error=str(e)); out('  %-40s %s' % (s[:40], e)); ok = False
        except Exception as e:                                # (a dump the simulator does not get through: said, the other functions go on)
            r = dict(func=s, error='%s: %s' % (type(e).__name__, str(e)[:120])); out('  %-40s the simulator failed: %s' % (s[:40], r['error'])); ok = False
        res.append(r)
    n = len(res); good = sum(1 for r in res if r.get('same') or r.get('right'))
    if not (freq or prob or listing): out('%d function(s): %s %d, not %d, unreadable / not comparable %d' % (n, 'the variant\'s real order predicted for' if variant else 'the compiler\'s order reproduced for', good, sum(1 for r in res if r.get('same') is False or r.get('right') is False), sum(1 for r in res if 'error' in r or r.get('comparable') is False)))
    return dict(dump=dump, variant=variant, funcs=[{k: v for k, v in r.items() if k not in ('real', 'sim', 'order', 'base') or len(v) <= 400} for r in res], ok=ok)
