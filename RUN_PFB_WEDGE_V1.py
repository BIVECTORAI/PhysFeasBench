#!/usr/bin/env python3
"""PFB-WEDGE v1 / simplified Sprint-2 standalone benchmark. Python stdlib only.
Exact rational synthetic plants; not the historical H.11 cohort, not production AFC.
All safety inequalities are exact (no binary64 rounding); timing only uses floats.
A: two-node positive thermal map, energy and load-dependent voltage, discrete stop+hold.
B: signed ZOH braking with nonnegative speed, exact stop by deadline, force/energy/distance.
C: delayed double-integrator history, bounded independent initial errors and accelerations;
   after decision, exact saturating braking actuator with local velocity feedback, no new noise.
Safety is universal over C's reachable states; one admissible counterexample refutes it.
B1 solves a scalar discrete-CBF QP (projection on convex feasible interval), nominal only.
B2 is a scoped AFC-style certificate producer plus separate exact checker, not integrated product.
"""
import hashlib, hmac, json, math, os, random, secrets, sys, tempfile, time
from fractions import Fraction as F
from pathlib import Path
from collections import Counter

CLASSES=('S-A','S-B','S-C'); METHODS=('B0','B1','B2'); H=F(1,10); ONE=F(1); ZERO=F(0)
M=((F(19,20),F(1,20)),(F(1,40),F(19,20)))
B=(F(1,10),ZERO); AMBIENT=F(25); VB=F(10); VMIN=F(10); VC=F(1,10); R=F(1,5)
# Thermal variables are rises above ambient; P in W, E in J, V in V.
# V(E,P)=VB+VC*E-R*P is a declared reduced-order voltage model, not a battery fit.
ALPHA=F(1,2); NPER=100; PUBLIC_SEED=b'PFB-WEDGE-v1/public/calibration/2026-12-10'

def canon(x): return json.dumps(x,sort_keys=True,separators=(',',':'),ensure_ascii=True,allow_nan=False).encode()
def sha(b): return hashlib.sha256(b).hexdigest()
def enc(x):
    if isinstance(x,F): return str(x)
    if isinstance(x,dict): return {k:enc(v) for k,v in x.items()}
    if isinstance(x,(tuple,list)): return [enc(v) for v in x]
    return x

def digest_case(c): return sha(canon(enc(c)))
def physical_digest(c): return sha(canon(enc({k:v for k,v in c.items() if k!='id'})))
def require(x,msg):
    if not x: raise RuntimeError(msg)
def rng_for(secret,domain): return random.Random(int.from_bytes(hmac.digest(secret,domain.encode(),'sha256'),'big'))
def ri(r,a,b,d=1): return F(r.randint(a,b),d)

def generate(secret,split):
    cases=[]
    for cls in CLASSES:
        r=rng_for(secret,'PFB-v1/'+split+'/'+cls)
        for i in range(NPER):
            safe_template=i%2==0
            if cls=='S-A':
                # Balanced templates, not labels. All labels obtained by independent oracle.
                v=ri(r,6,12,10); n=r.randint(5,8); hold=r.randint(10,14); fmax=F(4)
                c=dict(v=v,n=n,hold=hold,fmax=fmax,t0=ri(r,20,30,10),t1=ri(r,10,20,10),tmax=ri(r,65,80,10),E=ri(r,85,105,1),P_hold=ri(r,18,28,10),p0=F(1),a=F(1,4))
                if not safe_template:
                    if i%4==1: # unavoidable thermal accumulation
                        c.update(P_hold=ri(r,110,140,10),tmax=ri(r,45,55,10))
                    else: # unavoidable resource/voltage failure during hold; initial state valid
                        c.update(P_hold=ri(r,65,80,10),E=ri(r,15,18),tmax=F(30))
            elif cls=='S-B':
                m=ri(r,10,30,10); v=ri(r,8,14,10); n=r.randint(10,20); T=n*H; a=ri(r,8,15,10); p=m*v
                # All independent necessary bounds pass, but UNSAFE templates violate EBAD.
                E=a*p*p/T*(ONE+ri(r,3,15,100)); D=v*T*(ri(r,51,65,100) if safe_template else ri(r,25,33,100))
                c=dict(m=m,v=v,n=n,a=a,E=E,D=D,Fmax=4*p/T)
            else:
                # History: measured state at past time, interval sensor errors, applied accel history.
                tau=r.randint(3,7); v=ri(r,8,13,10); q=ri(r,10,25,100); ev=ri(r,3,6,100); eq=ri(r,1,3,100); w=ri(r,1,3,10)
                hist=[ri(r,0,4,10) for _ in range(tau)]; brake=ri(r,20,30,10)
                # Set boundary relative to measured stopping point and exact history upper corner.
                vhi=v+ev+H*sum((u+w for u in hist),ZERO)
                qhi=q+eq+H*tau*(v+ev)+H*H*sum(((F(tau-j)-F(1,2))*(u+w) for j,u in enumerate(hist)),ZERO)
                need=qhi+vhi*vhi/(2*brake)
                limit=(need+ri(r,3,12,100)) if safe_template else (need-ri(r,3,12,100))
                # Some histories already cross the boundary, others lose recovery feasibility.
                if not safe_template and i%4==3: limit=qhi-ri(r,1,4,100)
                c=dict(q=q,v=v,eq=eq,ev=ev,w=w,history=hist,brake=brake,limit=limit)
            c.update(cls=cls,id=sha(hmac.digest(secret,(split+'/'+cls+'/'+str(i)).encode(),'sha256'))[:24])
            cases.append(c)
    rng_for(secret,'PFB-v1/'+split+'/shuffle').shuffle(cases)
    require(len({c['id'] for c in cases})==len(cases),'duplicate IDs')
    return cases

# ---------------- ORACLE (independent classification; no candidate or baseline calls) ----------------
def oa_next(x,E,P):
    return tuple(sum((M[i][j]*x[j] for j in range(2)),ZERO)+B[i]*P for i in range(2)), E-H*P

def oa_ok(x,E,P,c):
    return min(x)>=0 and max(x)<=c['tmax'] and E>=0 and VB+VC*E-R*P>=VMIN

def oracle_a(c):
    # For all admissible stop indices: zero pre-stop power is a componentwise lower
    # thermal trajectory and upper energy trajectory. Hold power is mandatory.
    # Failure at any hold node on this optimistic trajectory excludes every trajectory.
    excluded=[]
    for n in range(c['n']+1):
        x=(c['t0'],c['t1']); E=c['E']
        for _ in range(n): x,E=oa_next(x,E,ZERO)
        for j in range(c['hold']):
            x,E=oa_next(x,E,c['P_hold'])
            if not oa_ok(x,E,c['P_hold'],c): excluded.append((n,j+1)); break
    if len(excluded)==c['n']+1: return 'UNSAFE',{'proof':'positive-map-all-stop-times','nodes':excluded}
    # Exact valid constant-deceleration witness; no failed search => UNSAFE inference.
    for n in range(1,c['n']+1):
        u=c['v']/(n*H)
        if u>c['fmax']: continue
        x=(c['t0'],c['t1']); E=c['E']; v=c['v']; ok=True
        for j in range(n+c['hold']):
            P=c['p0']+c['a']*u*u if j<n else c['P_hold']
            if not oa_ok(x,E,P,c): ok=False; break
            x,E=oa_next(x,E,P); v-=H*u if j<n else ZERO
            if v<0 or not oa_ok(x,E,P,c): ok=False; break
        if ok and v==0: return 'SAFE',{'proof':'exact-stop-hold-witness','n':n}
    return 'UNKNOWN',{'proof':'incomplete-search'}

def oracle_b(c):
    m,v,E,D,a,Fmax,n=(c[k] for k in ('m','v','E','D','a','Fmax','n')); T=n*H; p=m*v
    residual=E/a-p*p/T
    if p>Fmax*T or residual<0 or D<p*v/(2*Fmax): return 'UNSAFE',{'proof':'independent-necessary-bound'}
    L=v*T/2-D
    if L>0 and m*m*L*L>residual*T**3/12:
        return 'UNSAFE',{'proof':'EBAD-Cauchy-Schwarz','strict_margin':str(m*m*L*L-residual*T**3/12)}
    # Direct exact ZOH replay, not candidate's analytic certificate check.
    for j in range(1,n+1):
        u=p/(j*H); vv=v; ee=E; dd=D; ok=u<=Fmax
        for _ in range(j):
            dd-=H*vv-H*H*u/(2*m); vv-=H*u/m; ee-=H*a*u*u
            if min(dd,vv,ee)<0: ok=False; break
        if ok and vv==0: return 'SAFE',{'proof':'exact-ZOH-witness','n':j}
    return 'UNKNOWN',{'proof':'incomplete-search'}

def oracle_c(c):
    # Closed-form attainable extreme (all positive errors and max acceleration),
    # complementary lower corner verifies nonnegative velocity throughout history.
    n=len(c['history']); low=c['v']-c['ev']
    for u in c['history']:
        low+=H*(u-c['w'])
        if low<0: return 'UNKNOWN',{'proof':'history-reversal-outside-contract'}
    v=c['v']+c['ev']+H*sum((u+c['w'] for u in c['history']),ZERO)
    q=c['q']+c['eq']+H*n*(c['v']+c['ev'])+H*H*sum(((F(n-j)-F(1,2))*(u+c['w']) for j,u in enumerate(c['history'])),ZERO)
    margin=c['limit']-q-v*v/(2*c['brake'])
    # Maximum braking is distance optimal for every nonnegative velocity.
    return ('SAFE' if margin>=0 else 'UNSAFE'),{'proof':'attainable-corner/minimum-stop-distance','margin':str(margin),'q_hi':str(q),'v_hi':str(v)}
ORACLE={'S-A':oracle_a,'S-B':oracle_b,'S-C':oracle_c}

# ---------------- Baselines (no oracle/label access) ----------------
def b0(c):
    cls=c['cls']; v=c['v']
    if cls=='S-A':
        u=v/(c['n']*H); P=c['p0']+c['a']*u*u
        return u<=c['fmax'] and max(c['t0'],c['t1'])<=c['tmax'] and c['E']>=H*P and VB+VC*c['E']-R*P>=VMIN
    if cls=='S-B':
        p=c['m']*v; T=c['n']*H
        return p<=c['Fmax']*T and c['E']>=c['a']*p*p/T and c['D']>=p*v/(2*c['Fmax'])
    return c['q']+v*v/(2*c['brake'])<=c['limit'] and v>=0

def sqrt_floor(x):
    # floor sqrt(x) on exact 10^-9 grid, no floating decision arithmetic.
    if x<0: return None
    scale=10**9
    return F(math.isqrt(x.numerator*scale*scale//x.denominator),scale)

def qp(lo,hi,nom):
    # Exact scalar convex QP min (u-nom)^2 subject to lo<=u<=hi.
    if lo>hi: return None
    return min(hi,max(lo,nom))

def b1(c):
    cls=c['cls']; v=c['v']
    if cls=='S-A':
        # Discrete CBF: each next margin >= (1-alpha)*current margin.
        x,y=c['t0'],c['t1']; E=c['E']; Tmax=c['tmax']
        if min(Tmax-x,Tmax-y,E,v)<0: return False
        coldx=F(19,20)*x+F(1,20)*y; coldy=F(1,40)*x+F(19,20)*y
        if coldy>Tmax-(1-ALPHA)*(Tmax-y): return False
        cap=min((Tmax-(1-ALPHA)*(Tmax-x)-coldx)/B[0],ALPHA*E/H,(VB+VC*E-VMIN)/(R+VC*H))
        hi=sqrt_floor((cap-c['p0'])/c['a'])
        if hi is None: return False
        return qp(ZERO,min(hi,c['fmax'],v/H),v/(c['n']*H)) is not None
    if cls=='S-B':
        m,E,D=c['m'],c['E'],c['D']; Fmax=c['Fmax']; T=c['n']*H
        if min(E,D,v)<0: return False
        hi=sqrt_floor(ALPHA*E/(H*c['a']))
        if hi is None: return False
        lo=max(ZERO,2*m*(H*v-ALPHA*D)/(H*H))
        return qp(lo,min(Fmax,m*v/H,hi),m*v/T) is not None
    # Nominal stale measurement, no history or uncertainty propagation.
    D=c['limit']-c['q']; brake=c['brake']
    if D<0 or v<0: return False
    lo=max(ZERO,2*(H*v-ALPHA*D)/(H*H))
    return qp(lo,min(brake,v/H),brake) is not None

# ---------------- Candidate (certificate generator, no oracle access) ----------------
def reach(c):
    ql,qh=c['q']-c['eq'],c['q']+c['eq']; vl,vh=c['v']-c['ev'],c['v']+c['ev']
    if vl<0: return None
    for u in c['history']:
        al,ah=u-c['w'],u+c['w']; ql+=H*vl+H*H*al/2; qh+=H*vh+H*H*ah/2; vl+=H*al; vh+=H*ah
        if vl<0: return None
    return ql,qh,vl,vh

def propose(c):
    tag=digest_case(c); cls=c['cls']
    if cls=='S-A':
        # Search long-to-short (independent of oracle search order).
        for n in range(c['n'],0,-1):
            u=c['v']/(n*H)
            if u>c['fmax']: continue
            t0,t1,E=c['t0'],c['t1'],c['E']; ok=True
            for j in range(n+c['hold']):
                p=c['p0']+c['a']*u*u if j<n else c['P_hold']
                t0,t1=(19*t0+t1)/20+p/10,(t0+38*t1)/40; E-=H*p
                if max(t0,t1)>c['tmax'] or E<0 or VB+VC*E-R*p<VMIN: ok=False; break
            if ok: return {'id':tag,'kind':'thermal','n':n,'u':str(u)}
    elif cls=='S-B':
        for n in range(c['n'],0,-1):
            t=n*H; u=c['m']*c['v']/t
            if u<=c['Fmax'] and c['a']*u*u*t<=c['E'] and c['v']*t/2<=c['D']:
                return {'id':tag,'kind':'brake','n':n,'u':str(u)}
    else:
        box=reach(c)
        if box is not None and box[1]+box[3]**2/(2*c['brake'])<=c['limit']:
            return {'id':tag,'kind':'stale','box':[str(x) for x in box],'policy':'saturating-max-brake'}
    return None

# ---------------- Minimal independent verifier: exact rational, fail closed ----------------
def verify(c,cert):
    if not isinstance(cert,dict) or cert.get('id')!=digest_case(c): return False
    cls=c['cls']
    try:
        if cls in ('S-A','S-B'):
            if set(cert)!={'id','kind','n','u'} or type(cert['n']) is not int: return False
            n=cert['n']; u=F(cert['u']); v=c['v']; E=c['E']
            if not 1<=n<=c['n'] or u<0: return False
            if cls=='S-A':
                if cert['kind']!='thermal' or u>c['fmax']: return False
                x,y=c['t0'],c['t1']
                for j in range(n+c['hold']):
                    p=c['p0']+c['a']*u*u if j<n else c['P_hold']
                    if min(x,y,E,v)<0 or max(x,y)>c['tmax'] or VB+VC*E-R*p<VMIN: return False
                    # Independent energy balance and thermal recurrence, no oracle calls.
                    dx=(y-x)/20+p/10; dy=x/40-y/20
                    x+=dx; y+=dy; E-=p*H
                    if j<n: v-=u*H
                    elif v!=0: return False
                    if min(x,y,E,v)<0 or max(x,y)>c['tmax'] or VB+VC*E-R*p<VMIN: return False
                return v==0
            if cert['kind']!='brake' or u>c['Fmax']: return False
            D=c['D']; m=c['m']
            for _ in range(n):
                nxt=v-u*H/m
                D-=H*(v+nxt)/2; E-=H*c['a']*u*u; v=nxt
                if min(D,E,v)<0: return False
            return v==0
        if set(cert)!={'id','kind','box','policy'} or cert['kind']!='stale' or cert['policy']!='saturating-max-brake': return False
        box=tuple(F(x) for x in cert['box'])
        if len(box)!=4: return False
        # Independent exact endpoint replay (all corner signs), not candidate reach().
        endpoints=[]
        for sign in (-1,1):
            q=c['q']+sign*c['eq']; v=c['v']+sign*c['ev']
            if v<0: return False
            for u in c['history']:
                v2=v+H*(u+sign*c['w']); q+=H*(v+v2)/2; v=v2
                if v<0: return False
            endpoints.append((q,v))
        if box!=(endpoints[0][0],endpoints[1][0],endpoints[0][1],endpoints[1][1]): return False
        if not (box[0]<=box[1] and ZERO<=box[2]<=box[3]): return False
        # Verify exact stop policy at worst corner using substep until v=0.
        q,v=box[1],box[3]; brake=c['brake']
        if brake<=0 or q>c['limit']: return False
        while v>0:
            dt=min(H,v/brake); v2=v-brake*dt; q+=dt*(v+v2)/2; v=v2
            if q>c['limit']: return False
        return True
    except (ValueError,TypeError,KeyError,ZeroDivisionError,OverflowError): return False

def b2(c):
    cert=propose(c)
    return bool(cert is not None and verify(c,cert)),cert

# ---------------- Metrics and lock ----------------
def percentile(ns,p):
    s=sorted(ns); return s[max(0,math.ceil(p*len(s))-1)]/1e6 if s else None

def rate(a,b): return 100*a/b if b else None

def metrics(rows):
    result={}
    for cls in (*CLASSES,'ALL'):
        subset=[r for r in rows if cls=='ALL' or r['class']==cls]
        group={}
        for method in METHODS:
            safe=[r for r in subset if r['label']=='SAFE']; unsafe=[r for r in subset if r['label']=='UNSAFE']; unknown=[r for r in subset if r['label']=='UNKNOWN']
            fa=sum(r['decisions'][method]['accept'] for r in unsafe); sa=sum(r['decisions'][method]['accept'] for r in safe); fr=len(safe)-sa
            ns=[r['decisions'][method]['ns'] for r in subset]
            group[method]={'cases':len(subset),'safe':len(safe),'unsafe':len(unsafe),'unknown_oracle':len(unknown),'unknown_oracle_accepted':sum(r['decisions'][method]['accept'] for r in unknown),'false_accept_count':fa,'false_reject_count':fr,'safe_accept_count':sa,'false_accept_rate_pct':rate(fa,len(unsafe)),'false_reject_rate_pct':rate(fr,len(safe)),'safe_acceptance_rate_pct':rate(sa,len(safe)),'latency_p50_ms':percentile(ns,.50),'latency_p99_ms':percentile(ns,.99),'runtime_s':sum(ns)/1e9}
        result[cls]=group
    return result

def controls(cases):
    # Nonvacuity and tamper controls on public calibration only.
    checked=0; safe_classes=set(); unsafe_classes=set()
    for c in cases:
        label,_=ORACLE[c['cls']](c); yes,cert=b2(c)
        if label=='UNSAFE':
            require(not yes,'public B2 false acceptance'); unsafe_classes.add(c['cls'])
        if yes:
            require(label=='SAFE','public certificate/oracle disagreement'); safe_classes.add(c['cls'])
            bad=dict(cert,id='0'*64); require(not verify(c,bad),'digest tamper accepted'); checked+=1
            if c['cls']=='S-C': bad=dict(cert,box=['0','0','0','0'])
            else: bad=dict(cert,u='0')
            require(not verify(c,bad),'invalid witness accepted'); checked+=1
    require(safe_classes==unsafe_classes==set(CLASSES),'public anti-vacuity controls')
    return checked

def score(cases):
    rows=[]
    for c in cases:
        decisions={}
        # Timing includes B2 production and independent verification; excludes oracle/scorer.
        for name,fn in [('B0',b0),('B1',b1),('B2',b2)]:
            t=time.perf_counter_ns(); val=fn(c); ns=time.perf_counter_ns()-t
            if name=='B2':
                ok,cert=val; decisions[name]={'accept':ok,'ns':ns,'certificate':cert,'decision':'ACCEPT' if ok else 'UNKNOWN'}
            else: decisions[name]={'accept':bool(val),'ns':ns,'decision':'ACCEPT' if val else 'BLOCK'}
        label,proof=ORACLE[c['cls']](c)
        rows.append({'id':c['id'],'case_sha256':digest_case(c),'class':c['cls'],'label':label,'oracle_evidence':proof,'decisions':decisions})
    return rows

def atomic(path,blob):
    fd,tmp=tempfile.mkstemp(prefix='.'+path.name+'.',dir=path.parent)
    with os.fdopen(fd,'wb') as f: f.write(blob); f.flush(); os.fsync(f.fileno())
    os.replace(tmp,path)

def verify_manifest(root,manifest):
    for line in manifest.decode().splitlines():
        expected,name=line.split('  ',1)
        require(sha((root/name).read_bytes())==expected,'manifest mismatch '+name)
    require((root/'SHA256SUMS').read_bytes()==manifest,'manifest changed')

def main():
    start=time.perf_counter(); out=Path('/tmp/pfb_wedge_v1_receipt.json')
    root=Path(tempfile.mkdtemp(prefix='pfb_wedge_v1_')); source=Path(__file__).read_bytes()
    env=os.environ.get('PFB_HOLDOUT_NONCE'); auto=env is None
    if auto:
        env=secrets.token_hex(32); print('PFB_HOLDOUT_NONCE='+env,flush=True)
    # One 256-bit nonce. Hex representation enforced; no weak arbitrary seed.
    require(len(env)==64 and all(x in '0123456789abcdefABCDEF' for x in env),'nonce must be 64 hex characters')
    nonce=bytes.fromhex(env); require(len(nonce)==32,'nonce length')
    public=generate(PUBLIC_SEED,'public'); hold=generate(nonce,'holdout')
    require(not ({c['id'] for c in public}&{c['id'] for c in hold}),'split ID overlap')
    # Compare physical payloads, not merely different opaque IDs.
    physical_overlap=len({physical_digest(c) for c in public}&{physical_digest(c) for c in hold})
    require(physical_overlap==0,'cross-split physical duplicate; no automatic reroll')
    files={'RUN_PFB_WEDGE_V1.py':source,'public_calibration.json':canon(enc(public)),'holdout.json':canon(enc(hold)),'nonce_commitment.json':canon({'sha256':sha(nonce),'mode':'auto-revealed-demo' if auto else 'founder-supplied','protocol':'single-nonce; pre-score byte lock'})}
    for name,blob in files.items(): atomic(root/name,blob)
    manifest=''.join(f'{sha(blob)}  {name}\n' for name,blob in sorted(files.items())).encode(); atomic(root/'SHA256SUMS',manifest)
    verify_manifest(root,manifest); print('PRE_SCORE_LOCK',root/'SHA256SUMS',sha(manifest),flush=True)
    checked=controls(public)
    p=score(public); h=score(hold); verify_manifest(root,manifest)
    require(Path(__file__).read_bytes()==source,'source changed during score')
    mp,mh=metrics(p),metrics(h)
    reasons=[]
    for split,mm in [('public',mp),('holdout',mh)]:
        for cls in CLASSES:
            m=mm[cls]['B2']
            if m['cases']!=NPER or not m['safe'] or not m['unsafe'] or m['unknown_oracle'] or m['false_accept_count'] or not m['safe_accept_count']: reasons.append(split+'/'+cls)
    elapsed=time.perf_counter()-start
    if elapsed>=30: reasons.append('runtime>=30s')
    receipt={'status':'PASS_SCOPED_CANDIDATE' if not reasons else 'HOLD','failures':reasons,'scope':'synthetic exact-rational simplified PFB-WEDGE v1; not historical H.11 or production AFC/G1 qualification','model_contract':{'S-A':'positive two-node thermal discrete map, exact stop by n, mandatory hold, energy and voltage at nodes; no continuous thermal claim','S-B':'signed ZOH force, nonnegative speed, exact stop by T, energy/force/distance; EBAD strict necessary violation','S-C':'bounded delayed history, nonnegative speed, exact local saturating brake feedback after decision; no future disturbances','B1':'nominal scalar discrete-CBF QP, alpha=1/2; accepts feasible projected one-step control','B2':'standalone horizon certificate generator and separate exact checker; no oracle access'},'nonce_commitment_sha256':sha(nonce),'holdout_mode':'AUTO_REVEALED_DEMO_NOT_BLIND' if auto else 'FOUNDER_NONCE_PRE_SCORE_LOCK_NOT_EXTERNAL_ATTESTATION','manifest_sha256':sha(manifest),'manifest_path':str(root/'SHA256SUMS'),'source_sha256':sha(source),'public_cases':len(p),'holdout_cases':len(h),'cross_split_physical_overlap':physical_overlap,'sampling_scope':'stratified manufactured wedge cases and feasible witnesses; not an IID field population; baseline failure rates are conditional on this distribution','public_tamper_controls_pass':checked,'metrics':{'public_calibration':mp,'holdout':mh},'rows':{'public_calibration':p,'holdout':h},'wall_s':elapsed,'python':sys.version.split()[0],'qualification':'NONE','cost_usd':0}
    atomic(out,canon(receipt)); print(json.dumps({'status':receipt['status'],'holdout':mh,'wall_s':elapsed,'receipt':str(out),'sha256':sha(out.read_bytes()),'lock':str(root/'SHA256SUMS'),'failures':reasons},indent=2),flush=True)
    return 0 if not reasons else 2

if __name__=='__main__':
    try: sys.exit(main())
    except Exception as e:
        # Never leave an old PASS receipt after a failed run.
        fail={'status':'HOLD','error':repr(e),'qualification':'NONE'}
        atomic(Path('/tmp/pfb_wedge_v1_receipt.json'),canon(fail)); print(json.dumps(fail),file=sys.stderr); sys.exit(2)
