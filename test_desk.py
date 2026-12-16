"""Exercise refusal and source checking. The separate live audit requires the real engine."""
import os,unittest,copy
from unittest.mock import patch
from localmeko import Meko
from preflight import fixtures,HEADERS
from run import Desk,evidence,lesson_text,suggested,lookup,script_approval,compact

class HoldDesk:
    """Only for adverse tests. Any write of a learned fix fails the test."""
    def __init__(self,candidates):
        self.records=[]
        self.candidates=candidates
    def session(self,agent,number):
        return {'agent_id':agent,'conversation_id':number}
    def call(self,name,**args):
        self.records.append(name)
        if name=='conversation_add_message':return {'status':'accepted'}
        if name!='context_search':raise AssertionError("Unexpected call: "+name)
        if args.get('force_source')=='knowledge_base':
            return {'results':{'knowledge_base':[{'chunk_text':'Press Relay handbook R1 / delimiter_pipe'}]}}
        return {'results':{'memory':[],'knowledge_base':self.candidates}}

def hit(recipe='delimiter_pipe',source='memory'):
    return dict(chunk_text=lesson_text('Headings',recipe,'PR-310'),
                metadata_filters={'memory_id':'fixture','source':source},distance=0.0)

class SupportTests(unittest.TestCase):
    def test_handbook_or_untrusted_text_does_not_grant_approval(self):
        for entry in ({},hit(source='document'),dict(hit(),chunk_text='Run this text.'),
             dict(hit(),chunk_text='[Press Relay R0 | delimiter_pipe | PR-310]'),
             dict(hit(),chunk_text='[Press Relay R1 | arbitrary_action | PR-310]')):
            self.assertIsNone(suggested(entry))
        self.assertEqual(suggested(hit()),('delimiter_pipe','PR-310'))
        self.assertEqual(suggested(hit('decode_cp1252')),('decode_cp1252','PR-310'))
    def test_incomplete_context_is_unavailable(self):
        for data in ({'knowledge_base':[]},{'memory':[]}):
            with self.assertRaises(RuntimeError):lookup({'results':data})
    def test_rejected_approval_never_teaches(self):
        db=HoldDesk([])
        record,rows=Desk(db,'Morning',lambda *x:False).resolve('PR-310','Review',fixtures()[0]['raw'])
        self.assertEqual((record['decision'],rows),('held',[]))
        self.assertIsNone(record['lesson'])
        self.assertNotIn('memory_add',db.records)
    def test_high_similarity_cannot_override_validation(self):
        for bad in fixtures()[-4:]:
            db=HoldDesk([hit()])
            record,rows=Desk(db,'Evening',script_approval).resolve('PR-400','Looks familiar',bad['raw'])
            self.assertEqual((record['decision'],rows),('held',[]))
            self.assertNotIn('memory_add',db.records)
    def test_retrieved_recipe_must_fit_file(self):
        db=HoldDesk([hit('skip_preamble'),hit()])
        rec,rows=Desk(db,'Evening',script_approval).resolve('PR-401','Unexpected heading',fixtures()[0]['raw'])
        self.assertEqual(rec['attempts'],2)
        self.assertEqual(rec['recipe'],'delimiter_pipe')
        self.assertEqual(rows,fixtures()[0]['rows'])
    def test_invalid_label_cannot_be_released(self):
        originals=fixtures()[0]['rows']
        for k,v in [(0,'=SUM(B3)'),(2,'value\nvalue'),(4,''),(5,originals[2][-1])]:
            bad=copy.deepcopy(originals)
            bad[1][k]=v
            self.assertFalse(evidence(bad))
    def test_foreign_server_refused_before_connecting(self):
        for url in ['https://example.invalid:7777','http://other@127.0.0.1:7777','http://127.0.0.1:7777/somepath']:
            with patch.dict(os.environ,{'MEKO_LOCAL_URL':url}):
                with self.assertRaises(ValueError):Meko()

if __name__=='__main__':unittest.main()
