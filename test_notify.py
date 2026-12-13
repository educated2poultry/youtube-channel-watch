import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch
from watch import Monitor

class DeliveryTests(unittest.TestCase):
    def test_delivery_persists_and_does_not_repeat(self):
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory)/'watch-data.json'
            monitor = Monitor(path)
            monitor.state['alerts'] = [{'id': 'one'}]
            with patch('notify.configured', return_value=True), patch('notify.send_alerts') as send:
                monitor.deliver()
                monitor.deliver()
                self.assertEqual(send.call_count, 1)
            self.assertTrue(Monitor(path).state['alerts'][0]['email_sent_at'])
    def test_failure_is_retained_for_retry_without_secret_logging(self):
        with tempfile.TemporaryDirectory() as directory:
            monitor = Monitor(Path(directory)/'watch-data.json')
            monitor.state['alerts'] = [{'id': 'one'}]
            with patch('notify.configured', return_value=True), patch('notify.send_alerts', side_effect=RuntimeError('secret')) as send:
                monitor.deliver()
                monitor.deliver()
                self.assertEqual(send.call_count, 1)
            self.assertNotIn('email_sent_at', monitor.state['alerts'][0])
            self.assertNotIn('secret', monitor.state['delivery_status'])
            self.assertGreater(monitor.state['delivery_retry_at'], 0)
    def test_unconfigured_sends_nothing(self):
        with tempfile.TemporaryDirectory() as directory:
            monitor = Monitor(Path(directory)/'watch-data.json')
            monitor.state['alerts'] = [{'id':'one'}]
            with patch('notify.configured', return_value=False), patch('notify.send_alerts') as send:
                monitor.deliver()
                send.assert_not_called()

if __name__ == '__main__': unittest.main()
