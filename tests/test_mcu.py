"""Checks for the characterized replay. Run after make mcu-replay."""
import json
import unittest

from scripts.mcu import DEFAULT, compare_period, fields, read


class Timer(unittest.TestCase):
    def test_registers(self):
        self.assertEqual(compare_period(8e6,4,39999),20000)
        self.assertEqual(compare_period(8e6,8,65535),65536)
        for hz,div,ccr in [(0,1,1),(8e6,3,500),(8e6,1,0),(9400,1,65536)]:
            with self.assertRaises(ValueError):
                compare_period(hz,div,ccr)


@unittest.skipUnless((DEFAULT.parent/'lifecycle/lifecycle.csv').exists(), 'run make mcu-replay')
class Replay(unittest.TestCase):
    def setUp(self):
        self.folder=DEFAULT.parent/'lifecycle'
        self.rows=read(self.folder/'lifecycle.csv')

    def test_duration(self):
        irq=json.loads((DEFAULT/'irq.json').read_text())
        rt=json.loads((DEFAULT/'runtime.json').read_text())
        with self.assertRaises(ValueError):
            fields(DEFAULT,'smclk',2,1,25,1.8,2.6,False,1,'port',False)
        for r in self.rows:
            if r['profile']=='SMCLK-1ms-free':
                continue
            self.assertLessEqual(float(r['init_us']),rt['init'][0]+1e-5)
            self.assertLessEqual(float(r['activate_us']),rt['activate'][0]+1e-5)
            for phase,count in [('restore','returns'),('recovery','resumes')]:
                unit=irq['restore'][0] if phase=='restore' else rt['resume'][0]
                delta=float(r[phase+'_us'])-int(r[count])*unit
                self.assertTrue(-unit-1e-5<=delta<=unit+1e-5)

    def test_counts(self):
        self.assertTrue(any(int(r['coalesced']) for r in self.rows))
        self.assertTrue(any(int(r['resumes']) for r in self.rows))
        for r in self.rows:
            self.assertEqual(int(r['irq']),int(r['timer_irq']))
            self.assertEqual(int(r['adc_irq']),0)
            if r['source']=='ta0-wkup':
                self.assertEqual(int(r['pending_irq']),0)
            self.assertEqual(int(r['compares']),sum(int(r[k]) for k in ('irq','dropped','coalesced')))

    def test_normalization(self):
        for task in read(self.folder/'mcu_tasks.csv'):
            if task['profile']=='Hades':
                self.assertEqual(int(task['irq']),0)
                continue
            pair=[r for r in self.rows if r['profile']==task['profile'] and r['task']==task['task']]
            self.assertEqual(len(pair),2)
            n=sum(int(r['completed']) for r in pair)
            self.assertEqual(int(task['completed']),n)
            if n:
                self.assertAlmostEqual(float(task['irq_per_task']),sum(int(r['irq']) for r in pair)/n)
            else:
                for field in ('throughput','efficiency','irq_per_task'):
                    self.assertEqual(task[field],'')


if __name__=='__main__':
    unittest.main()
