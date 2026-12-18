import json
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

from ai import Reply
from gamebook.cli import offline
from state_plan import plan_state
from gamebook.compiler import compile_book


class StatePlanTests(unittest.TestCase):
    def test_explicit_plan_and_play_never_generates(self):
        root = Path(__file__).resolve().parents[1]
        with tempfile.TemporaryDirectory() as tmp:
            base = Path(tmp)
            folder = base / "adventures/test"
            (folder/"scenes").mkdir(parents=True)
            label = "If you have the cup, give the man a drink."
            (folder/"scenes/S01.md").write_text(
                f"## S01_start\nYou carry the cup.\n- {label} -> S01_end\n- If you have one silver, pay. -> S01_end\n## S01_end\n**The End**")
            (base/"prompts").mkdir()
            for name in ("state.md", "state_review.md", "items.md"):
                (base/"prompts"/name).write_bytes((root/"prompts"/name).read_bytes())
            from replay_build import EMPTY
            opening = dict(EMPTY, equipment=[{"id": "cup", "label": "Cup"}],
                           quantities=[{"id": "silver", "label": "Silver", "amount": 0}])
            (folder/"brief.md").write_text("A cup and no silver.")
            (folder/"outline.json").write_text(json.dumps(dict(opening=opening, scenes=[{"id":"S01"}])))
            choice = dict(passage="S01_start", target="S01_end", label="wrong", display="Give the man a drink from the cup.",
                          flags={"cup":True})
            spec = dict(choices=[choice])
            with patch("ai.Author.generate") as generate, patch.dict("os.environ", OPENAI_API_KEY="mock"), patch("gamebook.cli.play") as play:
                generate.return_value = Reply(json.dumps(spec))
                offline(base, "test", "play")
                generate.assert_not_called()
                with self.assertRaisesRegex(ValueError,"Invalid parsed choice"):
                    plan_state(base, folder, compile_book(folder)[0])
                self.assertFalse((folder/"state.json").exists())
                spec["choices"] = [dict(choice="S01_start:1", display=choice["display"], flags={"cup":True})]
                spec["choices"].append(dict(choice="S01_start:2", display="Pay.",
                                            quantities={"silver": {"min": 1}}))
                spec["evidence"] = [{"ids": ["S01_start:1", "not-an-id"], "reason": "Cup choice"}]
                generate.return_value = Reply(json.dumps(spec))
                review = {"changes": [], "ambiguous": [
                    "Manual condition.", {"passage": "S01_start", "evidence": ["S01_start:2"],
                                          "reason": "Numeric requirement remains manual."}]}
                generate.side_effect = [Reply(json.dumps(spec)), Reply(json.dumps(review)),
                                        Reply(json.dumps({"cup":"none","silver":"currency"}))]
                plan_state(base, folder, compile_book(folder)[0])
                offline(base,"test","play")
                review_input = json.loads(generate.call_args_list[-2].args[2])
                self.assertEqual(review_input["evidence"][0]["ids"], ["S01_start:1"])
                self.assertIn("not-an-id", review_input["ambiguous"][0])
                saved = (folder/"state.json").read_bytes()
                self.assertEqual(len(json.loads(saved)["choices"]), 2)
                from gamebook.session import GameSession
                session = GameSession(compile_book(folder)[0], folder)
                self.assertEqual(session.view()["choices"], [{"id": "S01_start:1", "text": choice["display"]}])
                offline(base,"test","play")
                self.assertEqual(generate.call_count,4)
                self.assertEqual(play.call_count,3)
                self.assertEqual(saved,(folder/"state.json").read_bytes())

    def test_review_only_adds_missing_guards(self):
        from state_review import apply_review
        prison = Path(__file__).resolve().parents[1] / "adventures/prison"
        if not (prison / "state.json").exists():
            self.skipTest("Prison adventure has no saved state plan")
        book, _ = compile_book(prison)
        spec = json.loads((prison / "state.json").read_bytes())
        choices = {f"{p.id}:{n}": (p.id, c.label, c.target)
                   for p in book.passages.values() for n,c in enumerate(p.choices,1)}
        missing = {"S01_wrist", "S01_search"}
        spec["choices"] = [r for r in spec["choices"]
                           if not (r["passage"] in missing and r["target"] == "S01_voice")]
        additions = [dict(kind="guard", flag="brannoc_dead", value=False, previous=None, passage=key[0], choice=cid,
                          reason="Brannoc must be alive.", evidence=[cid,"S01_brannoc_last"])
                     for cid,key in choices.items() if key[0] in missing and key[2]=="S01_voice"]
        def apply(patch, base=spec):
            return apply_review(base, json.dumps(dict(changes=patch, ambiguous=[])), book, choices)
        updated,_ = apply(additions)
        self.assertEqual(updated["choices"][:-2],spec["choices"])
        self.assertEqual({r["passage"] for r in updated["choices"][-2:]},missing)
        self.assertEqual(apply(additions,updated)[0],updated)
        for bad in [dict(stat="FORTUNE"),dict(label="New"),dict(target="S01_cell")]:
            with self.assertRaises(ValueError):
                apply([{**additions[0],**bad}])
        with self.assertRaisesRegex(ValueError,"conflict"):
            apply([{**additions[0],"value":True}],updated)

    def test_review_compare_and_set_preserves_other_fields(self):
        from state_review import apply_review
        prison = Path(__file__).resolve().parents[1] / "adventures/prison"
        if not (prison / "state.json").exists():
            self.skipTest("Prison adventure has no saved state plan")
        book, _ = compile_book(prison)
        spec = json.loads((prison / "state.json").read_bytes())
        choices = {f"{p.id}:{n}": (p.id, c.label, c.target)
                   for p in book.passages.values() for n, c in enumerate(p.choices, 1)}
        index = next(i for i, r in enumerate(spec["choices"])
                     if r["passage"] == "S01_wrist" and r["target"] == "S01_voice")
        rule = spec["choices"][index]
        cid = next(cid for cid, key in choices.items() if key == (rule["passage"],rule["label"],rule["target"]))
        rule["flags"]["brannoc_dead"] = True
        operation = dict(kind="guard", flag="brannoc_dead", previous=True, value=False,
                         passage="S01_wrist", choice=cid, reason="The reply assumes he is alive.",
                         evidence=[cid,"S01_brannoc_last"])
        raw = json.dumps(dict(changes=[operation], ambiguous=[]))
        updated,_ = apply_review(spec, raw, book, choices)
        rule["flags"]["brannoc_dead"] = False
        self.assertEqual(updated, spec)
        self.assertEqual(apply_review(updated, raw, book, choices)[0], updated)
        raw = json.dumps(dict(changes=[{**operation,"previous":False,"value":None}], ambiguous=[]))
        self.assertEqual(apply_review(updated, raw, book, choices)[0]["choices"][index]["flags"],{})
        self.assertFalse(updated["choices"][index]["flags"]["brannoc_dead"])
