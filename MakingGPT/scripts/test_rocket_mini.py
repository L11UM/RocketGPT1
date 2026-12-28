import random
import re
import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "rocket_mini"))
import mini


def dolly(count=240):
    towns = [f"Town{chr(97 + i % 26)}{chr(97 + i // 26)}ville" for i in range(count)]
    things = [("bridge", "opened", "mayor"), ("theatre", "restored", "architect"), ("orchard", "planted", "farmers"), ("lighthouse", "extended", "engineers"), ("railway", "electrified", "ministry")]
    pick = lambda i: things[i % len(things)]
    return [{
        "instruction": f"Which year was the {pick(i)[0]} in {town} {pick(i)[1]}?",
        "context": f"{town} is a river settlement. " + "It is known for markets and gardens that draw visitors each summer. " * 5 + f"The {town} {pick(i)[0]} was {pick(i)[1]} in {1700 + i} by the {pick(i)[2]}.",
        "response": f"The {town} {pick(i)[0]} was {pick(i)[1]} in {1700 + i}.",
        "category": "closed_qa",
    } for i, town in enumerate(towns)] + [{
        "instruction": f"Write a short poem about subject number {i}.", "context": "", "response": "A calm line about the evening sky. " * 6, "category": "creative_writing",
    } for i in range(60)]


def oasst(count=80):
    rows = []
    good = {"name": ["quality", "spam"], "value": [0.9, 0.0]}
    base = {"lang": "en", "deleted": False, "review_result": True, "synthetic": False, "labels": good}
    for i in range(count):
        rows.append({**base, "message_id": f"p{i}", "parent_id": None, "message_tree_id": f"t{i}", "role": "prompter", "rank": None, "text": f"How do I plan week {i}?"})
        rows.append({**base, "message_id": f"a{i}", "parent_id": f"p{i}", "message_tree_id": f"t{i}", "role": "assistant", "rank": 0, "text": "List your fixed plans first, then add one or two goals for each day."})
        rows.append({**base, "message_id": f"b{i}", "parent_id": f"p{i}", "message_tree_id": f"t{i}", "role": "assistant", "rank": 1, "text": "This reply was ranked lower and should never be used for training."})
        rows.append({**base, "message_id": f"c{i}", "parent_id": f"p{i}", "message_tree_id": f"t{i}", "role": "assistant", "rank": 0, "text": "I am Open Assistant, a language model, and I can help you plan the week."})
    return rows


def squad(count=120, start=0):
    return [{
        "title": f"Town {i % 7}", "question": f"How many windows does mill {i} have?",
        "context": f"Mill {i} stands beside the canal. " + "Its brick walls were cleaned and repaired by volunteers over several long summers. " * 4 + f"Mill {i} has {i + 200} windows.",
        "answers": {"text": [] if i % 3 == 0 else [str(i + 200)], "answer_start": []},
    } for i in range(start, start + count)]


def gsm(count=30, start=0):
    return [{"question": f"Ann has {i} pens and buys 1,000 more. How many now?", "answer": f"She has {i}+1000=<<{i}+1000={i + 1000}>>{i + 1000}.\n#### {i + 1000:,}"} for i in range(start, start + count)]


class BuildData(unittest.TestCase):
    def setUp(self):
        self.train, self.test = mini.build(dolly(), oasst(), [], squad(), squad(30, 500), gsm(), gsm(5, 500), about=mini.about_us(Path(mini.HERE).parent / "data"))

    def test_citation_points_at_the_passage_with_the_answer(self):
        seen = 0
        for row in self.train:
            if row["kind"] != "grounded":
                continue
            self.assertNotIn("spans", row)
            prompt, reply = row["messages"][1]["content"], row["messages"][-1]["content"]
            number = int(re.search(r"\[(\d)\]\.$", reply).group(1))
            passage = re.search(rf"\[{number}\] (.*)", prompt).group(1)
            self.assertIn(re.search(r"Town\w+", reply).group(0), passage)
            seen += 1
        self.assertGreater(seen, 100)

    def test_unanswerable_questions_really_lack_the_answer(self):
        rows = [r for r in self.train + self.test if r["kind"] == "unanswerable"]
        self.assertGreater(len(rows), 20)
        for row in rows:
            sources, question = row["messages"][1]["content"].split("\n\nQuestion: ")
            if "Town" not in question:
                continue
            self.assertNotIn(re.search(r"Town\w+", question).group(0), sources)
            self.assertEqual(row["messages"][-1]["content"], mini.NO_ANSWER)

    def test_facts_and_math_carry_what_is_needed_to_mark_them(self):
        facts = [r for r in self.train if r["kind"] == "facts"]
        sums = [r for r in self.train if r["kind"] == "math"]
        self.assertTrue(facts and sums)
        for row in facts + sums:
            self.assertIsNotNone(mini.proven(row, row["messages"][-1]["content"]), row)
        self.assertNotIn("<<", sums[0]["messages"][-1]["content"])

    def test_only_the_best_ranked_human_replies_are_used(self):
        text = " ".join(m["content"] for r in self.train for m in r["messages"][1:])
        self.assertIn("List your fixed plans first", text)
        self.assertNotIn("ranked lower", text)
        self.assertNotIn("Open Assistant", text)

    def test_no_test_question_is_in_training(self):
        ask = lambda row: row["messages"][-2]["content"].split("Question: ")[-1]
        self.assertFalse({ask(r) for r in self.train} & {ask(r) for r in self.test})
        self.assertTrue(self.test)


    def test_the_model_learns_what_rocketgpt_says_about_itself(self):
        trained = [r for r in self.train if r["kind"] == "about"]
        held = [r for r in self.test if r["kind"] == "about"]
        self.assertEqual(len(held), 11)
        self.assertLessEqual({r["messages"][-1]["content"] for r in held}, {r["messages"][-1]["content"] for r in trained})
        self.assertEqual(mini.grade(held, [r["messages"][-1]["content"] for r in held])[mini.ABOUT], 100.0)


class Practice(unittest.TestCase):
    def test_only_answers_that_prove_right_are_kept(self):
        fact = {"kind": "facts", "right": 2, "spans": ["1901"], "messages": []}
        self.assertIsNotNone(mini.proven(fact, "The bridge opened in 1901 [2]."))
        for wrong in ["The bridge opened in 1901 [1].", "The bridge opened in 1901.", "It opened in 1950 [2].", "It opened in 19012 [2].", "The sources do not say [2]."]:
            self.assertIsNone(mini.proven(fact, wrong), wrong)
        missing = {"kind": "unanswerable", "messages": []}
        self.assertIsNotNone(mini.proven(missing, "The sources do not mention when it opened."))
        self.assertIsNone(mini.proven(missing, "It opened in 1901 [1]."))
        problem = {"kind": "math", "number": "1200", "messages": []}
        self.assertIsNotNone(mini.proven(problem, "3 x 400 = 1200, so the total is $1,200."))
        self.assertIsNone(mini.proven(problem, "The total is 1,300."))

    def test_lessons_use_proven_answers_and_skip_unproven_math(self):
        rows = [{"kind": k, "messages": [{"role": "user", "content": k}, {"role": "assistant", "content": "person"}]} for k in ("facts", "math", "math", "chat")]
        with tempfile.TemporaryDirectory() as folder:
            mini.write_lines(Path(folder) / "train.jsonl", rows)
            mini.write_lines(Path(folder) / "practice-0.jsonl", [{"at": 1, "reply": "model"}])
            chosen, own = mini.lessons(Path(folder))
        self.assertEqual([(r["kind"], r["messages"][-1]["content"]) for r in chosen], [("facts", "person"), ("math", "model"), ("chat", "person")])
        self.assertEqual(own, 1)


class Grading(unittest.TestCase):
    def test_grades_and_verdict(self):
        tests = [
            {"kind": "grounded", "right": 2, "messages": [{"content": "The bridge opened in 1901 [2]."}]},
            {"kind": "unanswerable", "messages": [{"content": mini.NO_ANSWER}]},
        ]
        good = mini.grade(tests, ["The bridge opened in 1901 [2].", "The sources do not say."])
        bad = mini.grade(tests, ["The bridge opened in 1950 [1].", "It opened in 1950 [1]."])
        self.assertEqual(set(good.values()), {100.0})
        self.assertEqual(bad["admits when the sources lack the answer"], 0)
        self.assertTrue(mini.verdict(bad, good)[0])
        self.assertFalse(mini.verdict(good, bad)[0])
        self.assertFalse(mini.verdict(good, good)[0])

    def test_recognizes_different_ways_of_not_knowing(self):
        for text in ["The sources don't say.", "The passage does not mention the date.", "There is no information about this in the text.", "This is not specified in the sources."]:
            self.assertTrue(mini.says_no_answer(text), text)
        for text in ["The bridge opened in 1901 [1].", "It was the first text printed there [2]."]:
            self.assertFalse(mini.says_no_answer(text), text)


if __name__ == "__main__":
    unittest.main()
