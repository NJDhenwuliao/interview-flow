"""Synthetic post fixtures and network boundary tests. No platform/model calls."""
import json
import os
import socket
import unittest
from unittest.mock import patch, Mock

import httpx
from backend.core.errors import ApiError
from backend.modules.link_imports.network import SafeHTTP,public_addresses
from backend.modules.link_imports.parsers import json_value,parse_post
from backend.modules.link_imports.urls import from_share,identify
from backend.modules.link_imports.urls import checked_url
from backend.modules.link_imports.browser_health import PageHealth, ACCESS_DENIED_NOTICE, access_denied_visible
from backend.modules.link_imports.browser import handle_request
from types import SimpleNamespace
from backend.workers.links import child_environment

XHS='0123456789abcdef01234567'


class LinkImportTests(unittest.TestCase):
    def test_xhs_cn_share_link_uses_same_platform_as_legacy_domain(self):
        for domain in ('xhslink.cn','xhslink.com'):
            share=f'小红书Agent方向二面面经 许愿HR面[...] https://{domain}/o/ExampleShare123 先复制这段口令，再去【小红书】打开笔记~'
            link=from_share(share)
            self.assertEqual(link.platform,'xiaohongshu')
            self.assertEqual(link.fetch_url,f'https://{domain}/o/ExampleShare123')
            self.assertIsNone(link.external_id)
            self.assertEqual(checked_url(link.fetch_url,'xiaohongshu',media=True),link.fetch_url)
        self.assertEqual(from_share('http://xhslink.cn/o/ExampleShare123').fetch_url,'https://xhslink.cn/o/ExampleShare123')
        for url in ('https://xhslink.cn.attacker.example/o/Example','https://xhslink.cn@attacker.example/o/Example'):
            with self.assertRaises(ApiError):from_share(url)
        signed=f'https://www.xiaohongshu.com/explore/{XHS}?xsec_token=synthetic-token&xsec_source=pc_share'
        self.assertEqual(from_share(signed).fetch_url,signed)

    def test_xhs_cn_short_link_follows_only_validated_platform_redirects(self):
        requested=[]
        destination=f'https://www.xiaohongshu.com/explore/{XHS}?xsec_token=synthetic-token'
        def respond(request):
            requested.append(str(request.url))
            return httpx.Response(302,headers={'location':destination}) if len(requested)==1 else httpx.Response(200,content=b'synthetic page')
        client=SafeHTTP('xiaohongshu','http://127.0.0.1:1');client.client.close()
        client.client=httpx.Client(transport=httpx.MockTransport(respond),follow_redirects=False)
        try:
            body,final=client.get('https://xhslink.cn/o/ExampleShare123',limit=100)
            self.assertEqual(body,b'synthetic page');self.assertEqual(final,destination)
            self.assertEqual(len(requested),2)
            requested.clear()
            destination='http://127.0.0.1/private'
            with self.assertRaises(ApiError):client.get('https://xhslink.cn/o/ExampleShare123',limit=100)
            self.assertEqual(len(requested),1)
        finally:client.close()

    def test_douyin_streamed_server_data_skips_wrapper_and_keeps_album_with_video_player(self):
        target='1234'
        detail={'awemeId':target,'awemeType':68,'desc':'合成面经','images':[
            {'urlList':['https://p3.douyinpic.com/first.jpg']},
            {'urlList':['https://p3.douyinpic.com/second.jpg']}], 'video':{'playAddr':{}}}
        wrapper={'awemeId':target,'aweme':{'statusCode':0,'detail':detail}}
        # The renderer's outer object repeats the post ID without containing the
        # actual post. Other recommended posts cannot replace the selected one.
        state=['$','$L9',None,wrapper]
        payload=[1,'7:'+json.dumps(state,ensure_ascii=False)+'\n']
        html='<script>self.__pace_f.push('+json.dumps(payload,ensure_ascii=False)+')</script>'
        parsed=parse_post(html,'https://www.douyin.com/note/'+target)
        self.assertEqual(parsed['body'],'合成面经')
        self.assertEqual(parsed['images'],['https://p3.douyinpic.com/first.jpg','https://p3.douyinpic.com/second.jpg'])
        with self.assertRaises(ApiError):parse_post(html,'https://www.douyin.com/note/5678')

    def test_server_stream_is_data_only_and_video_still_requires_phase_two(self):
        video={'awemeId':'1234','awemeType':0,'desc':'合成视频','video':{'playAddr':{}}}
        payload=json.dumps([1,'a:'+json.dumps(video)+'\n'])
        html='<script>self.__pace_f.push('+payload+')</script>'
        with self.assertRaises(ApiError) as raised:parse_post(html,'https://www.douyin.com/note/1234')
        self.assertEqual(raised.exception.code,'LINK_VIDEO_PHASE_TWO')
        malicious='<script>self.__pace_f.push([1, run_untrusted_code()])</script>'
        with self.assertRaises(ApiError):parse_post(malicious,'https://www.douyin.com/note/1234')

    def test_browser_media_loads_through_the_same_destination_checks(self):
        frame=object()
        def attempt(url,kind='media',navigation=False):
            request=SimpleNamespace(url=url,resource_type=kind,frame=frame,is_navigation_request=lambda:navigation)
            route=SimpleNamespace(request=request,continue_=Mock(),abort=Mock())
            handle_request(route,'douyin',frame)
            return route
        allowed=attempt('https://lf9-music-east.douyinstatic.com/audio.mp3')
        allowed.continue_.assert_called_once();allowed.abort.assert_not_called()
        for url in ('https://127.0.0.1/private.mp4','https://douyinstatic.com.attacker.example/a.mp4','file:///private.mp4'):
            denied=attempt(url);denied.abort.assert_called_once();denied.continue_.assert_not_called()
        # A CDN can supply a dependency, but cannot become a top-level page.
        attempt('https://lf9-music-east.douyinstatic.com/audio.mp3','document',True).abort.assert_called_once()

    def test_explicit_platform_denial_is_distinct_from_login_and_requires_visible_notice(self):
        notice='您正在尝试访问的网站存在安全风险，为保护您的抖音账号安全与隐私，已阻止此次访问。'
        self.assertIsNotNone(ACCESS_DENIED_NOTICE.search(notice))
        self.assertIsNone(ACCESS_DENIED_NOTICE.search('二维码已失效，点击刷新。请登录后继续'))
        self.assertIsNone(ACCESS_DENIED_NOTICE.search('为保护账号安全，请完成手机验证码验证'))
        items=SimpleNamespace(count=lambda:1,nth=lambda _:SimpleNamespace(is_visible=lambda:False))
        page=SimpleNamespace(get_by_text=lambda _:items)
        self.assertFalse(access_denied_visible(page))
        items.nth=lambda _:SimpleNamespace(is_visible=lambda:True)
        self.assertTrue(access_denied_visible(page))
    def test_douyin_page_and_login_dependencies_are_allowed_but_not_post_inputs(self):
        for host in ('lf-douyin-pc-web.douyinstatic.com','lf-douyin-pc-web-back.douyinstatic.com',
                     'sf1-cdn-tos.douyinstatic.com','lf-ucenter-web.yhgfb-cn-static.com',
                     'lf-rc1.yhgfb-cn-static.com','lf-rc2.yhgfb-cn-static.com'):
            url=f'https://{host}/app.js'
            self.assertEqual(checked_url(url,'douyin',media=True),url)
            with self.assertRaises(ApiError): checked_url(url,'douyin')
        for host in ('douyinstatic.com.attacker.example','lf-ucenter-web.yhgfb-cn-static.com.attacker.example',
                     'unrelated.yhgfb-cn-static.com','127.0.0.1'):
            with self.assertRaises(ApiError): checked_url(f'https://{host}/app.js','douyin',media=True)

    def test_page_resource_failures_are_not_reported_as_login_and_recovery_clears_them(self):
        health=PageHealth('douyin')
        request=SimpleNamespace(url='https://lf-douyin-pc-web.douyinstatic.com/chunk.js?private=value',resource_type='script')
        health.failure(request)
        self.assertEqual(health.error_code(),'LINK_PAGE_LOAD_FAILED')
        self.assertNotIn('private',str(health.failed))
        health.response(SimpleNamespace(url=request.url,status=200,request=request))
        self.assertEqual(health.error_code(),'LINK_NEEDS_LOGIN')
        health.failure(SimpleNamespace(url='https://lf3-short.ibytedapm.com/analytics.js',resource_type='script'))
        self.assertEqual(health.error_code(),'LINK_NEEDS_LOGIN')
        health.response(SimpleNamespace(url=request.url,status=503,request=request))
        self.assertEqual(health.error_code(),'LINK_PAGE_LOAD_FAILED')
    def test_share_identity_retains_signed_fetch_url_but_hides_tracking(self):
        link=from_share(f'复制看看 https://www.xiaohongshu.com/explore/{XHS}?xsec_token=secret&source=share 。')
        self.assertEqual(link.external_id,XHS)
        self.assertIn('xsec_token=secret',link.fetch_url)
        self.assertNotIn('secret',link.canonical_url)
        self.assertEqual(identify('https://www.douyin.com/note/1234').canonical_url,'https://www.douyin.com/video/1234')
        with self.assertRaises(ApiError):from_share('https://www.nowcoder.com.attacker.example/discuss/1')
        with self.assertRaises(ApiError):from_share('https://www.nowcoder.com/discuss/1 https://www.nowcoder.com/discuss/2')

    def test_text_preserves_code_and_ignores_navigation_comments(self):
        html='<nav>登录</nav><h1>后端面经</h1><div class="post-topic-des"><p>解释事务隔离</p><pre>if x &lt; 2:\n    pass</pre></div><div>评论：广告</div>'
        post=parse_post(html,'https://www.nowcoder.com/discuss/1234')
        self.assertIn('解释事务隔离',post['body']);self.assertIn('if x < 2:\n    pass',post['body'])
        self.assertNotIn('广告',post['body']);self.assertEqual(post['images'],[])

    def test_xhs_exact_note_order_undefined_and_no_fallback_to_recommendations(self):
        note={'title':'面试记录','desc':'这是原帖正文','imageList':[{'urlDefault':f'https://sns-webpic.xhscdn.com/{n}.jpg'} for n in (2,1)]}
        state={'note':{'noteDetailMap':{XHS:{'note':note},'other':{'note':{'desc':'推荐帖'}}}}}
        html='<script>window.__INITIAL_STATE__='+json.dumps(state,ensure_ascii=False)+'</script>'
        post=parse_post(html,f'https://www.xiaohongshu.com/explore/{XHS}')
        self.assertEqual(post['body'],'这是原帖正文');self.assertTrue(post['images'][0].endswith('/2.jpg'))
        self.assertEqual(json_value('{"text":"undefined","missing":undefined}'),{'text':'undefined','missing':None})
        with self.assertRaises(ApiError):parse_post(html,'https://www.xiaohongshu.com/explore/abcdefabcdefabcdefabcdef')

    def test_douyin_album_vs_video_and_budget_never_silently_truncates(self):
        obj={'aweme_id':'1234','desc':'Java一面','images':[{'url_list':['https://p3.douyinpic.com/example.jpg']}]}
        def html():return '<script id="RENDER_DATA">'+__import__('urllib.parse',fromlist=['quote']).quote(json.dumps(obj))+'</script>'
        self.assertEqual(len(parse_post(html(),'https://www.douyin.com/note/1234')['images']),1)
        obj['images']*=11
        with self.assertRaises(ApiError) as raised:parse_post(html(),'https://www.douyin.com/note/1234')
        self.assertEqual(raised.exception.code,'LINK_IMAGE_LIMIT')
        obj['images']=[];obj['video']={'play_addr':{}}
        with self.assertRaises(ApiError) as raised:parse_post(html(),'https://www.douyin.com/video/1234')
        self.assertEqual(raised.exception.code,'LINK_VIDEO_PHASE_TWO')

    def test_login_shell_is_not_a_source_and_images_cannot_point_inside(self):
        with self.assertRaises(ApiError) as raised:parse_post('<title>登录</title><meta property="og:description" content="分享摘要">','https://www.nowcoder.com/discuss/1234')
        self.assertEqual(raised.exception.code,'LINK_NEEDS_LOGIN')
        with self.assertRaises(ApiError):parse_post('<h1>题目</h1><div class="post-topic-des">正文<img src="http://127.0.0.1/private"></div>','https://www.nowcoder.com/discuss/1234')

    def test_mixed_public_private_dns_rejected_and_no_credentials_in_child(self):
        addresses=[(socket.AF_INET,socket.SOCK_STREAM,6,'',('8.8.8.8',443)),(socket.AF_INET,socket.SOCK_STREAM,6,'',('127.0.0.1',443))]
        with patch('socket.getaddrinfo',return_value=addresses),self.assertRaises(ApiError):public_addresses('www.nowcoder.com')
        with patch.dict(os.environ,{'APP_DB_PASSWORD':'secret','WORKER_DB_PASSWORD':'secret','MODEL_ENCRYPTION_KEY':'secret','DASHSCOPE_API_KEY':'secret'}):
            env=child_environment();self.assertFalse(any('secret'==v for v in env.values()))

    def test_redirect_validation_and_cookie_not_forwarded(self):
        requests=[]
        def respond(request):
            requests.append(request)
            if len(requests)==1:return httpx.Response(302,headers={'location':'https://p4.douyinpic.com/new.jpg'})
            return httpx.Response(200,content=b'image')
        client=SafeHTTP('douyin','http://127.0.0.1:1');client.client.close()
        client.client=httpx.Client(transport=httpx.MockTransport(respond),follow_redirects=False)
        try:
            client.get('https://p3.douyinpic.com/image.jpg',limit=100,media=True,headers={'Cookie':'sensitive=1'})
            self.assertIn('cookie',requests[0].headers);self.assertNotIn('cookie',requests[1].headers)
        finally:client.close()
