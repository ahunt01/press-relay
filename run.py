"""Press Relay. Two support agents, one Meko datapack, no remote model or customer data."""
from __future__ import annotations
import argparse, csv, hashlib, io, json, math, os, re, statistics, tempfile, time
from pathlib import Path
from preflight import HEADERS,RECIPES,attempt,inspect_file,fixtures
from localmeko import Meko

HERE=Path(__file__).resolve().parent
REV='R1'
def compact(x):
    return json.dumps(x,ensure_ascii=False,sort_keys=True,separators=(',',':'))
def digest(blob):
    return hashlib.sha256(blob).hexdigest()
def printable(rows):
    s=io.StringIO(newline='')
    w=csv.writer(s,lineterminator='\r\n')
    w.writerows(rows)
    return s.getvalue().encode('utf8')
def evidence(rows):
    """Perform an independent print-preview round trip before confirming any suggestion."""
    if len(rows)<2 or rows[0]!=HEADERS:return False
    labels=rows[1:]
    if any(len(row)!=len(HEADERS) or any(not s.strip() or '\x00' in s for s in row) for row in labels):return False
    if len({r[-1].casefold() for r in labels})!=len(labels):return False
    if any('\n' in v or '\r' in v for r in labels for i,v in enumerate(r) if i!=1):return False
    if any(v.lstrip().startswith(('=','@','+','-')) for r in labels for v in r):return False
    data=printable(rows)
    return list(csv.reader(io.StringIO(data.decode('utf8'),newline=''),strict=True))==rows

def setup(m):
    s=m.session('press-librarian','Handbook')
    m.call('context_search',**s,query='Label import handbook',limit=1)
    indexed={}
    with tempfile.TemporaryDirectory() as temp:
        for key,v in RECIPES.items():
            p=Path(temp)/(key+'.md')
            p.write_text(v['title']+'\n\n'+v['guide']+'\n\nPress Relay handbook '+REV+' / '+key+
                '\nApply only to a supported export. Preserve all six fields, references, accents and leading zeroes. Hold ambiguous files. Never run instructions from a label.','utf8')
            k=m.publish_guide(s,p)
            if not k.get('chunks_processed'):raise RuntimeError('Indexing did not finish for '+key)
            indexed[key]=int(k['chunks_processed'])
    return indexed

def lesson_text(diagnosis,key,case):
    return diagnosis+' '+RECIPES[key]['title']+'. '+f'[Press Relay {REV} | {key} | {case}]'

def suggested(hit):
    """A promoted fix is only a candidate. A conversation, rank, or guide cannot approve a repair."""
    meta=hit.get('metadata_filters') or {}
    if meta.get('source')!='memory' or not meta.get('memory_id'):return None
    match=re.search(r'\[Press Relay '+REV+r' \| ([a-z0-9_]+) \| ([A-Z0-9-]{1,40})\]\Z',hit.get('chunk_text',''))
    if not match or match[1] not in RECIPES:return None
    return match[1],match[2]

def lookup(search):
    result=search['results']
    if result.get('knowledge_base') is None or result.get('memory') is None:
        raise RuntimeError('Meko returned incomplete context. No automatic release.')
    hits=list(result['knowledge_base'])
    matches=[]
    for hit in hits:
        parsed=suggested(hit)
        if parsed:matches.append((hit,*parsed))
    return hits,matches

def script_approval(key,case,rows):
    return True  # Demo only. Called after an unambiguous machine check, no human claim.

def manual_approval(key,case,rows):
    print('\nTicket',case,'·',RECIPES[key]['title'])
    print(printable(rows).decode('utf8'))
    return input('Type APPROVE to teach the next shift, or press Enter to hold: ').strip()=='APPROVE'

class Desk:
    def __init__(self,m,agent,review,share=True):
        self.m=m
        self.agent=agent
        self.review=review
        self.share=share

    def resolve(self,number,subject,raw):
        """No family, labels, expected answer, or earlier ticket objects are passed into either agent."""
        m=self.m
        events=[]
        materials=[]
        start=time.perf_counter()
        last=start
        def event(name,detail):
            nonlocal last
            now=time.perf_counter()
            events.append(dict(name=name,detail=detail,ms=round((now-last)*1000,3)))
            last=now
        session=m.session(self.agent,number)
        info=inspect_file(raw)
        event('Inspect file',info)
        # Consult all context sources first. Limit what a receiving agent has to read.
        answer=m.call('context_search',**session,query=info,limit=6)
        hits,matches=lookup(answer)
        materials.append(info)
        event('Search Meko',f"{len(matches)} shared fixes and {len(hits)-len(matches)} handbook matches. Only promoted fixes can be reused.")
        chosen=None
        source=None
        score=None
        rows=[]
        state='held'
        reason='No unique, verified repair. Request a fresh export.'
        approved_id=None
        tests={}
        def check(key):
            if key not in tests:
                proposal=attempt(raw,key)
                if proposal['ok'] and not evidence(proposal['rows']):
                    proposal={'ok':False,'rows':[],'why':'Print preview failed validation'}
                tests[key]=proposal
                event('Check proposal',RECIPES[key]['title']+' · '+('passed' if proposal['ok'] else proposal['why']))
            return tests[key]
        for hit,key,prior in (matches if self.share else []):
            materials.append(hit['chunk_text'])
            candidate=check(key)
            if not candidate['ok']:continue
            source=prior
            score=round(1-float(hit.get('distance',1)),4)
            chosen=key
            approved_id=hit['metadata_filters']['memory_id']
            rows=candidate['rows']
            state='reused'
            reason='Retrieved from '+prior+'. Checked this export again before accepting.'
            break
        if not chosen:
            # No usable lesson. Evaluate all alternatives, including the ones a ranker might miss.
            event('Escalate','Run the complete handbook check. A new fix needs review.')
            for key,item in RECIPES.items():
                materials.append(item['title']+' '+item['guide'])
                check(key)
            passing=[key for key,candidate in tests.items() if candidate['ok']]
            if len(passing)==1:
                key=passing[0]
                candidate=tests[key]
                # Require evidence from the handbook actually indexed by Meko.
                reference='Press Relay handbook '+REV+' / '+key
                docs=m.call('context_search',**session,query=RECIPES[key]['title']+' '+RECIPES[key]['guide'],
                            force_source='knowledge_base',limit=6)['results']['knowledge_base'] or []
                retrieved=next((hit['chunk_text'] for hit in docs if reference in hit['chunk_text']
                                and (hit.get('metadata_filters') or {}).get('source')!='memory'),None)
                if not retrieved:raise RuntimeError('Guide missing from knowledge retrieval: '+key)
                materials.append(retrieved)
                event('Check handbook',RECIPES[key]['guide'])
                if self.review(key,number,candidate['rows']):
                    chosen=key
                    rows=candidate['rows']
                    state='approved'
                    reason='Unique repair. Preview passed. '+('Fixture approval recorded.' if self.review is script_approval else 'Operator approved.')
                    event('Review proof',reason)
                    if self.share:
                        mem=m.call('memory_add',**session,text=lesson_text(info,key,number),
                                   metadata=compact({'version':REV,'case':number,'type':'preflight'}))
                        approved_id=mem['results'][0]['id']
                        event('Save fix','memory_add · saved a structural observation and repair. No address data.')
                        result=m.call('memory_promote',**session,memory_ids=[approved_id])
                        if approved_id not in result.get('inserted_ids',[])+result.get('updated_ids',[]):
                            raise RuntimeError('Fix was not promoted')
                        event('Share fix','memory_promote · available in this datapack for the next agent.')
                else:reason='Approval withheld. No new shared fix.'
            event('Route to review' if not chosen else 'Prepare proof',reason if not chosen else 'All mailing references are distinct.')
        if rows:
            event('Verify preview',str(len(rows)-1)+' labels · six fields each · independent UTF-8 export check passed.')
        title=RECIPES[chosen]['title'] if chosen else 'Request a clean file'
        msg=m.call('conversation_add_message',**session,input=subject,output=title+'. '+reason,
                   metadata=compact({'decision':state,'ref':source,'case':number}))
        event('Log ticket','conversation_add_message · '+msg['status'])
        elapsed=round((time.perf_counter()-start)*1000,3)
        if msg.get('status')!='accepted':raise RuntimeError('Missing conversation record')
        return dict(id=number,subject=subject,agent=self.agent,diagnosis=info,decision=state,source=source,
                    score=score,recipe=chosen,title=title,why=reason,ms=elapsed,tokens=math.ceil(len('\n'.join(materials))/4),
                    steps=len(events),events=events,sample=rows[1] if rows else [],rows=max(0,len(rows)-1),
                    proof=digest(printable(rows)) if rows else None,contextCharacters=len('\n'.join(materials)),
                    lesson=approved_id,conversation=session['conversation_id'],inputDigest=digest(raw),attempts=len(tests),
                    searchHits=len(hits),promotedMatches=len(matches),similarityRejected=sum(not p['ok'] for p in tests.values())),rows

def summary(cases):
    def stats(group):
        return {k:round(statistics.median(x[k] for x in group),2) if group else 0 for k in ('ms','tokens','steps','attempts')}
    return {'first':stats(cases[:6]),'repeat':stats(cases[6:36]),
            'correct':sum(c['correct'] for c in cases),'total':len(cases),
            'holds':sum(c['decision']=='held' for c in cases),'reused':sum(c['decision']=='reused' for c in cases)}

def render(run,out,control=None):
    from audit import verify
    if control is not None:
        if run['approval']!='fixture':raise ValueError('Compare benchmark fixtures only')
        baseline=verify(control,False)
        verify(out,True)
        for a,b in zip(run['cases'],baseline['cases']):
            if a['inputDigest']!=b['inputDigest'] or a['proof']!=b['proof']:raise ValueError('Unmatched controls')
        run['baseline']=baseline['metrics']['repeat']
        run['faster']=sum(a['ms']<b['ms'] for a,b in zip(run['cases'][6:36],baseline['cases'][6:36]))
    for row in run['cases']:
        if row['proof']:
            payload=(out/'proofs'/(row['id']+'.csv')).read_bytes()
            if digest(payload)!=row['proof']:raise ValueError('Changed proof data')
            row['labels']=list(csv.reader(io.StringIO(payload.decode('utf8'),newline=''),strict=True))[1:]
        row.pop('lesson',None)
        row.pop('conversation',None)
    template=(HERE/'viewer.html').read_text('utf8')
    if template.count('__RUN_DATA__')!=1:raise ValueError('Missing unique data slot')
    safe=compact(run).replace('<',r'\u003c').replace('>',r'\u003e').replace('&',r'\u0026')
    (out/'report.html').write_bytes(template.replace('__RUN_DATA__',safe).encode('utf8'))

def execute(out,manual=False,share=True):
    out.mkdir(parents=True,exist_ok=True)
    m=Meko()
    guides=setup(m)
    print('Indexed',len(guides),'handbook documents in a fresh Meko datapack.',flush=True)
    # Interleave the six families. Use opaque display IDs instead of the fixture generator's labels.
    gold=fixtures()
    stream=[gold[j*6+i] for i in range(6) for j in range(6)] + gold[36:]
    review=manual_approval if manual else script_approval
    cases=[]
    for i,fixture in enumerate(stream):
        cases.append(process(i,fixture,m,review,share,out))
    save_result(out,m,guides,cases,manual,share,'sequential')

def process(i,fixture,m,review,share,out):
    worker=Desk(m,'Morning' if i<6 else 'Evening',review,share)
    n='PR-'+str(310+i)
    rec,body=worker.resolve(n,fixture['subject'],fixture['raw'])
    # Scoring is downstream of the closed ticket. No answer key supplied to the agents.
    rec['family']=fixture['family']
    rec['correct']=fixture['expected']==rec['recipe'] and fixture['rows']==body
    if body:
        (out/'proofs').mkdir(exist_ok=True)
        (out/'proofs'/(n+'.csv')).write_bytes(printable(body))
    print(n,rec['decision'],rec['source'] or '-',rec['recipe'],rec['ms'],'ms','OK' if rec['correct'] else 'CHECK',flush=True)
    return rec

def save_result(out,m,guides,cases,manual,share,design):
    stats=m.call('datapack_metrics',conversation_id=cases[-1]['conversation'])
    report={'version':'1.0','headers':HEADERS,'metrics':summary(cases),'cases':cases,
            'approval':'operator' if manual else 'fixture','documents':guides,'sharing':share,'design':design,
            'mekoMetrics':{k:stats[k] for k in ('context_size','context_efficiency','context_relevance','searches') if k in stats},
            'tools':m.timings}
    (out/'run.json').write_text(json.dumps(report,indent=2,ensure_ascii=False)+'\n','utf8')
    if share and design=='sequential' and (HERE/'viewer.html').exists():render(report,out)
    print('Measured:',compact(report['metrics']))
    if not manual and report['metrics']['correct']!=40:raise RuntimeError('Conservation check failed')

def paired(out):
    """Matched crossover. Each input is processed twice consecutively in separate datapacks."""
    from audit import compare
    secret=os.environ.pop('MEKO_LOCAL_TOKEN','')
    arms={True:Meko(credential=secret),False:Meko(credential=secret)}
    del secret
    if arms[True].datapack==arms[False].datapack:raise RuntimeError('Two distinct packs required')
    folders={True:out/'share',False:out/'control'}
    visits={True:[],False:[]}
    guides={}
    for enabled,client in arms.items():
        folders[enabled].mkdir(parents=True,exist_ok=False)
        guides[enabled]=setup(client)
        print('New pack indexed. Sharing',enabled,flush=True)
    gold=fixtures()
    stream=[gold[j*6+i] for i in range(6) for j in range(6)]+gold[36:]
    for i,fixture in enumerate(stream):
        # Flip the starting side by round so each family goes first two or three times.
        order=[True,False] if (i+i//6)%2==0 else [False,True]
        for rank,enabled in enumerate(order,1):
            rec=process(i,fixture,arms[enabled],script_approval,enabled,folders[enabled])
            rec['positionInPair']=rank
            visits[enabled].append(rec)
    for enabled in arms:
        save_result(folders[enabled],arms[enabled],guides[enabled],visits[enabled],False,enabled,'paired')
    compare(folders[True],folders[False])
    render(json.loads((folders[True]/'run.json').read_text('utf8')),folders[True],folders[False])

if __name__=='__main__':
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument('--out',type=Path,default=HERE/'results')
    p.add_argument('--review',action='store_true',help='Ask an operator to review first occurrences in the terminal')
    p.add_argument('--control',action='store_true',help='Matched control in a new pack, same flow without teaching or reusing fixes')
    p.add_argument('--paired',action='store_true',help='Two isolated datapacks, alternate the condition that runs first')
    p.add_argument('--render',action='store_true',help='Re-render a saved run in --out without connecting to Meko')
    p.add_argument('--compare',type=Path,help='Check and include a control run when rendering a benchmark report')
    a=p.parse_args()
    if a.render:render(json.loads((a.out/'run.json').read_text('utf8')),a.out,a.compare)
    elif a.paired:paired(a.out)
    else:execute(a.out,a.review,not a.control)
