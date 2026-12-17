import json
from pathlib import Path
import shutil
import subprocess
import sys
import os
import re
import tempfile
import unittest

from gamebook.compiler import compile_book
from gamebook.player import play
from gamebook.state import Sheet

SOURCE = Path(__file__).resolve().parents[1] / "adventures/tooth"


class StatefulTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.folder = Path(tmp.name)
        shutil.copytree(SOURCE / "scenes", self.folder / "scenes")
        shutil.copyfile(SOURCE / "state.json", self.folder / "state.json")
        self.book = compile_book(self.folder)[0]

    def route(self, commands):
        pages = []
        lines = []
        commands = iter(commands)
        def ask(prompt):
            pages.append(lines.copy())
            lines.clear()
            return next(commands)
        play(self.book,self.folder, True, ask, lines.append)
        return pages

    def test_real_shrine_first_back_save_and_resume(self):
        pages = self.route(["2","1","99","s","q"])
        self.assertIn("Notes: none", pages[1])
        self.assertTrue(any("Never carry a red light" in s for s in pages[2] if s.startswith("Notes:")))
        menu = [s for s in pages[2] if s[:1].isdigit()]
        self.assertEqual(len(menu),1)
        self.assertEqual(menu, ["1. Take the abbey\u2019s letter to his shop."])
        self.assertIn("displayed options",pages[3][0])
        pages = self.route(["y","1","b","b","q"])
        self.assertIn("S01_shop",pages[2][0])
        self.assertNotIn("promise",next(s for s in pages[2] if s.startswith("Equipment:")))
        self.assertIn("Notes: none",pages[-1])

    def test_real_venn_first_and_filtered_numbers(self):
        pages = self.route(["1","1","1","1","1","1","2","q"])
        self.assertEqual([s[:2] for s in pages[5] if s[:1].isdigit()],["1.","2."])
        self.assertIn("1. Return to the street.", "\n".join(pages[5]))
        self.assertIn("1. Walk a little", "\n".join(pages[6]))
        self.assertIn("S01_inn_door", pages[-1][0])

    def test_pending_and_choice_effects(self):
        folder=self.folder
        manuscript=folder/"scenes"
        for p in manuscript.glob("*.md"):
            p.unlink()
        (manuscript/"S01.md").write_text("## S01_start\n- Stay. -> S01_start\n- Go. -> S02_start")
        spec=dict(start=dict(flags={},quantities={"Copper":0}),equipment={},notes={},
                  entries={"S01_start":{"once":True,"add":{"Copper":1}}},
                  choices=[dict(passage="S01_start",label="Go.",target="S02_start",
                                effect={"flags":{"paid":True},"add":{"Copper":-1}})])
        meta=folder/"state.json"
        meta.write_text(json.dumps(spec))
        self.book=compile_book(folder)[0]
        self.route(["1","42","2","q"])
        progress=folder/"saves/progress.json"
        data=json.loads(progress.read_bytes())
        self.assertEqual(data["automatic"]["state"]["stats"]["Copper"],0)
        (manuscript/"S02.md").write_text("## S02_start\nHome.\n**The End**")
        spec["entries"]["S02_start"]={"add":{"Copper":5}}
        meta.write_text(json.dumps(spec))
        self.book=compile_book(folder)[0]
        pages=self.route(["y","b","q"])
        self.assertIn("Copper: 5","\n".join(pages[1]))
        self.assertIn("Copper: 1","\n".join(pages[2]))
        del data["automatic"]
        progress.write_text(json.dumps(data))
        pages=self.route(["y","r","y","q"])
        self.assertIn("manual mode","\n".join(pages[1]))
        self.assertIn("Copper: 1","\n".join(pages[-1]))

    def test_cli_shrine_menus(self):
        root = self.folder / "cli"
        root.mkdir()
        shutil.copy(SOURCE.parents[1] / "main.py", root)
        shutil.copytree(SOURCE.parents[1] / "gamebook", root / "gamebook")
        book = root / "adventures/tooth"
        shutil.copytree(self.folder / "scenes", book / "scenes")
        shutil.copy(SOURCE / "state.json", book)
        def run_cli(commands):
            result = subprocess.run([sys.executable, "-B", "main.py", "--adventure", "tooth", "--play", "--debug"],
                                    cwd=root, input="\n".join(commands)+"\n", capture_output=True, check=True,
                                    encoding="utf-8", env={**os.environ,"PYTHONIOENCODING":"utf-8"})
            parts = re.split(r"\[(S\d+_\w+) scenes/[^\]]+\]",result.stdout)[1:]
            return list(zip(parts[::2],parts[1::2]))

        def menu(text):
            return re.findall(r"^\d+\. .+$",text,re.M)

        street = "Walk a little way up the mine road and see whether there is work."
        inn = "Go to the Crooked Pick for warmth and supper."
        for number,shrine in [("1","S01_carving"),("2","S01_shrine_woman")]:
            pages = run_cli(["2",number,"1","q"])
            self.assertEqual(pages[-2][0],shrine)
            self.assertEqual(menu(pages[-2][1]),["1. Take the abbey\u2019s letter to his shop."])
            self.assertEqual(pages[-1][0],"S01_shop")
            for negotiation,exit_choice in [("1","1"),("2","2"),("3","1")]:
                pages = run_cli(["1",negotiation,exit_choice,"1",number,"s","q"])
                self.assertEqual(pages[3][0],"S01_square")
                self.assertEqual(menu(pages[3][1]),["1. Look inside the shrine.","2. "+street,"3. "+inn])
                pages = run_cli(["y","1","b","2","q"])
                self.assertEqual(pages[0][0],shrine)
                self.assertRegex(pages[0][1],r"Equipment: [^\n]*Venn's written promise")
                self.assertEqual(menu(pages[0][1]),["1. Return to the street.","2. Go straight to the inn."])
                self.assertEqual(pages[1][0],"S01_square")
                self.assertEqual(menu(pages[1][1]),["1. "+street,"2. "+inn])
                self.assertEqual(pages[-1][0],"S01_inn_door")
                (book/"saves/progress.json").unlink()

    def test_prison_return_after_brannocs_death(self):
        from gamebook.state import Sheet
        prison = SOURCE.parent / "prison"
        if not (prison / "state.json").exists():
            self.skipTest("Prison adventure has no saved state plan")
        book, _ = compile_book(prison)
        sheet = Sheet(book, prison / "state.json")
        def targets(pid):
            return [c.target for c, _ in sheet.options(book.passages[pid], [])]
        self.assertIn("S01_voice", targets("S01_wrist"))
        for pid in ("S01_search", "S01_jug", "S01_water", "S01_brannoc_last"):
            sheet.enter(pid)
        self.assertEqual(sheet.state["stats"]["FORTUNE"], 9)
        self.assertEqual(targets("S01_wrist"), ["S01_search", "S01_cell"])
        for pid in book.passages:
            self.assertFalse(set(targets(pid)) & {"S01_voice","S01_water","S01_door","S01_brannoc","S01_brannoc_last"})

    def test_prison_actual_menus_including_resumed_death(self):
        prison = SOURCE.parent / "prison"
        if not (prison / "state.json").exists():
            self.skipTest("Prison adventure has no saved state plan")
        shutil.rmtree(self.folder / "scenes")
        shutil.copytree(prison / "scenes", self.folder / "scenes")
        shutil.copy(prison / "state.json", self.folder)
        self.book = compile_book(self.folder)[0]
        routes = [[ "3","3"],["3"],["4"]]
        live = ["Call softly.", "Call to the neighbouring prisoner.", "Call softly to the neighbouring prisoner."]
        def menu(page):
            return [line.split(". ",1)[1] for line in page if re.match(r"^\d+\. ",line)]
        for route, label in zip(routes,live):
            self.assertIn(label,menu(self.route(route+["q"])[-1]))
        # Search, fetch jug, give water, hear Brannoc's last words, return to the cell.
        dead = ["4","1","1","1","1"]
        pages = self.route(dead+["s","q"])
        self.assertIn("Brannoc is dead", "\n".join(pages[-2]))
        for route,label in zip([[],["2"],["3"]],live):
            pages = self.route(["y",*route,"q"])
            self.assertNotIn(label,menu(pages[-1]))
            self.assertFalse(any("Brannoc" in line or "prisoner" in line for line in menu(pages[-1])))

    def test_prison_keys_pickup_and_numbered_returns(self):
        prison = SOURCE.parent / "prison"
        if not (prison / "state.json").exists():
            self.skipTest("Prison adventure has no saved state plan")
        shutil.rmtree(self.folder / "scenes")
        shutil.copytree(prison / "scenes", self.folder / "scenes")
        shutil.copy(prison / "state.json", self.folder)
        self.book = compile_book(self.folder)[0]
        sheet = Sheet(self.book, self.folder / "state.json")
        save = self.folder / "saves/progress.json"
        save.parent.mkdir()

        def resume(pid, flags):
            sheet.reset()
            sheet.state["flags"].update(flags)
            save.write_text(json.dumps(dict(current=pid, history=[], pending=None,
                                            automatic=dict(state=sheet.state, back=[]))))

        def targets(pid):
            return [choice.target for choice, _ in sheet.options(self.book.passages[pid], [])]

        for keys in ((), ("gaolers_keys",), ("north_cell_key",), ("gaolers_keys", "north_cell_key")):
            sheet.reset()
            sheet.state["flags"].update(dict.fromkeys(keys,True))
            for who in ("pell", "nessa"):
                self.assertEqual("S03_free_" + who in targets("S03_cells"), bool(keys))
        self.assertIn("S03_ledger",targets("S03_pack"))

        resume("S03_guardroom",{})
        self.assertEqual(self.route(["y","q"])[-1].count("T record an optional pickup"),1)
        pages = self.route(["y","t","y","3","4","1","s","q"])
        self.assertIn("S03_free_nessa",pages[5][0])
        self.assertIn("S03_cells",pages[6][0])
        self.assertIn("2. Unlock Pell's cell.",pages[6])
        self.assertFalse(any("Unlock Nessa" in line for line in pages[6]))
        pages = self.route(["y","b","q"])
        self.assertIn("S03_free_nessa", pages[-1][0])
        self.assertIn("1. Return to the other cells.",pages[-1])
        # One vessel and seven vessels take the same route but leave different possessions.
        for six in (False, True):
            resume("S15_trough",{"own_blood":True,"six_blood_vessels":six})
            pages = self.route(["y","1","q"])
            self.assertIn("S15_release_self",pages[-1][0])
            self.assertEqual(any("Six pledged blood vessels" in line for line in pages[-1]
                                 if line.startswith("Equipment:")),six)
            self.assertEqual(any("Return the remaining vessels." in line for line in pages[-1]
                                 if re.match(r"^\d+\.",line)),six)
