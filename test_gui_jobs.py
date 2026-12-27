# SPDX-License-Identifier: GPL-3.0-only
import tempfile
import unittest
from pathlib import Path
import bmx
import gui_jobs


class JobTests(unittest.TestCase):
    def setUp(self):
        self.temp=tempfile.TemporaryDirectory()
        self.root=Path(self.temp.name).resolve()
        self.src=self.root/'source';self.src.mkdir()
        self.out=self.root/'archive';self.out.mkdir()
        self.restored=self.root/'restored';self.restored.mkdir()
        self.input=self.src/'данные.bin'
        self.input.write_bytes(b'ABCD'*40000+b'xyz'*100)

    def tearDown(self):
        self.temp.cleanup()

    def test_roundtrip_profiles_and_progress(self):
        for profile in bmx.PROFILES:
            archive=self.out/(profile+'.bmx')
            restored=self.restored/profile
            progress=[]
            gui_jobs.run_job(self.input,archive,'c',profile,lambda a,b:progress.append((a,b)),lambda:False)
            self.assertEqual(progress[-1],(self.input.stat().st_size,self.input.stat().st_size))
            self.assertGreater(len(progress),2)
            gui_jobs.run_job(archive,None,'v',profile,lambda a,b:None,lambda:False)
            gui_jobs.run_job(archive,restored,'d',profile,lambda a,b:None,lambda:False)
            self.assertEqual(restored.read_bytes(),self.input.read_bytes())

    def test_collisions_and_plan(self):
        jobs=gui_jobs.plan([self.input,self.input],'c',self.out)
        self.assertEqual(jobs,[(self.input,self.out/'данные.bin.bmx')])
        jobs[0][1].touch()
        with self.assertRaises(FileExistsError):
            gui_jobs.plan([self.input],'c',self.out)
        other=self.root/'other';other.mkdir()
        duplicate=other/self.input.name;duplicate.touch()
        with self.assertRaises(FileExistsError):
            gui_jobs.plan([self.input,duplicate],'c',self.restored)
        self.assertEqual(gui_jobs.plan([self.input],'v'),[(self.input,None)])

    def test_cancel_removes_partial_output(self):
        target=self.out/'cancel.bmx'
        progress=[]
        with self.assertRaises(gui_jobs.Cancelled):
            gui_jobs.run_job(self.input,target,'c','fast',lambda a,b:progress.append(a),lambda:any(progress))
        self.assertFalse(target.exists())
        self.assertEqual(list(self.out.iterdir()),[])

    def test_corruption(self):
        target=self.out/'bad.bmx'
        gui_jobs.run_job(self.input,target,'c','fast',lambda a,b:None,lambda:False)
        target.write_bytes(target.read_bytes()[:-1])
        with self.assertRaises(ValueError):
            gui_jobs.run_job(target,None,'v','fast',lambda a,b:None,lambda:False)
        restored=self.restored/'bad'
        with self.assertRaises(ValueError):
            gui_jobs.run_job(target,restored,'d','fast',lambda a,b:None,lambda:False)
        self.assertFalse(restored.exists())
        self.assertEqual(list(self.restored.iterdir()),[])


class GuiLayoutTests(unittest.TestCase):
    def test_compact_window_buttons(self):
        try:
            import tkinter as tk
            from gui import App
        except ImportError as error:
            self.skipTest(f'Tk unavailable: {error}')
        try:
            root=tk.Tk()
        except tk.TclError as error:
            self.skipTest(f'Tk display unavailable: {error}')
        try:
            app=App(root)
            root.geometry('720x480')
            root.update()
            for button in (app.start,app.stop,app.add,app.browse):
                self.assertTrue(button.winfo_ismapped())
                self.assertTrue(button.cget('text'))
                self.assertGreaterEqual(button.winfo_rooty(),root.winfo_rooty())
                self.assertLessEqual(button.winfo_rooty()+button.winfo_height(),
                                     root.winfo_rooty()+root.winfo_height())
            app.radios[1].invoke()
            self.assertEqual(app.start.cget('text'),'Распаковать')
            app.set_busy(True)
            self.assertEqual(str(app.start.cget('state')),'disabled')
            self.assertEqual(str(app.stop.cget('state')),'normal')
            app.stop.invoke()
            self.assertTrue(app.cancel.is_set())
        finally:
            root.destroy()


if __name__=='__main__':
    unittest.main()
