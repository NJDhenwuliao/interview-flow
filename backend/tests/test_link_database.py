"""Rollback-only synthetic PostgreSQL checks; no real posts or model calls."""
import json
import os
import unittest
from uuid import uuid4
from sqlalchemy import text
from sqlalchemy.exc import DBAPIError
from backend.tests import test_extraction_database as fixture
from backend.modules.link_imports.service import LinkImportService
from backend.modules.link_imports.schemas import LinkCreate,LinkAction
from backend.modules.model_configs.schemas import ModelInput


@unittest.skipUnless(os.getenv('INTERVIEWFLOW_DB_TEST')=='1','Opt-in synthetic PostgreSQL')
class LinkDatabaseTests(unittest.TestCase):
    setUp=fixture.ExtractionDatabaseTests.setUp
    worker=fixture.ExtractionDatabaseTests.worker
    assert_status=fixture.ExtractionDatabaseTests.assert_status

    def setup_link(self,url='https://www.nowcoder.com/discuss/987654321'):
        self.service=LinkImportService(self.db,self.models.gateway.vault)
        key=uuid4();payload=LinkCreate(share_text=url,authorization_ack=True,mode='review')
        job=self.service.create(self.ta,payload,key)
        self.assertEqual(self.service.create(self.ta,payload,key),job)
        return job

    def finish_link(self,claim,body='这是合成面经：请解释数据库索引。',assets=None,error=None):
        post={'title':'合成链接面经','body':body,'canonical_url':'https://www.nowcoder.com/discuss/987654321','external_id':'987654321','image_count':len(assets or [])}
        return self.worker('SELECT app.link_finish(:id,:lease,CAST(:post AS jsonb),CAST(:assets AS jsonb),:error)',
            {'id':claim['id'],'lease':claim['lease'],'post':json.dumps(post),'assets':json.dumps(assets or []),'error':error})

    def test_text_handoff_is_private_and_duplicate_has_no_second_model_job(self):
        self.setup_link();self.assertEqual(self.service.list(self.tb)['items'],[])
        claim=self.worker('SELECT app.link_claim()');self.assertNotIn('api_key',claim)
        with self.assertRaises(DBAPIError),self.c.begin_nested():self.worker('SELECT * FROM app.link_imports')
        self.assertTrue(self.finish_link(claim)['accepted'])
        self.assertFalse(self.finish_link(claim)['accepted'])
        job=self.service.list(self.ta)['items'][0]
        source=self.sources.detail(self.ta,job['document_id'])
        self.assertEqual(source['source_platform'],'nowcoder');self.assertEqual(source['source_type'],'permitted_web')
        self.assertEqual(job['extraction_status'],'queued')
        self.assert_status(404,lambda:self.sources.detail(self.tb,job['document_id']))
        again=self.service.create(self.ta,LinkCreate(share_text='https://www.nowcoder.com/discuss/987654321?from=share',authorization_ack=True),uuid4())
        self.assertEqual(str(again['id']),str(job['id']))
        self.assertEqual(self.c.scalar(text('SELECT count(*) FROM app.extraction_jobs WHERE document_id=:id'),{'id':job['document_id']}),1)
        self.sources.remove(self.ta,source['id'],source['row_version'])
        self.assertEqual(self.service.list(self.ta)['items'][0]['status'],'cancelled')

    def test_login_cancel_lease_and_wrong_owner(self):
        job=self.setup_link();claim=self.worker('SELECT app.link_claim()')
        self.assertTrue(self.finish_link(claim,error='LINK_NEEDS_LOGIN')['accepted'])
        current=self.service.list(self.ta)['items'][0]
        self.assertEqual(current['status'],'waiting_login')
        self.assert_status(404,lambda:self.service.action(self.tb,job['id'],LinkAction(action='connect',row_version=current['row_version'])))
        self.service.action(self.ta,job['id'],LinkAction(action='connect',row_version=current['row_version']))
        next_claim=self.worker('SELECT app.link_claim()');self.assertTrue(next_claim['interactive'])
        current=self.service.list(self.ta)['items'][0]
        self.service.action(self.ta,job['id'],LinkAction(action='cancel',row_version=current['row_version']))
        self.assertFalse(self.finish_link(next_claim)['accepted'])
        self.assertEqual(self.c.scalar(text('SELECT count(*) FROM app.extraction_jobs')),0)

    def test_image_handoff_preserves_order_and_metadata_after_ocr(self):
        vision=self.models.save(self.ta,ModelInput(name='合成视觉',purpose='vision',provider='openai_compatible',base_url='https://api.example.com/v1',model='fake-vision',api_key='offline-key',is_default=True))
        self.setup_link();claim=self.worker('SELECT app.link_claim()')
        assets=[{'object_key':f'{uuid4().hex}/original.bin','display_key':f'{uuid4().hex}/display.jpg','mime_type':'image/png','byte_size':20,'sha256':f'fake-{n}','width':100,'height':100} for n in range(2)]
        self.assertTrue(self.finish_link(claim,assets=assets)['keep_assets'])
        job=self.service.list(self.ta)['items'][0]
        self.assertIsNotNone(job['image_import_id'])
        alias=self.service.create(self.ta,LinkCreate(share_text='https://www.nowcoder.com/discuss/111111111',authorization_ack=True),uuid4())
        alias_claim=self.worker('SELECT app.link_claim()')
        self.assertFalse(self.finish_link(alias_claim,assets=assets)['keep_assets'])
        duplicate=next(x for x in self.service.list(self.ta)['items'] if str(x['id'])==str(alias['id']))
        self.assertEqual(duplicate['status'],'duplicate')
        self.assertEqual(duplicate['image_import_id'],job['image_import_id'])
        for n in range(2):
            image=self.worker('SELECT app.claim_image_recognition()')
            self.assertEqual(image['display_key'],assets[n]['display_key'])
            self.worker("SELECT app.finish_image_recognition(:id,:lease,CAST(:data AS jsonb),'{}',NULL)",
                {'id':image['id'],'lease':image['lease_token'],'data':json.dumps({'schema_version':1,'text':f'合成问题 {n}：解释索引','warnings':[]})})
        job=self.service.list(self.ta)['items'][0]
        source=self.sources.detail(self.ta,job['document_id'])
        self.assertEqual(source['source_platform'],'nowcoder');self.assertIn('合成问题 0',source['raw_text'])
        self.assertEqual(job['extraction_status'],'queued')
        self.assertEqual(self.c.scalar(text('SELECT count(*) FROM app.document_asset_links WHERE document_version_id=:id'),{'id':self.c.scalar(text('SELECT current_version_id FROM app.documents WHERE id=:id'),{'id':source['id']})}),2)

    def test_expired_acquisition_resumes_but_changed_config_never_dispatches(self):
        self.setup_link();claim=self.worker('SELECT app.link_claim()')
        self.c.execute(text("UPDATE app.link_imports SET lease_until=now()-interval '1 second' WHERE id=:id"),{'id':claim['id']})
        new=self.worker('SELECT app.link_claim()');self.assertNotEqual(claim['lease'],new['lease'])
        self.c.execute(text('UPDATE app.model_configs SET row_version=row_version+1 WHERE id=:id'),{'id':self.model['id']})
        self.assertFalse(self.finish_link(new)['keep_assets'])
        self.assertEqual(self.service.list(self.ta)['items'][0]['error_code'],'SOURCE_OR_CONFIG_CHANGED')

    def test_clear_login_is_user_platform_scoped_and_keeps_sources(self):
        self.setup_link();claim=self.worker('SELECT app.link_claim()');self.finish_link(claim)
        job=self.service.list(self.ta)['items'][0]
        self.service.action(self.ta,job['id'],LinkAction(action='disconnect',row_version=job['row_version']))
        clear=self.worker('SELECT app.link_claim()');self.assertTrue(clear['clear'])
        self.finish_link(clear)
        self.assertFalse(self.service.list(self.ta)['items'][0]['clear_requested'])
        self.assertEqual(self.sources.detail(self.ta,job['document_id'])['title'],'合成链接面经')
