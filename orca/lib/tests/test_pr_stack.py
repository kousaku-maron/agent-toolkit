import os
import sys
import unittest

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), ".."))
import pr_stack  # noqa: E402

REPO = "octo/api"


def key(number, repo=REPO):
    return f"{repo}#{number}"


def below(**refs):
    """{number: numbers under it} for p1=(head, base) and so on, all in one repository."""
    found = pr_stack.below({key(int(name[1:])): ref for name, ref in refs.items()})
    return {int(k.split("#")[1]): sorted(int(low.split("#")[1]) for low in lows) for k, lows in found.items()}


class Below(unittest.TestCase):
    def test_a_stack_counts_at_any_depth(self):
        self.assertEqual(below(p1=("a", "main"), p2=("b", "a"), p3=("c", "b")), {1: [], 2: [1], 3: [1, 2]})

    def test_siblings_share_the_lower_pr_and_are_not_under_each_other(self):
        self.assertEqual(below(p1=("a", "main"), p2=("b", "a"), p3=("c", "a")), {1: [], 2: [1], 3: [1]})

    def test_a_fork_is_under_nothing(self):
        self.assertEqual(below(p1=(None, "main"), p2=("b", "main")), {1: [], 2: []})

    def test_a_fork_can_be_stacked_on_a_branch_of_the_repository(self):
        self.assertEqual(below(p1=("a", "main"), p2=(None, "a")), {1: [], 2: [1]})

    def test_the_same_branch_name_in_another_repository_is_another_branch(self):
        refs = {key(1): ("a", "main"), key(2, "octo/web"): ("b", "a")}
        self.assertEqual(pr_stack.below(refs), {key(1): frozenset(), key(2, "octo/web"): frozenset()})

    def test_prs_in_a_circle_are_not_under_each_other_but_are_under_the_pr_above(self):
        self.assertEqual(below(p1=("a", "b"), p2=("b", "a"), p3=("c", "a")), {1: [], 2: [], 3: [1, 2]})

    def test_a_pr_from_a_branch_into_itself(self):
        self.assertEqual(below(p1=("a", "a")), {1: []})

    def test_two_prs_from_one_branch_are_both_under_the_pr_above(self):
        self.assertEqual(below(p1=("a", "main"), p2=("a", "dev"), p3=("c", "a")), {1: [], 2: [], 3: [1, 2]})

    def test_no_two_prs_are_under_each_other_in_any_graph_of_four(self):
        branches = ["a", "b", "c", "d"]
        for code in range(4 ** 4):
            bases = [branches[code // 4 ** i % 4] for i in range(4)]
            found = below(**{f"p{i}": (branches[i], bases[i]) for i in range(4)})
            for upper, lows in found.items():
                for low in lows:
                    self.assertNotIn(upper, found[low], bases)


if __name__ == "__main__":
    unittest.main()
