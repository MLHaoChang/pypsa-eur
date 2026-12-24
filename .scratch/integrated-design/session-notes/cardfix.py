import json,pytest
from tests import test_integrated_design_goal_card as T
def test_w(grid):
    T.EXAMPLE.write_text(json.dumps(T.example(),indent=1,ensure_ascii=False)+"\n",encoding="utf-8")
from tests.test_edit_card import grid
