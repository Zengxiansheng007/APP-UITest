import base64
import json
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from examples.explore_simulation import make_trial, xml, ROW
from p0 import device
from p0.public import invoke


class LiveAppiumStartTests(unittest.TestCase):
    def test_attribute_wrapper_requires_requested_element_and_attribute(self):
        from p0.explore_entry import PREFIX, payload
        from p0.explore import ObservationGap
        call = dict(tool=PREFIX + 'appium_get_element_attribute', arguments=dict(elementUUID='a1', attribute='text'))
        for literal in ('{"value":"different"}', '["literal"]'):
            self.assertEqual(payload(dict(content=[dict(type='text', text=literal)]), call), literal)
        for element, attribute in [('a1', 'text'), ('a2', 'text'), ('a1', 'hint')]:
            text = f"""elementId '{element}'\nAttribute "{attribute}" of element {element}: 原文 """
            receipt = dict(content=[dict(type='text', text=text)])
            if (element, attribute) == ('a1', 'text'):
                self.assertEqual(payload(receipt, call), '原文 ')
            else:
                with self.assertRaises(ObservationGap):
                    payload(receipt, call)

    def test_start_requires_correlated_identity_and_current_visible_page(self):
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            req = make_trial(root)
            serial, session = 'SIM-01', req['sessionId']
            pilot = dict(device.load_pilot(root), evidence_kind='live')
            def observation(pilot, *, page_source):
                texts = device.visible_texts(page_source, pilot['package'])
                return dict(req['observation'], texts=texts)

            for fault in ('wrong-session', 'wrong-serial', 'conflicting-serial', 'wrong-device', 'wrong-path',
                          'missing-path', 'wrong-platform', 'missing-platform', 'old-token', 'cleanup-error',
                          'hidden', 'wrong-start', 'ready'):
                stored = {}
                def adb(*args):
                    self.assertEqual(args[:2], ('-s', serial))
                    if args[2] == 'push':
                        stored[args[4]] = Path(args[3]).read_bytes()
                    elif args[2:5] == ('shell', 'rm', '-f'):
                        if fault == 'cleanup-error':
                            raise RuntimeError('cleanup interrupted')
                        stored.pop(args[5], None)
                    else:
                        self.fail(args)
                    return b''
                with self.subTest(fault=fault), patch('p0.device.load_pilot', return_value=pilot), patch(
                        'p0.device.observe', side_effect=observation) as observe, patch('p0.device.adb', adb):
                    uri = 'ui://appium-mcp/session-dashboard/' + ('other' if fault == 'wrong-session' else session)
                    dashboard = dict(uri=uri, mimeType='text/html', text='<label>UDID</label>\n'
                                     '<value><code style="font-size: 12px;"><span>' +
                                     ('other' if fault in ('wrong-serial', 'conflicting-serial') else serial) + '</span></code></value>')
                    receipt = dict(content=[dict(type='text', text='ANDROID session created successfully with ID: ' +
                                                 session + '\nPlatform: Android'), dict(type='resource', resource=dashboard)])
                    common = dict(req, evidence_kind='live', session_receipt=receipt)
                    state = invoke('app-explore', common)['result']
                    observe.assert_not_called()
                    def reply(state, text):
                        call = state['next']
                        return invoke('app-explore', dict(common, action='reply', attempt=state['attempt'],
                                      tool=call['tool'], token=call['token'], receipt={'content':[dict(type='text', text=text)]}))['result']
                    info = {'serial': serial} if fault == 'conflicting-serial' else {'androidId':'0123456789abcdef'}
                    state = reply(state, json.dumps(info))
                    if fault in ('wrong-session', 'wrong-serial', 'conflicting-serial'):
                        self.assertEqual((state['status'], state['next']), ('blocked', None))
                        continue
                    call = state['next']
                    self.assertTrue(call['tool'].endswith('__appium_mobile_file'))
                    path = call['arguments']['remotePath']
                    self.assertEqual(call['arguments'], dict(action='pull', sessionId=session, remotePath=path))
                    if fault == 'old-token':
                        stale = invoke('app-explore', dict(common, action='reply', attempt=state['attempt'],
                                       token='old', tool=call['tool'], receipt={}))
                        self.assertEqual(stale['status'], 'invalid')
                        self.assertIn(path, stored)
                        cancelled = invoke('app-explore', dict(common, action='cancel_identity', attempt=state['attempt']))
                        self.assertEqual(cancelled['result']['status'], 'blocked')
                        self.assertFalse(stored)
                        continue
                    data = stored[path]
                    if fault == 'wrong-device':
                        data = bytes([data[0] ^ 1]) + data[1:]  # Preserve length to exercise digest verification.
                    pull = dict(remotePath='other' if fault == 'wrong-path' else path,
                                platform='iOS' if fault == 'wrong-platform' else 'android',
                                contentBase64=base64.b64encode(data).decode())
                    if fault == 'missing-path':
                        del pull['remotePath']
                    if fault == 'missing-platform':
                        del pull['platform']
                    state = reply(state, json.dumps(pull))
                    if fault in ('wrong-device', 'wrong-path', 'missing-path', 'wrong-platform',
                                 'missing-platform', 'cleanup-error'):
                        self.assertEqual((state['status'], state['next']), ('blocked', None))
                        self.assertEqual(bool(stored), fault == 'cleanup-error')
                        if fault == 'wrong-device':
                            self.assertIn('核对文件不一致', state['result']['reason'])
                        continue
                    self.assertFalse(stored)
                    self.assertEqual(state['next']['tool'].split('__')[-1], 'appium_get_page_source')
                    raw = xml(ROW, 'other' if fault == 'wrong-start' else pilot['start_text'])
                    if fault == 'hidden':
                        raw = raw.replace(' bounds=', ' displayed="false" bounds=')
                    state = reply(state, 'Page source retrieved successfully: \n```xml ' + raw + '```')
                    observe.assert_called_once()
                    if fault == 'ready':
                        self.assertEqual(state['next']['tool'].split('__')[-1], 'appium_find_elements')
                    else:
                        self.assertEqual((state['status'], state['next']), ('blocked', None))
                        self.assertEqual(state['result']['action_state'], 'not-sent')
                        for action in ('recheck', 'refine'):
                            bypass = invoke('app-explore', dict(common, attempt=state['attempt'], action=action))
                            self.assertEqual(bypass['status'], 'invalid')

