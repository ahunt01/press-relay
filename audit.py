"""Verify outputs from two real runs independently against the labelled test fixtures."""
from pathlib import Path
import json,hashlib,csv,statistics,math,sys,collections
from preflight import fixtures,HEADERS,RECIPES

def require(test,message):
    if not test:raise ValueError(message)

def verify(folder,share):
    folder=Path(folder)
    run=json.loads((folder/'run.json').read_text('utf8'))
    cases=run['cases']
    gold=fixtures()
    ordered=[gold[j*6+i] for i in range(6) for j in range(6)]+gold[36:]
    require(run['sharing']==share and run['approval']=='fixture','Wrong benchmark mode')
    require(len(cases)==len(ordered)==40,'Incomplete ticket stream')
    require(len({c['conversation'] for c in cases})==40,'Conversations must be distinct')
    require(set(run['documents'])==set(RECIPES) and min(run['documents'].values())>=1,'Missing guide')
    stats=collections.Counter(t['tool'] for t in run['tools'])
    require(stats['conversation_add_message']==40 and stats['context_search']>=41,'Missing search or history')
    require(stats['knowledgebase_upload_file']==len(RECIPES),'No guide ingestion evidence')
    indexed={}
    proofs=set()
    for i,(c,g) in enumerate(zip(cases,ordered)):
        error=c['id']
        require(c['id']=='PR-'+str(i+310) and c['inputDigest']==hashlib.sha256(g['raw']).hexdigest(),error+' input')
        require(c['subject']==g['subject'] and c['family']==g['family'],error+' question')
        require(c['recipe']==g['expected'] and c['correct'],error+' wrong repair')
        require(c['steps']==len(c['events']) and c['events'][1]['name']=='Search Meko',error+' order')
        require(c['ms']>0 and abs(c['ms']-sum(e['ms'] for e in c['events']))<2,error+' timing')
        require(c['tokens']==math.ceil(c['contextCharacters']/4),error+' estimate')
        if not g['rows']:
            require(c['decision']=='held' and not any(c[k] for k in ['source','lesson','proof','rows','sample']),error+' invalid release')
            continue
        proof=folder/'proofs'/(c['id']+'.csv')
        proofs.add(proof.name)
        require(hashlib.sha256(proof.read_bytes()).hexdigest()==c['proof'],error+' proof digest')
        with proof.open('r',encoding='utf8',newline='') as stream:
            rows=list(csv.reader(stream,strict=True))
        require(rows==g['rows'] and rows[0]==HEADERS and len(rows)-1==c['rows'],error+' row conservation')
        require(c['sample']==rows[1],error+' sample')
        if c['decision']=='approved':
            require(not c['source'] and c['attempts']==6,error+' initial approval')
            if share:
                require(c['lesson'] and c['lesson'] not in indexed,error+' duplicate lesson')
                indexed[c['lesson']]=c
        elif c['decision']=='reused':
            old=indexed.get(c['lesson'])
            require(share and old and old['id']==c['source'] and old['recipe']==c['recipe'],error+' missing source')
            require(old['agent']!=c['agent'] and old['conversation']!=c['conversation'],error+' self reuse')
            require(old['inputDigest']!=c['inputDigest'] and c['promotedMatches'] and c['score'] is not None,error+' no retrieval')
        else:raise ValueError(error+' unknown decision')
    require({p.name for p in (folder/'proofs').iterdir()}==proofs,'Unexpected proof')
    require(stats['memory_add']==stats['memory_promote']==len(indexed),'Wrong number of writes')
    for name,items in [('first',cases[:6]),('repeat',cases[6:36])]:
        for key,value in run['metrics'][name].items():
            require(round(statistics.median(c[key] for c in items),2)==value,'Wrong '+name+' '+key)
    require(run['metrics']['correct']==40 and run['metrics']['total']==40 and run['metrics']['holds']==4,'Wrong summary counts')
    require(sum(c['decision']=='reused' for c in cases)==run['metrics']['reused'],'Wrong reuse count')
    return run

def compare(share,control):
    with_memory=verify(share,True)
    without=verify(control,False)
    require(with_memory.get('design')==without.get('design'),'Unmatched designs')
    for i,(a,b) in enumerate(zip(with_memory['cases'],without['cases'])):
        require(all(a[k]==b[k] for k in ['id','inputDigest','proof','recipe']),'Unmatched pair')
        if with_memory.get('design')=='paired':
            first=1+(i+i//6)%2
            require(a['positionInPair']==first and b['positionInPair']==3-first,'Unexpected execution order')
            require(not b['promotedMatches'],'Unexpected shared fix in the isolated control')
    report={'resolved':36,'held':4,'distinct_inputs':len(set(c['inputDigest'] for c in with_memory['cases'])),
        'reused':with_memory['metrics']['reused'],'labels_checked':sum(c['rows'] for c in with_memory['cases']),
        'first':with_memory['metrics']['first'],'shared_repeat':with_memory['metrics']['repeat'],
        'control_repeat':without['metrics']['repeat'],
        'faster_pairs':sum(x['ms']<y['ms'] for x,y in zip(with_memory['cases'][6:36],without['cases'][6:36]))}
    if with_memory.get('design')=='paired':
        require(sum(c['positionInPair']==1 for c in with_memory['cases'][6:36])==15,'Unbalanced repeats')
        report['shared_first_pairs']=15
    print(json.dumps(report,indent=2))
    return report
if __name__=='__main__':
    if len(sys.argv)!=3:raise SystemExit('Usage: python3 audit.py SHARED_FOLDER CONTROL_FOLDER')
    compare(*sys.argv[1:])
